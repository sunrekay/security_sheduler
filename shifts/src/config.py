"""Конфигурация сервиса: переменные окружения из docs/shifts/config.md. Секреты — SecretStr."""

from __future__ import annotations

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.db.enums import DeliveryChannel, VoiceProvider


class Settings(BaseSettings):
    """Сервисные переменные без префикса; секции библиотеки читаются отдельно в composition."""

    model_config = SettingsConfigDict(extra="ignore")

    public_base_url: str = Field(pattern=r"^https?://")
    keycloak_base_url: str = Field(pattern=r"^https?://")
    keycloak_public_url: str = Field("", pattern=r"^(https?://.*)?$")
    keycloak_realm: str = Field("shifts", min_length=1)
    keycloak_audience: str = Field("shifts-api", min_length=1)
    keycloak_jwks_ttl_seconds: int = Field(300, ge=60, le=3600)
    keycloak_admin_client_id: str = Field("shifts-admin", min_length=1)
    keycloak_admin_client_secret: SecretStr
    keycloak_provisioning_client_id: str = Field("shifts-provisioning", min_length=1)
    keycloak_provisioning_client_secret: SecretStr | None = None

    channels_enabled: str = "inapp,email"
    smtp_host: str = "localhost"
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = Field("", pattern=r"^([^@\s]+@[^@\s]+)?$")
    smtp_starttls: bool = True
    voice_provider: VoiceProvider = VoiceProvider.FAKE

    outbox_batch_size: int = Field(50, ge=1, le=500)
    outbox_lease_seconds: int = Field(60, ge=10, le=600)
    outbox_poll_interval_ms: int = Field(500, ge=100, le=10000)
    outbox_retention_days: int = Field(30, ge=1, le=365)
    worker_concurrency: int = Field(8, ge=1, le=64)
    instance_id: str = ""
    metrics_enabled: bool = True

    @field_validator("channels_enabled")
    @classmethod
    def _channels(cls, value: str) -> str:
        names = [part.strip() for part in value.split(",") if part.strip()]
        allowed = {DeliveryChannel.INAPP.value, DeliveryChannel.EMAIL.value}
        deferred = {DeliveryChannel.TELEGRAM.value, DeliveryChannel.MAX.value}
        for name in names:
            if name in deferred:
                raise ValueError(f"канал {name} доступен с B-3")
            if name not in allowed:
                raise ValueError(f"неизвестный канал {name}")
        if DeliveryChannel.INAPP.value not in names:
            raise ValueError("канал inapp обязателен")
        return ",".join(names)

    @property
    def channels(self) -> frozenset[DeliveryChannel]:
        return frozenset(DeliveryChannel(part) for part in self.channels_enabled.split(","))

    @property
    def keycloak_issuer(self) -> str:
        public = self.keycloak_public_url or self.keycloak_base_url
        return f"{public.rstrip('/')}/realms/{self.keycloak_realm}"

    @property
    def keycloak_jwks_url(self) -> str:
        return f"{self.keycloak_base_url.rstrip('/')}/realms/{self.keycloak_realm}/protocol/openid-connect/certs"

    @property
    def email_enabled(self) -> bool:
        return DeliveryChannel.EMAIL in self.channels and bool(self.smtp_from)
