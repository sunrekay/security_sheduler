# События outbox

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик обработчиков `shifts-worker`. Узнает полный список событий outbox, их payload,
гарантии доставки, повторы и идемпотентность обработчиков. Границы: таблица `outbox` — [data-model.md](data-model.md).

## Перечень событий

Гарантия — at-least-once; обработчик проверяет состояние агрегата перед побочным эффектом и
не повторяет его. `event_type` — закрытый список; новый тип — аддитивное изменение с записью
здесь.

| `event_type` | Payload | Кто ставит | Обработчик делает |
|---|---|---|---|
| `notification.requested` | `{notification_id}` | сервис при создании уведомления | переводит `queued → sending`, вызывает адаптер канала, `sent`/`failed`; для `voice` создаёт `calls`. Для `inapp` событие не ставится: лента создаётся сразу в статусе `sent` в транзакции домена |
| `seat.assigned` | `{seat_id, seat_version_id}` | `assign_seat` | уведомление `seat_assigned`; ставит `confirmation.due`, если статус `planned` |
| `confirmation.due` | `{seat_id, seat_version_id, attempt_no}` | `seat.assigned`, повтор | если версия текущая — создаёт `confirmations` и уведомление; ставит следующий `confirmation.due` через `confirmation_retry_hours` либо `confirmation.deadline` |
| `confirmation.deadline` | `{seat_id, seat_version_id}` | `confirmation.due` | без ответа — `unconfirmed_action` |
| `search.opened` | `{search_id}` | сервис при открытии поиска | в режиме `board_only` — `stage = board` и только таймер `search.cutoff` на `cutoff_at`; иначе отбор кандидатов, `offers` этапа `messenger`, уведомления, таймер `search.messenger_timeout`, при `urgent` сразу `search.voice_next`, `search.cutoff` на `cutoff_at` |
| `search.messenger_timeout` | `{search_id}` | `search.opened` | если поиск активен — `stage = voice`, `search.voice_next` |
| `search.voice_next` | `{search_id}` | этап `voice` | следующий кандидат по рангу с `has_voice`, тихие часы и бюджет; исчерпание — эскалация |
| `search.voice_retry` | `{search_id, employee_id, attempt_no}` | исход `no_answer`/`busy`/`failed` | повторный звонок, если поиск активен |
| `search.cutoff` | `{search_id}` | `search.opened` | если поиск активен — эскалация |
| `search.filled` | `{search_id, filled_version_id}` | `assign_seat` | отменяет `queued` уведомления поиска; кандидатам без ответа ставит `answer = expired` и шлёт `offer_closed` |
| `search.closed` | `{search_id, close_reason}` | остановка поиска командиром (`stopped`), отмена наряда (`cancelled`) | та же очистка, что у `search.filled`; при `cancelled` текст `offer_closed` — «смена отменена» |
| `escalation.raised` | `{search_id}` | эскалация | версия `escalated`, уведомления командиру и администраторам |
| `search.horizon_check` | `{organization_id}` | cron каждые 15 мин | открывает поиски местам `open` в горизонте |
| `digest.daily` | `{organization_id, digest_date}` | cron | уведомление `digest` владельцу и администраторам по каналам матрицы [channels.md](channels.md) |
| `employee.status_changed` | `{employee_id, status}` | сервис при смене статуса | при `dismissed` и `suspended` отключает пользователя Keycloak, при `active` включает, `on_leave` логин не трогает; без логина — ничего |

Таймеры — те же строки с `available_at` в будущем. Крэш между COMMIT транзакции и обработкой
не теряет событие; тест-инвариант I5 — [testing.md](testing.md).

## Гарантии доставки

Выборка обработчика: `WHERE processed_at IS NULL AND available_at <= now() AND attempts < 5 AND (locked_until IS
NULL OR locked_until < now()) ORDER BY available_at LIMIT <OUTBOX_BATCH_SIZE> FOR UPDATE SKIP LOCKED`; аренда
`locked_until` — `OUTBOX_LEASE_SECONDS` ([config.md](config.md)). Повторы через 30 с, 5 мин, 30 мин, 2 ч, 6 ч; после пятой ошибки строка остаётся с `attempts = 5`,
считается в `shifts_outbox_dead_total` и перезапускается заданием `outbox_redrive`. Публикация только
из транзакции UnitOfWork (`uow.outbox.add`), прямой вызов адаптеров из сервисного слоя запрещён;
инвариант закреплён тестом-сторожем ([testing.md](testing.md), I5).
