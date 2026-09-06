# Наблюдаемость сервиса shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — дежурный и разработчик. Health и ready, метрики сервиса с лейблами, поля логов, алерты и их
пороги. Следует кросс-сервисному стандарту [observability.md](../observability.md).

## Health и ready

`GET /health` — процесс жив. `GET /ready` — PostgreSQL отвечает и схема на `head`; Redis в ready
не входит, деградация видна в `shifts_redis_up`: чтение графика и запись версий от него не зависят.

## Логи

Формат, обязательные поля и запреты — [стандарт](../observability.md). Контекстные поля сервиса:
`seat_id`, `search_id`, `notification_id`, `call_id`, `job`.

## Метрики

Лейблы — только закрытые множества стандарта; `route` — шаблон пути из [api.md](api.md).

| Метрика | Тип | Лейблы | Смысл |
|---|---|---|---|
| `shifts_http_requests_total` | counter | `method`, `route`, `status_class` | RED: запросы |
| `shifts_http_request_duration_seconds` | histogram | `route` | RED: латентность |
| `shifts_db_pool_in_use` | gauge | — | занятые соединения пула |
| `shifts_redis_up` | gauge | — | 1 — Redis отвечает |
| `shifts_jwt_verify_total` | counter | `outcome ∈ {ok, invalid, upstream_unavailable}` | проверка токенов |
| `shifts_outbox_pending` | gauge | — | необработанных строк с `available_at ≤ now` |
| `shifts_outbox_oldest_age_seconds` | gauge | — | возраст старейшей необработанной строки |
| `shifts_outbox_processed_total` | counter | `event_type`, `outcome ∈ {ok, retry, dead}` | обработка событий |
| `shifts_outbox_dead_total` | counter | `event_type` | исчерпали попытки |
| `shifts_seat_transitions_total` | counter | `from`, `to`, `source` | переходы мест |
| `shifts_searches_closed_total` | counter | `close_reason`, `stage` | итоги поисков |
| `shifts_search_time_to_fill_seconds` | histogram | `urgent` | время от открытия до назначения |
| `shifts_offers_total` | counter | `channel`, `answer` | ответы на предложения |
| `shifts_confirmations_total` | counter | `channel`, `answer` | ответы на подтверждения |
| `shifts_notifications_total` | counter | `kind`, `channel`, `outcome ∈ {sent, failed, cancelled}` | доставка |
| `shifts_notification_send_duration_seconds` | histogram | `channel` | время вызова провайдера |
| `shifts_calls_total` | counter | `provider`, `end_reason` | звонки |
| `shifts_calls_active` | gauge | `provider` | текущие звонки |
| `shifts_calls_cost_kopecks_total` | counter | `provider` | расходы |
| `shifts_webhooks_total` | counter | `provider`, `result ∈ {ok, duplicate, unauthorized, error}` | входящие вебхуки |
| `shifts_cron_job_duration_seconds` | histogram | `job` | cron-задания |
| `shifts_cron_job_total` | counter | `job`, `outcome ∈ {ok, error, skipped_locked}` | исходы заданий |
| `gm_event_loop_lag_seconds` | histogram | — | лаг event loop, из библиотеки |

## Алерты

Код — `deploy/monitoring/alerts/shifts.yaml`, дашборд — `deploy/monitoring/grafana/shifts.json`,
поставляются с И4.

| Алерт | Условие | Уровень |
|---|---|---|
| `OutboxLag` | `shifts_outbox_oldest_age_seconds > 60` в течение 5 мин | страница |
| `OutboxDead` | рост `shifts_outbox_dead_total` за 15 мин | предупреждение |
| `HttpErrorRate` | доля `status_class="5xx"` > 1 % за 5 мин | страница |
| `LatencyBudget` | p95 `shifts_http_request_duration_seconds` по чтению выше бюджета [capacity.md](../capacity.md) за 10 мин | предупреждение |
| `JwksUnavailable` | `outcome="upstream_unavailable"` > 0 за 5 мин | страница |
| `CallFailures` | доля `end_reason ∈ {failed, busy}` > 50 % за 15 мин при ≥ 20 звонках; с B-4 | предупреждение |
| `EventLoopLag` | p99 `gm_event_loop_lag_seconds > 0.5` за 5 мин | предупреждение |
| `DbPoolSaturation` | `shifts_db_pool_in_use / размер пула > 0.9` за 5 мин | предупреждение |
| `CronJobFailed` | `outcome="error"` для `generate_duties` два запуска подряд | страница |
