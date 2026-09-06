# Стандарт наблюдаемости

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик любого сервиса установки и дежурный. Единые правила метрик, логов и
корреляции; без них дашборды разных процессов не складываются в одну картину. Границы: метрики
конкретного сервиса — в его `observability.md` ([shifts](shifts/observability.md)); механика
recorder-протокола и `trace_id_var` — стандарт prod-scope-python.

## Метрики

- Имена: `<svc>_<subsystem>_<name>_<unit>`; сервис `shifts` → префикс `shifts_`. Счётчики
  оканчиваются на `_total`, гистограммы — на единицу (`_seconds`, `_kopecks`), gauge — без суффикса.
  Библиотечные метрики сохраняют свой префикс (`gm_event_loop_lag_seconds`).
- Обязательный набор каждого HTTP-процесса: `<svc>_http_requests_total{method, route, status_class}` и
  `<svc>_http_request_duration_seconds{route}`; каждого async-процесса — `gm_event_loop_lag_seconds`;
  каждого обработчика очереди — `<svc>_outbox_pending`, `<svc>_outbox_oldest_age_seconds`,
  `<svc>_outbox_processed_total{event_type, outcome}`.
- Лейблы — только закрытые множества: значения перечислений из data-model сервиса, шаблоны
  маршрутов API, `status_class ∈ {2xx, 4xx, 5xx}`, `outcome` из фиксированного списка.
  Запрещены в лейблах: `organization_id`, `employee_id`, `seat_id`, телефоны, адреса чатов,
  любой свободный текст. Разрез по организациям делается отчётами из базы, не метриками.
- Recorder-протокол: `Noop` по умолчанию, Prometheus opt-in параметром `metrics=` в composition;
  коллекторы — module-level, повторный `build()` не дублирует их.
- `/metrics` отдаётся только во внутреннюю сеть; в TLS-режиме скрейп — `scheme: https` с клиентским
  сертификатом.

## Корреляция и логи

- `trace_id` — `ContextVar` библиотеки; выставляют и сбрасывают только границы процесса: HTTP
  middleware (из `X-Request-Id` или новый), обработчик outbox (из `outbox.id`), cron-задание.
  Слои логируют через `extra=log_extra(...)`.
- Логи структурные, JSON, поля: `ts`, `level`, `logger`, `msg`, `trace_id`, `organization_id`,
  `employee_id`, `event`; доменные идентификаторы по контексту (`seat_id`, `search_id`,
  `notification_id`). Только идентификаторы: телефоны, имена, адреса чатов, тексты сообщений,
  токены и значения claims в логах запрещены.
- `5xx` — `logger.error/exception` в exception_handlers; контрактные `4xx` — `WARNING` со
  структурой «метод путь → статус код»; Pydantic-422 — явный хендлер с логом.

## Health и ready

`GET /health` — процесс жив. `GET /ready` — обязательные зависимости отвечают и схема БД на `head`;
необязательные (Redis для лимитов) в ready не входят и видны gauge-метрикой `<svc>_redis_up`.

## Дашборды и алерты как код

`deploy/monitoring/grafana/<svc>.json` и `deploy/monitoring/alerts/<svc>.yaml` в родительском
репозитории, поднимаются `make tools`. Сервис без дашборда и алертов — незаконченная поставка.
Пороги алертов — в `observability.md` сервиса, единственное место.
