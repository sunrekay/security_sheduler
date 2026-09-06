# Модель данных сервиса shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик, пишущий миграцию Alembic, модель или репозиторий. По документу миграция пишется без
чтения кода: все таблицы, поля, ограничения, индексы, перечисления и ключи Redis. Границы: семантика статусов
и переходов — [staffing.md](staffing.md), событий outbox — [events.md](events.md).

## Общие соглашения

- Ключи — `uuid`, `gen_random_uuid()`. Время — `timestamptz`, хранение и API в UTC, ISO-8601 с
  суффиксом `Z`. Местное время только в полях вида `*_local` и в настройках тихих часов.
- Каждая доменная таблица содержит `organization_id uuid NOT NULL` со ссылкой на
  `organizations(id)` и индексом; на всех таких таблицах включён RLS ([README сервиса](README.md)). Исключения —
  `calendar_norms`, `webhook_events`, `outbox` с `organization_id NULL` для заданий установки.
- `created_at timestamptz NOT NULL DEFAULT now()` везде; `updated_at` — только у изменяемых
  таблиц, обновляется ORM.
- Изменяемые таблицы правятся через сервисный слой и пишут `audit_records`. `seat_versions`
  неизменяема: триггер запрещает `UPDATE` и `DELETE`.
- Расширения PostgreSQL: `btree_gist` (исключающее ограничение назначений графика).
- Миграции — только Alembic, аддитивные; ломающее изменение — новая таблица или поле плюс план
  миграции данных.

## Перечисления

| Тип | Значения |
|---|---|
| `organization_status` | `active`, `suspended` |
| `employee_role` | `owner`, `admin`, `commander`, `guard` |
| `employee_status` | `active`, `on_leave`, `suspended`, `dismissed` |
| `channel_kind` | `telegram`, `max`, `email` — привязанные адреса сотрудника |
| `delivery_channel` | `inapp`, `telegram`, `max`, `email`, `voice` — канал доставки; `inapp` — лента интерфейса |
| `resource_kind` | `post`, `vehicle` |
| `duty_status` | `planned`, `cancelled` |
| `seat_status` | `planned`, `confirmed`, `open`, `searching`, `escalated`, `completed`, `no_show`, `cancelled` |
| `version_source` | `template`, `manual`, `booking`, `outreach`, `confirmation`, `attendance`, `system` |
| `reason_code` | `sick`, `family`, `transport`, `other`, `no_confirmation`, `schedule_ended`, `team_change`, `on_leave`, `suspended`, `dismissed`, `clearance_revoked`, `duty_cancelled`, `no_show_replacement` |
| `reported_via` | `commander`, `admin`, `confirmation_inapp`, `confirmation_messenger`, `confirmation_voice`, `system` |
| `search_state` | `active`, `filled`, `escalated`, `cancelled` |
| `search_stage` | `board`, `messenger`, `voice`, `escalated`; `board` — режим `board_only`, только доска и cutoff |
| `close_reason` | `accepted`, `booked`, `manual`, `exhausted`, `cutoff`, `stopped`, `cancelled` |
| `offer_answer` | `accepted`, `declined`, `no_answer`, `busy`, `failed`, `lost`, `expired` |
| `confirmation_answer` | `yes`, `no`, `no_answer`, `failed` |
| `notification_kind` | `confirmation`, `offer`, `offer_closed`, `seat_assigned`, `escalation`, `unconfirmed`, `schedule_conflict`, `digest` |
| `notification_status` | `queued`, `sending`, `sent`, `delivered`, `failed`, `cancelled` |
| `call_end_reason` | `completed`, `no_answer`, `busy`, `failed`, `cancelled` |
| `ivr_script` | `confirmation`, `offer` |
| `voice_provider` | `fake`; боевой провайдер выбирается в B-4 ([PLAN.md](../../PLAN.md)) |
| `rule_mode` | `block`, `warn`, `off` |
| `rule_code` | `R_ADJACENT`, `R_REST`, `R_WEEKLY_REST`, `R_PERIOD_NORM`, `R_OVERTIME_CAP` |
| `filter_code` | `F_STATUS`, `F_CLEARANCE`, `F_OVERLAP`, `F_REPLACED`, `F_UNREACHABLE` |
| `accounting_period` | `month`, `quarter`, `year` |
| `unconfirmed_action` | `notify_commander`, `open_seat` |
| `search_mode` | `board_only`, `messenger`, `full` |
| `attendance_result` | `completed`, `no_show` |
| `audit_entity` | `organization_settings`, `labor_policy`, `employee`, `employee_channel`, `team`, `team_member`, `site`, `resource`, `shift_window`, `clearance`, `schedule_template`, `schedule_assignment`, `duty` |

## Таблицы

Формат: поле · тип · null · default · ограничения. `organization_id`, `created_at`, `updated_at`
описаны в разделе «Общие соглашения» и в таблицах не повторяются.

### Организации

`organizations`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `slug` | text | нет | — | unique; `^[a-z0-9][a-z0-9-]{1,30}[a-z0-9]$` |
| `name` | text | нет | — | 1..200 символов |
| `timezone` | text | нет | `'Europe/Moscow'` | имя IANA |
| `keycloak_org_id` | text | да | — | unique |
| `status` | organization_status | нет | `active` | |

`organization_settings` — одна строка на организацию, `organization_id` PK.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `planning_horizon_days` | int | нет | 28 | 7..90 |
| `confirmation_enabled` | bool | нет | true | |
| `confirmation_lead_hours` | int | нет | 18 | 2..72 |
| `confirmation_retry_hours` | int | нет | 3 | 1..24 |
| `confirmation_max_attempts` | int | нет | 2 | 1..5 |
| `confirmation_deadline_hours` | int | нет | 6 | 1..48; < `confirmation_lead_hours` |
| `unconfirmed_action` | unconfirmed_action | нет | `notify_commander` | |
| `auto_search_enabled` | bool | нет | true | |
| `search_mode` | search_mode | нет | `board_only` | `messenger` и `full` доступны с B-3, B-4, иначе `DOMAIN_VALIDATION` |
| `search_horizon_hours` | int | нет | 72 | 6..336 |
| `messenger_wait_minutes` | int | нет | 15 | 1..180 |
| `voice_ring_seconds` | int | нет | 30 | 15..60 |
| `voice_attempts_per_candidate` | int | нет | 2 | 1..3 |
| `voice_retry_minutes` | int | нет | 20 | 1..120 |
| `voice_parallel_calls` | int | нет | 1 | 1..5 |
| `urgent_lead_hours` | int | нет | 6 | 1..24 |
| `urgent_parallel_calls` | int | нет | 3 | 1..5 |
| `escalate_before_hours` | int | нет | 3 | 1..24; < `urgent_lead_hours` |
| `quiet_hours_start` | time | нет | `22:00` | местное время организации |
| `quiet_hours_end` | time | нет | `07:00` | |
| `voice_daily_budget_kopecks` | int | да | — | > 0; NULL — без лимита |
| `attendance_auto_complete_hours` | int | да | — | 1..168; NULL — только вручную |
| `updated_by` | uuid | нет | — | FK `employees` |

Поля `messenger_*`, `voice_*`, `urgent_*` используются с каналами B-3, B-4 ([PLAN.md](../../PLAN.md), ADR 0011).

`labor_policies` — одна строка на организацию, `organization_id` PK.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `accounting_period` | accounting_period | нет | `month` | |
| `adjacent_mode` | rule_mode | нет | `block` | |
| `adjacent_gap_minutes` | int | нет | 0 | 0..180 |
| `rest_mode` | rule_mode | нет | `warn` | |
| `min_rest_minutes` | int | нет | 720 | 60..1440 |
| `weekly_rest_mode` | rule_mode | нет | `warn` | |
| `weekly_rest_minutes` | int | нет | 2520 | 1440..4320 |
| `period_norm_mode` | rule_mode | нет | `warn` | |
| `overtime_cap_mode` | rule_mode | нет | `warn` | |
| `overtime_cap_minutes` | int | нет | 7200 | 0..14400 |
| `updated_by` | uuid | нет | — | FK `employees` |

`calendar_norms` — общая для установки, без `organization_id`.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `country` | char(2) | нет | `'RU'` | |
| `year` | int | нет | — | 2020..2100 |
| `month` | int | нет | — | 1..12 |
| `norm_minutes` | int | нет | — | > 0; норма при 40-часовой неделе |

Уникальность: `(country, year, month)`.

### Сотрудники и команды

`employees`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `full_name` | text | нет | — | 1..200 |
| `phone` | text | да | — | E.164 `^\+[1-9][0-9]{7,14}$` |
| `voice_enabled` | bool | нет | true | звонить ли на `phone` |
| `role` | employee_role | нет | — | |
| `is_schedulable` | bool | нет | true | |
| `status` | employee_status | нет | `active` | |
| `login` | text | да | — | `^[a-z][a-z0-9_]{2,31}$`; unique `(organization_id, login)` |
| `idp_subject` | text | да | — | unique; `sub` Keycloak |
| `hired_at` | date | да | — | |
| `dismissed_at` | date | да | — | ≥ `hired_at` |
| `note` | text | да | — | ≤ 1000 |

Индексы: `(organization_id, status)`, `(organization_id, role)`. Имя пользователя Keycloak
`<slug>.<login>` — производное, не хранится.

`employee_channels`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `employee_id` | uuid | нет | — | FK |
| `kind` | channel_kind | нет | — | |
| `address` | text | нет | — | 1..200: chat_id либо email |
| `is_active` | bool | нет | true | |
| `priority` | smallint | нет | 100 | 1..1000; меньше — раньше |
| `verified_at` | timestamptz | да | — | |

Уникальность: `(employee_id, kind)`; `(organization_id, kind, address)`.

`channel_link_codes`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `employee_id` | uuid | нет | — | FK |
| `kind` | channel_kind | нет | — | `telegram` или `max` |
| `code` | text | нет | — | `^[0-9]{6}$` |
| `expires_at` | timestamptz | нет | — | `created_at + 15 мин` |
| `used_at` | timestamptz | да | — | |

Частичная уникальность: `(code) WHERE used_at IS NULL`.

`teams`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `name` | text | нет | — | 1..100; unique `(organization_id, name)` |
| `commander_id` | uuid | нет | — | FK `employees`, роль `commander`, `admin` или `owner` |
| `is_active` | bool | нет | true | |
| `created_by` | uuid | нет | — | FK `employees` |

`team_members`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `team_id` | uuid | нет | — | FK |
| `employee_id` | uuid | нет | — | FK |
| `joined_at` | timestamptz | нет | `now()` | |
| `left_at` | timestamptz | да | — | ≥ `joined_at` |

Частичная уникальность: `(employee_id) WHERE left_at IS NULL` — одна активная команда.

### Объекты, ресурсы, допуски

`sites`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `name` | text | нет | — | 1..200; unique `(organization_id, name)` |
| `address` | text | да | — | ≤ 500 |
| `timezone` | text | нет | часовой пояс организации | имя IANA |
| `is_active` | bool | нет | true | |

`resources`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `site_id` | uuid | нет | — | FK |
| `kind` | resource_kind | нет | — | |
| `name` | text | нет | — | 1..100; unique `(site_id, name)` |
| `headcount` | smallint | нет | 1 | 1..2 |
| `team_id` | uuid | да | — | FK `teams`; команда, закрывающая ресурс |
| `is_active` | bool | нет | true | |

`shift_windows`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `resource_id` | uuid | нет | — | FK |
| `code` | text | нет | — | `^[A-Z][A-Z0-9]{0,7}$`; unique `(resource_id, code)` |
| `starts_local` | time | нет | — | местное время объекта |
| `duration_minutes` | int | нет | 720 | 60..1440 |
| `paid_minutes` | int | нет | = `duration_minutes` | 1..`duration_minutes` |
| `is_active` | bool | нет | true | |

`clearances`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `employee_id` | uuid | нет | — | FK |
| `site_id` | uuid | нет | — | FK |
| `granted_at` | date | нет | — | |
| `expires_at` | date | да | — | ≥ `granted_at`; NULL — бессрочно |
| `revoked_at` | timestamptz | да | — | |
| `created_by` | uuid | нет | — | FK `employees` |

Частичная уникальность: `(employee_id, site_id) WHERE revoked_at IS NULL`.

### График

`schedule_templates`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `name` | text | нет | — | 1..100; unique `(organization_id, name)` |
| `cycle` | text[] | нет | — | 2..31 элементов; каждый `-` или код окна |
| `is_active` | bool | нет | true | |

`schedule_assignments`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `employee_id` | uuid | нет | — | FK |
| `template_id` | uuid | нет | — | FK |
| `resource_id` | uuid | нет | — | FK |
| `anchor_date` | date | нет | — | |
| `valid_from` | date | нет | — | |
| `valid_to` | date | да | — | ≥ `valid_from`; NULL — бессрочно |
| `created_by` | uuid | нет | — | FK `employees` |

Исключающее ограничение: `EXCLUDE USING gist (employee_id WITH =, daterange(valid_from,
valid_to, '[]') WITH &&)`. При создании сервис проверяет, что все токены шаблона, кроме `-`,
есть среди активных окон ресурса; иначе `DOMAIN_VALIDATION`.

`schedule_exceptions` — точечная правка дня назначения (ADR 0024)

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `assignment_id` | uuid | нет | — | FK `schedule_assignments` |
| `day` | date | нет | — | unique `(assignment_id, day)` |
| `window_code` | text | да | — | 1..8; NULL — выходной |
| `comment` | text | да | — | ≤ 200 |
| `created_by` | uuid | нет | — | FK `employees` |

Токен дня: исключение важнее цикла. День вне периода назначения и день раньше сегодняшнего
сервис не принимает; `window_code` проверяется по активным окнам ресурса.

### Наряды и места

`duties`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `resource_id` | uuid | нет | — | FK |
| `window_code` | text | нет | — | код окна на момент генерации |
| `duty_date` | date | нет | — | местная дата начала |
| `starts_at` | timestamptz | нет | — | |
| `ends_at` | timestamptz | нет | — | > `starts_at` |
| `paid_minutes` | int | нет | — | копия окна на момент генерации |
| `required_headcount` | smallint | нет | — | 1..2 |
| `status` | duty_status | нет | `planned` | |
| `cancelled_at` | timestamptz | да | — | |
| `cancelled_by` | uuid | да | — | FK `employees` |

Уникальность: `(resource_id, duty_date, window_code)`. Индекс: `(organization_id, starts_at)`.
`window_code` и `paid_minutes` копируются намеренно: изменение окна не переписывает историю.

`seats`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `duty_id` | uuid | нет | — | FK |
| `position` | smallint | нет | — | 1..2; unique `(duty_id, position)` |
| `current_version_id` | uuid | нет | — | FK `seat_versions`, `DEFERRABLE INITIALLY DEFERRED` |
| `current_status` | seat_status | нет | — | копия статуса последней версии |
| `current_employee_id` | uuid | да | — | копия сотрудника последней версии |

Индексы: `(organization_id, current_status)`; `(current_employee_id) WHERE current_employee_id
IS NOT NULL`. Поля `current_*` — материализация для выборок, обновляются в транзакции вставки
версии; тест-инвариант I2 ([testing.md](testing.md)) проверяет совпадение с последней версией.

`seat_versions` — неизменяемая.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `seat_id` | uuid | нет | — | FK |
| `version_no` | int | нет | — | ≥ 1; unique `(seat_id, version_no)` |
| `status` | seat_status | нет | — | |
| `employee_id` | uuid | да | — | FK; NOT NULL при `planned`, `confirmed`, `completed`, `no_show`; NULL при `open`, `searching`, `escalated`; при `cancelled` — как в предыдущей версии |
| `source` | version_source | нет | — | |
| `actor_employee_id` | uuid | да | — | FK; NULL — система |
| `reason_code` | reason_code | да | — | |
| `comment` | text | да | — | ≤ 500 |
| `rule_warnings` | text[] | нет | `'{}'` | коды `rule_code` |
| `search_id` | uuid | да | — | FK `searches` |
| `offer_id` | uuid | да | — | FK `offers` |
| `effective_from` | timestamptz | да | — | начало работы по версии; NULL — `duty.starts_at` |

Индексы: `(employee_id, created_at)`, `(organization_id, created_at)`.

`absences`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `seat_id` | uuid | нет | — | FK |
| `seat_version_id` | uuid | нет | — | FK; unique; версия `open` |
| `employee_id` | uuid | нет | — | FK; кто не выйдет |
| `reported_via` | reported_via | нет | — | `owner` пишется как `admin` |
| `reason_code` | reason_code | нет | — | |
| `comment` | text | да | — | ≤ 500 |
| `reported_at` | timestamptz | нет | — | |
| `lead_minutes` | int | нет | — | ≥ 0; `duty.starts_at − reported_at` |

Индекс: `(organization_id, employee_id, reported_at)`.

### Поиск

`searches`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `seat_id` | uuid | нет | — | FK |
| `state` | search_state | нет | `active` | |
| `stage` | search_stage | нет | — | `board` в режиме `board_only`, иначе `messenger` при открытии |
| `urgent` | bool | нет | — | |
| `opened_at` | timestamptz | нет | — | |
| `messenger_started_at` | timestamptz | да | — | |
| `voice_started_at` | timestamptz | да | — | |
| `cutoff_at` | timestamptz | нет | — | `duty.starts_at − escalate_before_hours` |
| `closed_at` | timestamptz | да | — | |
| `close_reason` | close_reason | да | — | NOT NULL при `state ≠ active` |
| `filled_version_id` | uuid | да | — | FK `seat_versions` |
| `policy_snapshot` | jsonb | нет | — | значения `organization_settings` на момент открытия |

Частичная уникальность: `(seat_id) WHERE state = 'active'`. Индекс: `(organization_id, state)`.

`search_candidates`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `search_id` | uuid | нет | — | FK; unique `(search_id, employee_id)` |
| `employee_id` | uuid | нет | — | FK |
| `rank` | int | да | — | ≥ 1; NULL — исключён |
| `excluded_by` | text[] | нет | `'{}'` | коды `filter_code` и `rule_code` в режиме `block` |
| `warnings` | text[] | нет | `'{}'` | коды `rule_code` в режиме `warn` |
| `in_team` | bool | нет | — | |
| `extra_shifts_in_period` | int | нет | — | |
| `last_offer_at` | timestamptz | да | — | |
| `rest_before_minutes` | int | да | — | |
| `rest_after_minutes` | int | да | — | |
| `has_messenger` | bool | нет | — | |
| `has_voice` | bool | нет | — | |

`offers`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `search_id` | uuid | нет | — | FK |
| `employee_id` | uuid | нет | — | FK |
| `channel` | delivery_channel | нет | — | `telegram`, `max`, `voice` |
| `attempt_no` | smallint | нет | 1 | ≥ 1 |
| `notification_id` | uuid | да | — | FK `notifications` |
| `sent_at` | timestamptz | да | — | |
| `delivered_at` | timestamptz | да | — | |
| `answered_at` | timestamptz | да | — | |
| `answer` | offer_answer | да | — | NULL — ответа нет |

Уникальность: `(search_id, employee_id, channel, attempt_no)`.

`confirmations`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `seat_id` | uuid | нет | — | FK |
| `seat_version_id` | uuid | нет | — | FK; версия `planned` |
| `employee_id` | uuid | нет | — | FK |
| `channel` | delivery_channel | нет | — | `inapp`, `telegram`, `max`, `voice` |
| `attempt_no` | smallint | нет | 1 | ≥ 1; unique `(seat_version_id, attempt_no)` |
| `notification_id` | uuid | да | — | FK |
| `sent_at` | timestamptz | да | — | |
| `answered_at` | timestamptz | да | — | |
| `answer` | confirmation_answer | да | — | |

### Доставка

`notifications`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `employee_id` | uuid | нет | — | FK; получатель |
| `kind` | notification_kind | нет | — | |
| `channel` | delivery_channel | нет | — | `inapp` — `sent` при создании, `delivered` при чтении в ленте |
| `template_params` | jsonb | нет | — | ключи из закрытого списка ниже |
| `status` | notification_status | нет | `queued` | |
| `attempts` | smallint | нет | 0 | 0..5 |
| `last_error` | text | да | — | без персональных данных |
| `provider_ref` | text | да | — | id сообщения или звонка у провайдера |
| `scheduled_at` | timestamptz | нет | — | |
| `sent_at` | timestamptz | да | — | |
| `delivered_at` | timestamptz | да | — | |
| `read_at` | timestamptz | да | — | отметка прочтения `POST /me/notifications/{id}/read`, только `inapp` |

Индекс: `(status, scheduled_at)`. Допустимые ключи `template_params`: `site_name`,
`resource_name`, `starts_local`, `ends_local`, `duration_hours`, `duty_date_local`, `seat_id`,
`search_id`, `offer_id`, `confirmation_id`, `candidates_summary` (только для `escalation`:
список `{employee_id, channel, answer}`), `digest_date`. Тексты сообщений собираются из
шаблонов кода по `kind` и `channel`, в базе не хранятся.

`calls`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `notification_id` | uuid | нет | — | FK |
| `employee_id` | uuid | нет | — | FK |
| `provider` | voice_provider | нет | — | |
| `provider_call_id` | text | нет | — | unique |
| `script` | ivr_script | нет | — | |
| `started_at` | timestamptz | нет | — | |
| `answered_at` | timestamptz | да | — | |
| `ended_at` | timestamptz | да | — | |
| `end_reason` | call_end_reason | да | — | |
| `dtmf` | text | да | — | ≤ 8 символов |
| `duration_seconds` | int | да | — | ≥ 0 |
| `cost_kopecks` | int | да | — | ≥ 0 |

### Инфраструктурные

`outbox` — transactional outbox и таймеры; `organization_id` может быть NULL.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `event_type` | text | нет | — | из [events.md](events.md) |
| `aggregate_type` | text | нет | — | `seat`, `search`, `notification`, `organization`, `employee` |
| `aggregate_id` | uuid | нет | — | |
| `payload` | jsonb | нет | — | схема по `event_type`, [events.md](events.md) |
| `occurred_at` | timestamptz | нет | `now()` | |
| `available_at` | timestamptz | нет | `now()` | таймер: обработка не раньше |
| `attempts` | smallint | нет | 0 | 0..5 |
| `locked_until` | timestamptz | да | — | аренда обработчика, длительность `OUTBOX_LEASE_SECONDS` |
| `processed_at` | timestamptz | да | — | |
| `last_error` | text | да | — | |

Частичный индекс: `(available_at) WHERE processed_at IS NULL`. Семантика выборки, аренды и
повторов — [events.md](events.md); обработанные строки старше `OUTBOX_RETENTION_DAYS` удаляет cron
([config.md](config.md)).

`webhook_events` — дедупликация входящих вебхуков, без `organization_id`.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `provider` | text | нет | — | `telegram`, `max`, значение `voice_provider` |
| `provider_event_id` | text | нет | — | unique `(provider, provider_event_id)` |
| `received_at` | timestamptz | нет | `now()` | |
| `processed_at` | timestamptz | да | — | |

`audit_records`

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `id` | uuid | нет | `gen_random_uuid()` | PK |
| `entity` | audit_entity | нет | — | |
| `entity_id` | uuid | нет | — | |
| `actor_employee_id` | uuid | да | — | NULL — система |
| `action` | text | нет | — | `create`, `update`, `delete` |
| `diff` | jsonb | нет | — | `{поле: {"from": …, "to": …}}`; секретов нет |

Индекс: `(organization_id, created_at)`. Пишется в той же транзакции, что изменение.

`employee_workloads` — материализованный агрегат, `employee_id` PK.

| Поле | Тип | Null | Default | Ограничения |
|---|---|---|---|---|
| `last_shift_end_at` | timestamptz | да | — | `ends_at` последнего наряда, где сотрудник стоит в текущей версии места со статусом `planned`, `confirmed` или `completed` и `ends_at ≤ now()` |
| `next_shift_start_at` | timestamptz | да | — | |
| `period_start` | date | нет | — | начало текущего учётного периода |
| `period_paid_minutes` | int | нет | 0 | |
| `period_norm_minutes` | int | нет | 0 | |
| `year_paid_minutes` | int | нет | 0 | |
| `year_norm_minutes` | int | нет | 0 | |
| `extra_shifts_in_period` | int | нет | 0 | версии с `source ∈ {booking, outreach, manual}` после `open` |
| `last_offer_at` | timestamptz | да | — | |
| `updated_at` | timestamptz | нет | `now()` | |

Пересчёт — в транзакции каждой версии места сотрудника и каждого предложения ему; полный
пересчёт всех агрегатов — задание cron раз в сутки (самокоррекция).

## Ключи Redis

| Ключ | Назначение | TTL |
|---|---|---|
| `rl:voice:{provider}` | скользящее окно частоты вызовов к провайдеру телефонии | 60 с |
| `rl:telegram:{bot_id}` | лимит 30 сообщений/с | 1 с |
| `rl:max:{bot_id}` | лимит по документации MAX | 1 с |
| `lock:cron:{job}:{organization_id}` | блокировка задания на организацию | 600 с |
| `lock:cron:{job}` | блокировка задания установки | 600 с |

Ключи строятся билдерами библиотеки, освобождение блокировок — Lua. Redis недоступен →
`503` на операциях, которым он нужен; чтение графика и запись версий от Redis не зависят.
