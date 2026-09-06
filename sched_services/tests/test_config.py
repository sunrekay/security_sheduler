import pytest

from sched_services import ConfigError
from sched_services.config import (
    CoreSettings,
    Environment,
    LoggingConfig,
    PostgresConfig,
    RedisConfig,
    TlsConfig,
    load_settings,
)

pytestmark = pytest.mark.unit


def test_core_and_logging_defaults(monkeypatch):
    monkeypatch.delenv("SCHED_ENV", raising=False)
    core = load_settings(CoreSettings)
    assert core.env is Environment.DEV and not core.env.is_prod_like
    assert Environment.PROD.is_prod_like
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    assert load_settings(LoggingConfig).log_level == "DEBUG"
    monkeypatch.setenv("LOG_LEVEL", "VERBOSE")
    with pytest.raises(ConfigError, match="log_level"):
        load_settings(LoggingConfig)


@pytest.mark.parametrize(("size", "ok"), [(1, True), (50, True), (0, False), (51, False)])
def test_postgres_pool_size_boundaries(monkeypatch, size, ok):
    monkeypatch.setenv("POSTGRES_DSN", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("POSTGRES_POOL_SIZE", str(size))
    if ok:
        assert load_settings(PostgresConfig).pool_size == size
    else:
        with pytest.raises(ConfigError, match="pool_size"):
            load_settings(PostgresConfig)


def test_secrets_are_masked_and_required(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    with pytest.raises(ConfigError, match="url"):
        load_settings(RedisConfig)
    monkeypatch.setenv("REDIS_URL", "redis://:secret@redis:6379/0")
    cfg = load_settings(RedisConfig)
    assert "secret" not in repr(cfg)
    assert cfg.url.get_secret_value().endswith("/0")


def test_tls_config_to_settings(monkeypatch):
    monkeypatch.setenv("SCHED_TLS_ENABLED", "true")
    monkeypatch.setenv("SCHED_TLS_CA_PATH", "/certs/ca.crt")
    monkeypatch.delenv("SCHED_TLS_CERT_PATH", raising=False)
    monkeypatch.delenv("SCHED_TLS_KEY_PATH", raising=False)
    with pytest.raises(ConfigError):
        load_settings(TlsConfig).to_settings()
    monkeypatch.setenv("SCHED_TLS_ENABLED", "false")
    assert load_settings(TlsConfig).to_settings().enabled is False
