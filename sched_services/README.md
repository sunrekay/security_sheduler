# sched_services

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик сервиса стека. Инфраструктурная библиотека продукта с контрактом `gm_services`
(ADR 0010): конфиг, PostgreSQL (`DatabaseManager`, `UnitOfWork`, `BaseRepository`), Redis (лимиты,
блокировки), TLS, проверка JWT Keycloak, наблюдаемость. Монтируется на `PYTHONPATH`, не устанавливается
через pip; рантайм-зависимости дублируются в `pyproject` сервиса.

## Быстрый старт

```bash
uv sync --extra tests
uv run pytest -m unit          # без периферии
make test-lib                  # из родителя, в контейнере, с PostgreSQL и Redis
```

## Структура

| Пакет | Содержит |
|---|---|
| `sched_services.config` | `CoreSettings`, `TlsConfig`, `PostgresConfig`, `RedisConfig`, `LoggingConfig`, `load_settings` |
| `sched_services.database` | `Base`, `DatabaseManager`, `UnitOfWork`, `BaseRepository` |
| `sched_services.redis` | `RedisManager` с `rate_limit` и `lock`, билдеры ключей |
| `sched_services.tls` | `TlsSettings`, ssl-контексты, `uvicorn_ssl_kwargs`, `httpx_verify` |
| `sched_services.jwt` | `TokenVerifier`, `TokenClaims`, `require_claims` |
| `sched_services.observability` | `trace_id_ctx`, `log_fields`, `configure_logging`, метрики, `EventLoopLagMonitor` |

Импорт только через корень подпакета (`from sched_services.redis import RedisManager`).
