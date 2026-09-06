"""Единый tls-модуль: все ssl-контексты только отсюда. Полное отключение chain-verify недоступно намеренно."""

from __future__ import annotations

import ssl
from dataclasses import dataclass
from typing import Any

from sched_services.errors import ConfigError


@dataclass(frozen=True)
class TlsSettings:
    """TLS процесса: пара сервиса, CA и требование клиентского сертификата."""

    enabled: bool = False
    ca_path: str | None = None
    cert_path: str | None = None
    key_path: str | None = None
    require_client_cert: bool = True

    def validate(self) -> None:
        """Cert без key (и наоборот) и TLS без CA — ошибка старта: молчаливый one-way хуже падения."""
        if bool(self.cert_path) != bool(self.key_path):
            raise ConfigError("TLS: сертификат и ключ задаются вместе")
        if self.enabled and not (self.ca_path and self.cert_path and self.key_path):
            raise ConfigError("TLS включён: нужны SCHED_TLS_CA_PATH, SCHED_TLS_CERT_PATH, SCHED_TLS_KEY_PATH")


def build_client_ssl_context(
    ca_path: str,
    client_cert: str | None = None,
    client_key: str | None = None,
    *,
    check_hostname: bool = True,
) -> ssl.SSLContext:
    """Верификация сервера по CA плюс опциональная клиентская пара (mTLS). verify_mode всегда CERT_REQUIRED."""
    if bool(client_cert) != bool(client_key):
        raise ConfigError("TLS-клиент: сертификат и ключ задаются вместе")
    ctx = ssl.create_default_context(cafile=ca_path)
    ctx.check_hostname = check_hostname
    ctx.verify_mode = ssl.CERT_REQUIRED
    if client_cert and client_key:
        ctx.load_cert_chain(client_cert, client_key)
    return ctx


def build_server_ssl_context(tls: TlsSettings) -> ssl.SSLContext:
    """Серверный контекст: своя пара, CA для клиентов, строгий mTLS при require_client_cert."""
    tls.validate()
    if not (tls.ca_path and tls.cert_path and tls.key_path):
        raise ConfigError("TLS сервера требует CA, сертификат и ключ")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(tls.cert_path, tls.key_path)
    ctx.load_verify_locations(cafile=tls.ca_path)
    ctx.verify_mode = ssl.CERT_REQUIRED if tls.require_client_cert else ssl.CERT_NONE
    return ctx


def uvicorn_ssl_kwargs(tls: TlsSettings) -> dict[str, Any]:
    """Аргументы uvicorn.run для TLS-порта; пусто при выключенном TLS."""
    if not tls.enabled:
        return {}
    tls.validate()
    return {
        "ssl_certfile": tls.cert_path,
        "ssl_keyfile": tls.key_path,
        "ssl_ca_certs": tls.ca_path,
        "ssl_cert_reqs": ssl.CERT_REQUIRED if tls.require_client_cert else ssl.CERT_NONE,
    }


def httpx_verify(tls: TlsSettings) -> ssl.SSLContext | bool:
    """verify= для внутренних httpx-клиентов: системные CA при выключенном TLS, иначе CA стека и пара процесса."""
    if not tls.enabled:
        return True
    tls.validate()
    return build_client_ssl_context(tls.ca_path or "", tls.cert_path, tls.key_path)


def pg_ssl_context(tls: TlsSettings, *, use_ssl: bool) -> ssl.SSLContext | None:
    """Контекст для asyncpg ≈ sslmode=verify-full; None — без TLS к базе."""
    if not use_ssl:
        return None
    if not tls.ca_path:
        raise ConfigError("POSTGRES_USE_SSL=true требует SCHED_TLS_CA_PATH")
    return build_client_ssl_context(tls.ca_path, tls.cert_path, tls.key_path)
