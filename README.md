# security_sheduler

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — новый участник проекта. Узнает, что это за продукт, из чего состоит стек и где лежит какая
документация. Границы: контракты — в документации сервиса, решения — в ADR, очередность работ — в
[PLAN.md](PLAN.md).

## Что это

Продукт для охранных предприятий: хранит график постов и экипажей, подтверждает смены у сотрудников,
при невыходе открывает место на доске и в первой версии уведомляет через ленту интерфейса и почту
(мессенджеры и обзвон — бэклог B-3, B-4), эскалирует командиру только то, что не закрыл, и показывает владельцу укомплектованность, время закрытия и невыходы. Одна установка
обслуживает много организаций с изоляцией данных. Подробно — [дизайн-док](docs/design/shift-replacement-core.md).

## Быстрый старт

Нужны Docker с Compose v2 и `make`. Секреты — только в `.env`, шаблон — `.env.example`.

Самый короткий путь — одна команда, она сама создаст `.env` из шаблона, соберёт образы, поднимет
периферию, накатит миграции, запустит приложение в dev-режиме, посадит демо-организацию и напечатает адреса
и логины:

```bash
make dev
```

По шагам:

```bash
cp .env.example .env          # заполнить пароли PostgreSQL/Redis и секреты клиентов Keycloak
make up                       # PostgreSQL, Redis, Keycloak (realm shifts из deploy/keycloak), Mailpit, миграции
make stack-up                 # shifts-api :8000, shifts-worker, shifts-cron, web :8080
docker compose --env-file .env -f docker-compose.yaml run --rm shifts-cron \
  python -m src.cron.run provision_organization --slug zarya --name "Заря" --owner-login owner --owner-password 'Zarya2026'  # организация и владелец
docker compose --env-file .env -f docker-compose.yaml run --rm shifts-cron \
  python -m src.cron.run seed_demo --slug demo --name "Демо"   # только стенд: роли, пост, график, наряды; пароль всех логинов demo2026
make test                     # тесты библиотеки и сервиса в контейнерах, fail_under = 100
make lint                     # ruff + mypy в контейнерах
make e2e                      # e2e веб-клиента против живого стека (E2E_USERNAME/E2E_PASSWORD)
make tools                    # Prometheus :9090 и Grafana :3000 с дашбордом shifts
make dev-up                   # разработка: исходники смонтированы, api/worker перезапускаются сами, web — Vite :5174
make dev-seed                 # демо-организация на стенде (demo.* / demo2026)
```

Адреса по умолчанию: web `http://localhost:8080`, API `http://localhost:8000/api/v1`, Keycloak
`http://localhost:8180/auth` (realm `shifts`, клиент `web`), Mailpit `http://localhost:8025`. Первый вход
владельца — логином из stdout `provision_organization` (пароль показывается один раз, при входе Keycloak ничего не спрашивает сверх логина и пароля); далее логины
сотрудникам выдаёт администратор в интерфейсе. Режим разработки — `make dev-up` (оверлей `docker-compose.dev.yaml`): те же образы, исходники `shifts`,
`sched_services` и `web` смонтированы, API и воркер перезапускаются при правке кода, `web` — Vite dev-сервер с HMR на
`http://localhost:5174`; `make dev-logs`, `make dev-down`. Режимы `dev-up` и `stack-up-tls` взаимоисключающие. Без Docker
процессы `shifts` запускаются на хосте: `scripts/dev-api.sh`, `scripts/dev-worker.sh`, `scripts/dev-cron.sh <job>`
(окружение — `scripts/dev-env.sh`). TLS/mTLS-оверлей и edge-nginx — `make stack-up-tls`
([docs/edge/README.md](docs/edge/README.md)). Локальная разработка без контейнеров описана в
[shifts/README.md](shifts/README.md) и [web/README.md](web/README.md).

## Сервер с доменом

`make dev` — только для разработки: без TLS, без edge, порты 5174 и 8000. На сервере нужен прод-режим:

```bash
make env-init DOMAIN=scheduler.example.ru EMAIL=you@example.ru   # .env: домен, почта Let's Encrypt, случайные секреты
make prod                     # PKI для mTLS, сертификат Let's Encrypt, образы, периферия, миграции, стек за edge на 80/443
```

DNS домена должен указывать на сервер, порты 80 и 443 — свободны. Если стенд уже запускался через `make dev`
со слабыми паролями из шаблона, сначала `make clean`: тома создавались со старыми секретами. `make prod` повторяем
при обновлении кода (`git pull && make prod`);
продление сертификата — `make cert-renew` в cron сервера раз в сутки. Первую организацию и владельца создаёт
`provision_organization` (команду печатает `make prod`), либо `SEED_DEMO=yes` в `.env` сажает демо-данные.
Снаружи открыт только edge: приложение по `https://<домен>`, Keycloak по `https://<домен>/auth`.

## Структура

| Часть | Что это | Документация |
|---|---|---|
| родитель (этот репозиторий) | compose, Makefile, `config/`, PKI, мониторинг, кросс-сервисные доки | [docs/](docs/) |
| `shifts/` | Python-сервис: HTTP API, worker outbox, cron | [docs/shifts/](docs/shifts/README.md) |
| `sched_services/` | инфраструктурная библиотека продукта, ADR 0010 | [docs/adr/0010](docs/adr/0010-product-infra-library.md) |
| `web/` | React PWA для всех ролей | [docs/web/](docs/web/README.md) |
| Keycloak | идентичность и вход | [docs/keycloak/](docs/keycloak/README.md) |
| edge-nginx | единственная точка входа снаружи | [docs/edge/](docs/edge/README.md) |
| PostgreSQL 16, Redis 7 | хранилище и лимиты | [docs/shifts/data-model.md](docs/shifts/data-model.md) |

## Документация

- Стандарт документации — [docs/doc_rules.md](docs/doc_rules.md); термины — [docs/glossary.md](docs/glossary.md).
- Дизайн — [docs/design/shift-replacement-core.md](docs/design/shift-replacement-core.md); решения — [docs/adr/](docs/adr/).
- Нагрузка и размеры — [docs/capacity.md](docs/capacity.md); стандарт метрик — [docs/observability.md](docs/observability.md).
- Сервис `shifts` — [docs/shifts/README.md](docs/shifts/README.md); runbook появляется в И3.

## Роадмап

[PLAN.md](PLAN.md).
