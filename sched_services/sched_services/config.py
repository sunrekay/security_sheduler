"""Секции конфигурации, общие для сервисов. Секреты — SecretStr; неверное значение — ConfigError на старте."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from sched_services.errors import ConfigError
from sched_services.tls import TlsSettings


class Environment(StrEnum):
    """Среда исполнения."""

    DEV = "dev"
    STAGE = "stage"
    PROD = "prod"

    @property
    def is_prod_like(self) -> bool:
        return self in {Environment.STAGE, Environment.PROD}


class CoreSettings(BaseSettings):
    """SCHED_ENV и связанные общие настройки."""

    model_config = SettingsConfigDict(env_prefix="SCHED_", extra="ignore")

    env: Environment = Environment.DEV


class LoggingConfig(BaseSettings):
    """LOG_LEVEL, LOG_FORMAT без префикса."""

    model_config = SettingsConfigDict(extra="ignore")

    log_level: str = Field("INFO", pattern=r"^(DEBUG|INFO|WARNING|ERROR)$")
    log_format: str = Field("json", pattern=r"^(json|text)$")


class TlsConfig(BaseSettings):
    """SCHED_TLS_*: TLS процесса и его клиентов."""

    model_config = SettingsConfigDict(env_prefix="SCHED_TLS_", extra="ignore")

    enabled: bool = False
    ca_path: str | None = None
    cert_path: str | None = None
    key_path: str | None = None
    require_client_cert: bool = True

    def to_settings(self) -> TlsSettings:
        settings = TlsSettings(
            enabled=self.enabled,
            ca_path=self.ca_path,
            cert_path=self.cert_path,
            key_path=self.key_path,
            require_client_cert=self.require_client_cert,
        )
        settings.validate()
        return settings


class PostgresConfig(BaseSettings):
    """POSTGRES_*: DSN и пул."""

    model_config = SettingsConfigDict(env_prefix="POSTGRES_", extra="ignore")

    dsn: SecretStr
    pool_size: int = Field(10, ge=1, le=50)
    max_overflow: int = Field(5, ge=0, le=50)
    pool_timeout_seconds: int = Field(5, ge=1, le=60)
    statement_timeout_ms: int = Field(5000, ge=100, le=60000)
    use_ssl: bool = False


class RedisConfig(BaseSettings):
    """REDIS_*: URL и режим."""

    model_config = SettingsConfigDict(env_prefix="REDIS_", extra="ignore")

    url: SecretStr
    use_ssl: bool = False
    cluster: bool = False


def load_settings[SettingsT: BaseSettings](cls: type[SettingsT], **overrides: object) -> SettingsT:
    """Читает секцию из окружения; ошибка валидации — ConfigError с перечнем полей без значений."""
    try:
        return cls(**overrides)  # type: ignore[arg-type]  # pydantic-settings принимает kwargs как переопределения
    except ValidationError as exc:
        fields = ", ".join(".".join(str(p) for p in err["loc"]) for err in exc.errors())
        raise ConfigError(f"{cls.__name__}: неверные значения полей: {fields}") from exc
