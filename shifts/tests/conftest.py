"""Периферия реальная: PostgreSQL и Redis из compose, база на xdist-воркер через миграции Alembic. IdP и почта — двойники границы."""

from __future__ import annotations

import base64
import json
import os
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time as dtime, timedelta
from uuid import UUID

import httpx
import jwt
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from prometheus_client import CollectorRegistry
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import create_async_engine

from sched_services.database import Base
from sched_services.jwt import TokenVerifier
from src.composition import AppContainer
from src.db import dto, enums as e, models as m
from src.services.common import Actor

WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
ISSUER = "https://kc.test/realms/shifts"
AUDIENCE = "shifts-api"
FROZEN_NOW = datetime(2026, 9, 8, 9, 0, tzinfo=UTC)  # вторник 12:00 по Москве
TRUNCATE_SQL = "TRUNCATE " + ", ".join(t.name for t in reversed(Base.metadata.sorted_tables)) + " CASCADE"


def _template() -> str:
    template = os.environ.get("TEST_DATABASE_TEMPLATE")
    if template is None:
        pytest.skip("TEST_DATABASE_TEMPLATE не задан — integration-тесты требуют PostgreSQL из compose")
    return template


@pytest.fixture(scope="session")
def test_db_name() -> str:
    return f"shifts_test_{WORKER}"


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def test_db_url(test_db_name: str) -> AsyncIterator[str]:
    template = _template()
    admin = create_async_engine(template.format(db="shifts"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(
            text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": test_db_name}
        )
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{test_db_name}"'))
        await conn.execute(text(f'CREATE DATABASE "{test_db_name}"'))
    url = template.format(db=test_db_name)
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
    await engine.dispose()
    # миграции тем же env.py, что в проде
    migrate = create_async_engine(url)
    async with migrate.connect() as conn:

        def _upgrade(sync_conn: object) -> None:
            cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
            cfg.set_main_option(
                "script_location", os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations")
            )
            cfg.attributes["connection"] = sync_conn
            command.upgrade(cfg, "head")

        await conn.run_sync(_upgrade)
        await conn.commit()
    await migrate.dispose()
    yield url
    async with admin.connect() as conn:
        await conn.execute(
            text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": test_db_name}
        )
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{test_db_name}"'))
    await admin.dispose()


class Jwks:
    """Локальный RSA-ключ и JWKS как двойник Keycloak: граница чужого сервиса."""

    def __init__(self) -> None:
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-kid"

    def document(self) -> dict[str, object]:
        numbers = self.private.public_key().public_numbers()

        def b64(n: int) -> str:
            return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()

        return {
            "keys": [
                {"kty": "RSA", "kid": self.kid, "alg": "RS256", "use": "sig", "n": b64(numbers.n), "e": b64(numbers.e)}
            ]
        }

    def token(self, subject: str, *, username: str = "org.user") -> str:
        now = int(time.time())
        pem = self.private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        payload = {
            "sub": subject,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": now + 300,
            "iat": now,
            "preferred_username": username,
        }
        return jwt.encode(payload, pem, algorithm="RS256", headers={"kid": self.kid})

    def client(self) -> httpx.AsyncClient:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=json.dumps(self.document()))

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture(scope="session")
def jwks() -> Jwks:
    return Jwks()


@pytest.fixture(scope="session", autouse=True)
def _env(test_db_url: str) -> Iterator[None]:
    values = {
        "POSTGRES_DSN": test_db_url,
        "REDIS_URL": os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        "PUBLIC_BASE_URL": "http://localhost:8080",
        "KEYCLOAK_BASE_URL": "https://kc.test",
        "KEYCLOAK_PUBLIC_URL": "https://kc.test",
        "KEYCLOAK_REALM": "shifts",
        "KEYCLOAK_AUDIENCE": AUDIENCE,
        "KEYCLOAK_ADMIN_CLIENT_SECRET": "test-secret",
        "CHANNELS_ENABLED": "inapp,email",
        "SMTP_FROM": "shifts@test.local",
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": "18025",
        "SMTP_STARTTLS": "false",
        "LOG_FORMAT": "text",
        "SCHED_ENV": "dev",
    }
    previous = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    # секрет provisioning есть только у cron; тесты его не наследуют из окружения стенда
    previous["KEYCLOAK_PROVISIONING_CLIENT_SECRET"] = os.environ.pop("KEYCLOAK_PROVISIONING_CLIENT_SECRET", None)
    yield
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest_asyncio.fixture
async def container(jwks: Jwks) -> AsyncIterator[AppContainer]:
    """Контейнер с NullPool (engine привязан к loop теста), fake IdP и fake-почтой; JWKS — двойник Keycloak."""
    built = await AppContainer.build(
        fake_identity=True, fake_email=True, use_null_pool=True, metrics_registry=CollectorRegistry()
    )
    built.token_verifier = TokenVerifier(
        jwks_url="https://kc.test/certs", issuer=ISSUER, audience=AUDIENCE, http=jwks.client()
    )
    async with built.db.engine.begin() as conn:
        await conn.execute(text(TRUNCATE_SQL))
    yield built
    await built.aclose()


@pytest.fixture
def frozen_now(monkeypatch: pytest.MonkeyPatch) -> Iterator[datetime]:
    import src.cron.jobs as jobs
    import src.services.notifications_service as ns
    import src.services.outreach_service as osvc
    import src.services.seat_engine as se
    import src.services.staffing_service as ss
    import src.services.tenancy_service as ts
    import src.worker.handlers as wh
    import src.worker.processor as wp

    for module in (jobs, ns, osvc, se, ss, ts, wh, wp):
        monkeypatch.setattr(module, "utc_now", lambda: FROZEN_NOW)

    # Серверные DEFAULT now() в PostgreSQL иначе опережают часы тестового обработчика очереди.
    def freeze_outbox(mapper, connection, target: m.OutboxEvent) -> None:
        target.occurred_at = target.occurred_at or FROZEN_NOW
        target.available_at = target.available_at or FROZEN_NOW

    event.listen(m.OutboxEvent, "before_insert", freeze_outbox)
    try:
        yield FROZEN_NOW
    finally:
        event.remove(m.OutboxEvent, "before_insert", freeze_outbox)


@dataclass
class World:
    """Готовая организация с ролями, объектом, ресурсом и окнами. Всё создано через сервисы, кроме нарядов по требованию."""

    container: AppContainer
    organization: m.Organization
    owner: m.Employee
    admin: m.Employee
    commander: m.Employee
    guards: list[m.Employee]
    site: m.Site
    resource: m.Resource
    team: m.Team
    windows: dict[str, m.ShiftWindow] = field(default_factory=dict)

    def actor(self, employee: m.Employee) -> Actor:
        return Actor(
            employee_id=employee.id,
            organization_id=self.organization.id,
            role=employee.role,
            is_schedulable=employee.is_schedulable,
        )

    def uow(self):  # тип ShiftsUnitOfWork очевиден из composition
        return self.container.uow(self.organization.id)

    async def duty(
        self,
        day: date,
        code: str = "D",
        *,
        employee: m.Employee | None = None,
        status: e.SeatStatus | None = None,
        resource: m.Resource | None = None,
    ) -> tuple[m.Duty, m.Seat]:
        """Наряд с одним местом на дату; статус по умолчанию — planned при сотруднике, open без него.

        resource — другой ресурс того же объекта с теми же кодами окон (по умолчанию «Пост 1»).
        """
        from src.services.schedule import window_bounds, zone

        window = self.windows[code]
        target = resource or self.resource
        starts_at, ends_at = window_bounds(day, window.starts_local, window.duration_minutes, zone(self.site.timezone))
        async with self.uow() as uow:
            duty = await uow.duties.create(
                dto.CreateDutyDTO(
                    organization_id=self.organization.id,
                    resource_id=target.id,
                    window_code=code,
                    duty_date=day,
                    starts_at=starts_at,
                    ends_at=ends_at,
                    paid_minutes=window.paid_minutes,
                    required_headcount=target.headcount,
                )
            )
            seat_status = status or (e.SeatStatus.PLANNED if employee else e.SeatStatus.OPEN)
            seat, _ = await self.container.engine.create_first_version(
                uow,
                duty=duty,
                position=1,
                employee_id=employee.id if employee else None,
                status=seat_status,
                source=e.VersionSource.TEMPLATE,
                now=FROZEN_NOW,
            )
            await uow.session.refresh(seat)
            return duty, seat


async def build_world(container: AppContainer, *, guards: int = 3, headcount: int = 1) -> World:
    tenancy, staffing = container.tenancy, container.staffing
    async with container.uow(bypass_rls=True) as uow:
        organization = await tenancy.provision_organization(uow, slug="zarya", name="Заря", timezone="Europe/Moscow")
        owner = await uow.employees.create(
            dto.CreateEmployeeDTO(
                organization_id=organization.id, full_name="Владелец", role=e.EmployeeRole.OWNER, is_schedulable=False
            )
        )
    owner_actor = Actor(
        employee_id=owner.id, organization_id=organization.id, role=e.EmployeeRole.OWNER, is_schedulable=False
    )
    async with container.uow(organization.id) as uow:
        for emp in (owner,):
            await tenancy.issue_login(uow, owner_actor, emp.id, "owner")
        admin = await tenancy.create_employee(
            uow,
            owner_actor,
            dto.CreateEmployeeDTO(
                organization_id=organization.id, full_name="Админ", role=e.EmployeeRole.ADMIN, is_schedulable=False
            ),
        )
        commander = await tenancy.create_employee(
            uow,
            owner_actor,
            dto.CreateEmployeeDTO(
                organization_id=organization.id,
                full_name="Командир",
                role=e.EmployeeRole.COMMANDER,
                phone="+79000000001",
            ),
        )
        guard_rows = []
        for i in range(guards):
            guard_rows.append(
                await tenancy.create_employee(
                    uow,
                    owner_actor,
                    dto.CreateEmployeeDTO(
                        organization_id=organization.id,
                        full_name=f"Охранник {i + 1}",
                        role=e.EmployeeRole.GUARD,
                        phone=f"+7900100000{i}",
                    ),
                )
            )
        for emp, login in (
            (admin, "admin"),
            (commander, "commander"),
            *((g, f"guard{i}") for i, g in enumerate(guard_rows)),
        ):
            await tenancy.issue_login(uow, owner_actor, emp.id, login)
        admin_actor = Actor(
            employee_id=admin.id, organization_id=organization.id, role=e.EmployeeRole.ADMIN, is_schedulable=False
        )
        site = await staffing.create_site(uow, admin_actor, name="Заря", address=None, timezone=None)
        team = await tenancy.create_team(uow, admin_actor, name="Команда А", commander_id=commander.id)
        resource = await staffing.create_resource(
            uow,
            admin_actor,
            site_id=site.id,
            kind=e.ResourceKind.POST,
            name="Пост 1",
            headcount=headcount,
            team_id=team.id,
        )
        windows = await staffing.set_windows(
            uow,
            admin_actor,
            resource.id,
            [
                dto.CreateShiftWindowDTO(
                    organization_id=organization.id,
                    resource_id=resource.id,
                    code="D",
                    starts_local=dtime(8, 0),
                    duration_minutes=720,
                    paid_minutes=660,
                ),
                dto.CreateShiftWindowDTO(
                    organization_id=organization.id,
                    resource_id=resource.id,
                    code="N",
                    starts_local=dtime(20, 0),
                    duration_minutes=720,
                    paid_minutes=660,
                ),
            ],
        )
        for guard in guard_rows:
            await staffing.grant_clearance(
                uow, admin_actor, employee_id=guard.id, site_id=site.id, granted_at=date(2026, 1, 1), expires_at=None
            )
            await tenancy.add_member(uow, admin_actor, team.id, guard.id)
        await staffing.grant_clearance(
            uow, admin_actor, employee_id=commander.id, site_id=site.id, granted_at=date(2026, 1, 1), expires_at=None
        )
        window_map = {w.code: w for w in windows}
    async with container.uow(organization.id) as uow:
        organization = await uow.organizations.get_by_id(organization.id)
        owner = await uow.employees.get_by_id(owner.id)
        admin = await uow.employees.get_by_id(admin.id)
        commander = await uow.employees.get_by_id(commander.id)
        guard_rows = [await uow.employees.get_by_id(g.id) for g in guard_rows]
        site, resource, team = (
            await uow.sites.get_by_id(site.id),
            await uow.resources.get_by_id(resource.id),
            await uow.teams.get_by_id(team.id),
        )
    return World(container, organization, owner, admin, commander, guard_rows, site, resource, team, window_map)  # type: ignore[arg-type]  # сущности только что созданы


@pytest_asyncio.fixture
async def world(container: AppContainer, frozen_now: datetime) -> World:
    return await build_world(container)


def tomorrow() -> date:
    return (FROZEN_NOW + timedelta(days=1)).date()


def days_ahead(n: int) -> date:
    return (FROZEN_NOW + timedelta(days=n)).date()


def guard_id(world: World, i: int) -> UUID:
    return world.guards[i].id
