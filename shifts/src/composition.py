"""Composition root: AppContainer.build()/aclose() — все зависимости процесса. Используется api, worker, cron."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx

from sched_services import ConfigError
from sched_services.config import CoreSettings, LoggingConfig, PostgresConfig, RedisConfig, TlsConfig, load_settings
from sched_services.database import DatabaseManager
from sched_services.jwt import TokenVerifier
from sched_services.observability import (
    EVENT_LOOP_LAG_SPEC,
    EventLoopLagMonitor,
    MetricKind,
    MetricSpec,
    MetricsRecorder,
    NoopMetrics,
    PrometheusMetrics,
    configure_logging,
)
from sched_services.redis import RedisManager
from sched_services.tls import TlsSettings, httpx_verify, pg_ssl_context
from src.config import Settings
from src.db.uow import ShiftsUnitOfWork
from src.infra.identity import FakeIdentityAdmin, IdentityAdminPort, KeycloakAdminClient
from src.services.channels import ChannelRegistry, build_channels
from src.services.notifications_service import NotificationService
from src.services.outreach_service import OutreachService
from src.services.reporting_service import ReportingService
from src.services.seat_engine import SeatEngine
from src.services.staffing_service import StaffingService
from src.services.tenancy_service import TenancyService

METRIC_SPECS: tuple[MetricSpec, ...] = (
    MetricSpec("shifts_http_requests_total", MetricKind.COUNTER, "HTTP-запросы", ("method", "route", "status_class")),
    MetricSpec(
        "shifts_http_request_duration_seconds",
        MetricKind.HISTOGRAM,
        "Латентность HTTP",
        ("route",),
        buckets=(0.01, 0.025, 0.05, 0.1, 0.15, 0.3, 0.5, 1.0, 2.5),
    ),
    MetricSpec("shifts_db_pool_in_use", MetricKind.GAUGE, "Занятые соединения пула"),
    MetricSpec("shifts_db_pool_size", MetricKind.GAUGE, "Размер пула"),
    MetricSpec("shifts_redis_up", MetricKind.GAUGE, "Redis отвечает"),
    MetricSpec("shifts_jwt_verify_total", MetricKind.COUNTER, "Проверки токенов", ("outcome",)),
    MetricSpec("shifts_outbox_pending", MetricKind.GAUGE, "Необработанных строк outbox"),
    MetricSpec("shifts_outbox_oldest_age_seconds", MetricKind.GAUGE, "Возраст старейшей необработанной строки"),
    MetricSpec("shifts_outbox_processed_total", MetricKind.COUNTER, "Обработка событий", ("event_type", "outcome")),
    MetricSpec("shifts_outbox_dead_total", MetricKind.COUNTER, "События, исчерпавшие попытки", ("event_type",)),
    MetricSpec("shifts_seat_transitions_total", MetricKind.COUNTER, "Переходы мест", ("from", "to", "source")),
    MetricSpec("shifts_searches_closed_total", MetricKind.COUNTER, "Закрытые поиски", ("close_reason", "stage")),
    MetricSpec(
        "shifts_search_time_to_fill_seconds",
        MetricKind.HISTOGRAM,
        "Время от открытия до назначения",
        ("urgent",),
        buckets=(60, 300, 900, 1800, 3600, 7200, 21600, 86400),
    ),
    MetricSpec("shifts_offers_total", MetricKind.COUNTER, "Ответы на предложения", ("channel", "answer")),
    MetricSpec("shifts_confirmations_total", MetricKind.COUNTER, "Ответы на подтверждения", ("channel", "answer")),
    MetricSpec(
        "shifts_notifications_total", MetricKind.COUNTER, "Доставка уведомлений", ("kind", "channel", "outcome")
    ),
    MetricSpec(
        "shifts_notification_send_duration_seconds",
        MetricKind.HISTOGRAM,
        "Время вызова провайдера",
        ("channel",),
        buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
    ),
    MetricSpec("shifts_calls_total", MetricKind.COUNTER, "Звонки", ("provider", "end_reason")),
    MetricSpec("shifts_calls_active", MetricKind.GAUGE, "Текущие звонки", ("provider",)),
    MetricSpec("shifts_calls_cost_kopecks_total", MetricKind.COUNTER, "Расходы на звонки", ("provider",)),
    MetricSpec("shifts_webhooks_total", MetricKind.COUNTER, "Входящие вебхуки", ("provider", "result")),
    MetricSpec(
        "shifts_cron_job_duration_seconds",
        MetricKind.HISTOGRAM,
        "Длительность cron-заданий",
        ("job",),
        buckets=(0.1, 0.5, 1, 5, 15, 60, 300),
    ),
    MetricSpec("shifts_cron_job_total", MetricKind.COUNTER, "Исходы cron-заданий", ("job", "outcome")),
    EVENT_LOOP_LAG_SPEC,
)


@dataclass
class AppContainer:
    """Все зависимости процесса; создаётся build(), освобождается aclose()."""

    settings: Settings
    core: CoreSettings
    tls: TlsSettings
    db: DatabaseManager
    redis: RedisManager
    http: httpx.AsyncClient
    metrics: MetricsRecorder
    token_verifier: TokenVerifier
    identity: IdentityAdminPort
    channels: ChannelRegistry
    notifications: NotificationService
    engine: SeatEngine
    outreach: OutreachService
    staffing: StaffingService
    tenancy: TenancyService
    reporting: ReportingService
    lag_monitor: EventLoopLagMonitor | None = None
    _closers: list[Any] = field(default_factory=list, init=False, repr=False)

    @classmethod
    async def build(
        cls,
        *,
        fake_identity: bool = False,
        fake_email: bool = False,
        metrics_registry: Any | None = None,
        use_null_pool: bool = False,
        settings: Settings | None = None,
    ) -> AppContainer:
        core = load_settings(CoreSettings)
        logging_cfg = load_settings(LoggingConfig)
        configure_logging(logging_cfg.log_level, logging_cfg.log_format)
        tls = load_settings(TlsConfig).to_settings()
        pg = load_settings(PostgresConfig)
        redis_cfg = load_settings(RedisConfig)
        svc = settings or load_settings(Settings)
        metrics: MetricsRecorder = (
            PrometheusMetrics(METRIC_SPECS, registry=metrics_registry) if svc.metrics_enabled else NoopMetrics()
        )
        db = DatabaseManager(
            pg.dsn.get_secret_value(),
            pool_size=pg.pool_size,
            max_overflow=pg.max_overflow,
            pool_timeout_seconds=pg.pool_timeout_seconds,
            statement_timeout_ms=pg.statement_timeout_ms,
            ssl_context=pg_ssl_context(tls, use_ssl=pg.use_ssl),
            use_null_pool=use_null_pool,
        )
        if redis_cfg.use_ssl and not tls.ca_path:
            raise ConfigError("REDIS_USE_SSL=true требует SCHED_TLS_CA_PATH")
        redis = RedisManager(
            redis_cfg.url.get_secret_value(),
            ssl_ca_certs=tls.ca_path if redis_cfg.use_ssl else None,
            ssl_certfile=tls.cert_path if redis_cfg.use_ssl else None,
            ssl_keyfile=tls.key_path if redis_cfg.use_ssl else None,
        )
        http = httpx.AsyncClient(verify=httpx_verify(tls), timeout=httpx.Timeout(5.0, read=30.0))
        verifier = TokenVerifier(
            jwks_url=svc.keycloak_jwks_url,
            issuer=svc.keycloak_issuer,
            audience=svc.keycloak_audience,
            http=http,
            jwks_ttl_seconds=svc.keycloak_jwks_ttl_seconds,
        )
        identity: IdentityAdminPort = (
            FakeIdentityAdmin()
            if fake_identity
            else KeycloakAdminClient(
                http=http,
                base_url=svc.keycloak_base_url,
                realm=svc.keycloak_realm,
                client_id=svc.keycloak_admin_client_id,
                client_secret=svc.keycloak_admin_client_secret.get_secret_value(),
            )
        )
        provisioning: IdentityAdminPort | None
        if fake_identity:
            provisioning = identity
        elif svc.keycloak_provisioning_client_secret is not None:
            provisioning = KeycloakAdminClient(
                http=http,
                base_url=svc.keycloak_base_url,
                realm=svc.keycloak_realm,
                client_id=svc.keycloak_provisioning_client_id,
                client_secret=svc.keycloak_provisioning_client_secret.get_secret_value(),
            )
        else:
            provisioning = None  # api и worker организаций не создают: секрет manage-realm выдаётся только cron
        channels = build_channels(
            enabled=svc.channels,
            voice_provider=svc.voice_provider,
            smtp_host=svc.smtp_host,
            smtp_port=svc.smtp_port,
            smtp_user=svc.smtp_user,
            smtp_password=svc.smtp_password.get_secret_value(),
            smtp_from=svc.smtp_from,
            smtp_starttls=svc.smtp_starttls,
            fake_email=fake_email,
        )
        notifications = NotificationService(metrics, svc.channels)
        engine = SeatEngine(metrics, notifications)
        outreach = OutreachService(metrics, engine, notifications)
        staffing = StaffingService(metrics, engine, outreach, notifications)
        tenancy = TenancyService(identity, engine, outreach, provisioning=provisioning)
        container = cls(
            settings=svc,
            core=core,
            tls=tls,
            db=db,
            redis=redis,
            http=http,
            metrics=metrics,
            token_verifier=verifier,
            identity=identity,
            channels=channels,
            notifications=notifications,
            engine=engine,
            outreach=outreach,
            staffing=staffing,
            tenancy=tenancy,
            reporting=ReportingService(),
        )
        container._closers = [http.aclose, redis.aclose, db.aclose]
        return container

    def uow(self, organization_id: UUID | None = None, *, bypass_rls: bool = False) -> ShiftsUnitOfWork:
        return ShiftsUnitOfWork.from_db(self.db, organization_id=organization_id, bypass_rls=bypass_rls)

    def start_monitors(self) -> None:
        if self.lag_monitor is None:
            self.lag_monitor = EventLoopLagMonitor(self.metrics)
            self.lag_monitor.start()

    async def aclose(self) -> None:
        """Best-effort: один сбой не мешает закрыть остальное."""
        import logging

        log = logging.getLogger(__name__)
        if self.lag_monitor is not None:
            await self.lag_monitor.aclose()
            self.lag_monitor = None
        for closer in self._closers:
            try:
                await closer()
            except Exception:  # teardown best-effort: логируем и идём дальше
                log.warning("teardown failed", extra={"closer": getattr(closer, "__qualname__", str(closer))})
