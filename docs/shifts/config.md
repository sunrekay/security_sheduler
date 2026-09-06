# Конфигурация сервиса shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — дежурный и разработчик. Все переменные окружения трёх процессов `shifts-api`,
`shifts-worker`, `shifts-cron`: тип, значение по умолчанию, обязательность, смысл и поведение при
неверном значении. Границы: настройки организаций живут в базе (`organization_settings`,
`labor_policies`, [data-model.md](data-model.md)), не в окружении.

Правила: секреты помечены и читаются в `pydantic.SecretStr`, в логи не попадают; любое неверное
значение — `ConfigError` на старте, не тихая деградация; примеры значений — фейковые. Переменные
`SCHED_*`, `LOG_*` и `POSTGRES_*`/`REDIS_*` читает общая библиотека `sched_services`, здесь перечислены те, что сервис использует.

## Общие

| Имя | Тип | Default | Обязательна | Смысл | При неверном значении |
|---|---|---|---|---|---|
| `SCHED_ENV` | `dev`, `stage`, `prod` | `dev` | нет | среда; в `stage`/`prod` fake-SSL запрещён | `ConfigError` |
| `SCHED_TLS_ENABLED` | bool | `false` | нет | TLS на портах и клиентах | `ConfigError` |
| `SCHED_TLS_REQUIRE_CLIENT_CERT` | bool | `true` | нет | строгий mTLS за edge | `ConfigError` |
| `SCHED_TLS_CA_PATH`, `SCHED_TLS_CERT_PATH`, `SCHED_TLS_KEY_PATH` | путь | — | при TLS | CA и пара процесса | cert без key — `ValueError` на старте |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` | нет | порог логов | `ConfigError` |
| `LOG_FORMAT` | `json`, `text` | `json` | нет | формат логов | `ConfigError` |
| `PUBLIC_BASE_URL` | URL | — | да | внешний origin для адресов вебхуков и ссылок бота, например `https://shifts.example.ru` | `ConfigError` |

## PostgreSQL

| Имя | Тип | Default | Обязательна | Смысл | При неверном значении |
|---|---|---|---|---|---|
| `POSTGRES_DSN` | секрет, DSN | — | да | `postgresql+asyncpg://shifts_app:***@postgres:5432/shifts` | старт падает |
| `POSTGRES_POOL_SIZE` | int 1..50 | `10` | нет | пул на процесс | `ConfigError` |
| `POSTGRES_MAX_OVERFLOW` | int 0..50 | `5` | нет | сверх пула | `ConfigError` |
| `POSTGRES_POOL_TIMEOUT_SECONDS` | int 1..60 | `5` | нет | ожидание соединения | `ConfigError` |
| `POSTGRES_STATEMENT_TIMEOUT_MS` | int 100..60000 | `5000` | нет | таймаут запроса | `ConfigError` |
| `POSTGRES_USE_SSL` | bool | `false` | нет | TLS к базе, verify-full | `ConfigError` |

## Redis

| Имя | Тип | Default | Обязательна | Смысл | При неверном значении |
|---|---|---|---|---|---|
| `REDIS_URL` | секрет, URL | — | да | `redis://:***@redis:6379/0` | старт падает |
| `REDIS_USE_SSL` | bool | `false` | нет | TLS к Redis | `ConfigError` |
| `REDIS_CLUSTER` | bool | `false` | нет | режим кластера | `ConfigError` |

## Keycloak

| Имя | Тип | Default | Обязательна | Смысл | При неверном значении |
|---|---|---|---|---|---|
| `KEYCLOAK_BASE_URL` | URL | — | да | внутренний адрес Keycloak с его relative path; в compose зафиксирован как `http://keycloak:8080/auth` и из `.env` не берётся (relative path задан `KC_HTTP_RELATIVE_PATH`) | `ConfigError` |
| `KEYCLOAK_PUBLIC_URL` | URL | = `KEYCLOAK_BASE_URL` | нет | публичный адрес Keycloak, из него собирается ожидаемый `iss` токена: за edge — `${PUBLIC_ORIGIN}/auth` (TLS-оверлей выставляет сам), локально — `http://localhost:8180/auth` | `ConfigError` |
| `KEYCLOAK_REALM` | str | `shifts` | нет | realm | `ConfigError` при пустом |
| `KEYCLOAK_AUDIENCE` | str | `shifts-api` | нет | ожидаемый `aud` | `ConfigError` при пустом |
| `KEYCLOAK_JWKS_TTL_SECONDS` | int 60..3600 | `300` | нет | кэш ключей | `ConfigError` |
| `KEYCLOAK_ADMIN_CLIENT_ID` | str | `shifts-admin` | нет | клиент Admin API | `ConfigError` при пустом |
| `KEYCLOAK_ADMIN_CLIENT_SECRET` | секрет | — | да для `shifts-api` и `shifts-worker` | секрет клиента Admin API | старт падает |
| `KEYCLOAK_PROVISIONING_CLIENT_ID` | str | `shifts-provisioning` | нет | клиент с `manage-realm` для создания организаций (cron `provision_organization`) | `ConfigError` при пустом |
| `KEYCLOAK_PROVISIONING_CLIENT_SECRET` | секрет | — | да для `shifts-cron` | секрет provisioning-клиента | задание падает на старте |

## Каналы

| Имя | Тип | Default | Обязательна | Смысл | При неверном значении |
|---|---|---|---|---|---|
| `CHANNELS_ENABLED` | список через запятую из `inapp`, `email` | `inapp,email` | нет | включённые каналы; `inapp` обязателен; `telegram`/`max` отклоняются до B-3 | `ConfigError` |
| `VOICE_PROVIDER` | `fake` | `fake` | нет | адаптер телефонии; боевой провайдер — B-4 | `ConfigError` |
| `SMTP_HOST`, `SMTP_PORT` | str, int | —, `587` | при `email` | релей | `ConfigError` |
| `SMTP_USER`, `SMTP_PASSWORD` | str, секрет | — | при `email` | учётные данные релея | старт падает |
| `SMTP_FROM` | email | — | при `email` | адрес отправителя | `ConfigError` |
| `SMTP_STARTTLS` | bool | `true` | нет | STARTTLS | `ConfigError` |

Переменные мессенджеров (`TELEGRAM_*`, `MAX_*`) и боевого провайдера обзвона появятся вместе с
B-3 и B-4 ([PLAN.md](../../PLAN.md)); до этого сервис их не читает.

## Worker и cron

| Имя | Тип | Default | Обязательна | Смысл | При неверном значении |
|---|---|---|---|---|---|
| `OUTBOX_BATCH_SIZE` | int 1..500 | `50` | нет | строк за выборку | `ConfigError` |
| `OUTBOX_LEASE_SECONDS` | int 10..600 | `60` | нет | аренда `locked_until` | `ConfigError` |
| `OUTBOX_POLL_INTERVAL_MS` | int 100..10000 | `500` | нет | пауза при пустой очереди | `ConfigError` |
| `OUTBOX_RETENTION_DAYS` | int 1..365 | `30` | нет | хранение обработанных строк | `ConfigError` |
| `WORKER_CONCURRENCY` | int 1..64 | `8` | нет | параллельных обработчиков | `ConfigError` |
| `INSTANCE_ID` | str | hostname | нет | стабильный идентификатор процесса в логах и метриках | — |
| `METRICS_ENABLED` | bool | `true` | нет | Prometheus-recorder вместо Noop; `/metrics` отдаёт реестр процесса | `ConfigError` |
