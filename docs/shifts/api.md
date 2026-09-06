# HTTP API сервиса shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик клиента (`web`, боты, интеграции) и автор тестов. По документу пишутся клиент и тест
без чтения кода. Границы: коды ошибок — [errors.md](errors.md), права ролей — [README.md](README.md),
вебхуки провайдеров на уровне портов — [channels.md](channels.md).

## Общие правила

Префикс `/api/v1`; `Authorization: Bearer <access>`; тела `application/json`;
время — UTC ISO-8601. Пагинация списков — `limit` 1..200 (по умолчанию 50) и непрозрачный
`cursor`; усечение без сигнала запрещено. Изменение места идемпотентно через
`base_version_no`: клиент присылает номер версии, которую видел; несовпадение — `409
SEAT_STATE_CONFLICT`, повтор уже применённого запроса даёт тот же `409`, а не второй эффект. Остальные мутации не
идемпотентны: повтор `POST` даёт `ALREADY_EXISTS` там, где есть уникальность, и дубль там, где
её нет (например, `POST /employees` без `login`).
Область видимости по ролям — [README сервиса](README.md); чужая организация — `404`. `owner` имеет все права `admin` и в таблицах
ролей не повторяется.

Формат тела ошибки и полный перечень кодов — [errors.md](errors.md).

## Перечень эндпоинтов

| Метод и путь | Роли | Назначение |
|---|---|---|
| `GET /me` | все | сотрудник, роль, организация, каналы |
| `GET,POST /employees`; `GET,PATCH /employees/{id}` | `admin` | сотрудники |
| `GET /me/subordinates` | `commander`, `admin` | состав команд командира без него самого (администратору — всех команд): `employee_id`, `full_name`, `phone`, `status`, `is_schedulable`, `team_id`, `team_name`, `joined_at` |
| `GET /employees/{id}/summary` | `admin`, `owner`; `commander` по подчинённым; сотрудник — о себе | сводка сотрудника (ADR 0022): `period_start`, `period_end`, `paid_minutes`, `norm_minutes` (`null` без календаря), `load_percent` (`null` без нормы), `extra_shifts`; за 90 дней `absences`, `absences_under_2h`, `no_shows`, `last_absence_at`; `next_confirmation` (`seat_id`, `starts_at`, `due_at`) или `null`; `declined_open`, `unconfirmed_soon`; `403 FORBIDDEN` вне области |
| `GET /employees/{id}/seats?from&to` | `admin`; `commander` по составу своих команд; сотрудник — свои | график сотрудника: список представлений места за период (≤ 92 дней); `403 FORBIDDEN` вне области |
| `POST /employees/{id}/login` | `admin` | выдача логина: тело `login` (`^[a-z][a-z0-9_]{2,31}$`) и `password` (8..64 символов, цифра и строчная буква; без него — сгенерированный); ответ `201` с `username`, `password` один раз; `409 LOGIN_EXISTS`, `400 DOMAIN_VALIDATION` при нарушении политики |
| `POST /employees/{id}/login/reset-password` | `admin` | новый пароль: тело `password` необязательно (те же правила), ответ `200` с `password` один раз; `404 LOGIN_NOT_FOUND` без логина |
| `GET /me/notifications?unread`; `POST /me/notifications/{id}/read` | все с логином | лента уведомлений |
| `POST /me/channels/link-code`; `DELETE /me/channels/{kind}` | все с логином | привязка мессенджера, с B-3 |
| `GET,POST /teams`; `PATCH /teams/{id}` | `commander`, `admin` | команды |
| `POST,DELETE /teams/{id}/members/{employee_id}`; `PUT /teams/{id}/resources` | `commander` своей, `admin` | состав и ресурсы |
| `GET,POST /sites`; `PATCH /sites/{id}` | `admin` | объекты |
| `GET,POST /resources`; `PATCH /resources/{id}`; `PUT /resources/{id}/windows` | `admin` | ресурсы и окна |
| `POST,DELETE /employees/{id}/clearances/{site_id}` | `admin` | допуски; ответ `POST` несёт `restored_seats` — сколько будущих мест, открытых отзывом и ещё свободных, вернулись сотруднику (ADR 0019) |
| `PATCH /employees/{id}` со `status=dismissed` | `admin` | увольнение: открывает будущие места (I17) и снимает все действующие допуски сотрудника; выдача допуска уволенному отвечает `DOMAIN_VALIDATION` (ADR 0023) |
| `GET,POST /schedule-templates`; `PATCH /schedule-templates/{id}` | `admin` | шаблоны |
| `GET,POST /schedule-assignments`; `PATCH /schedule-assignments/{id}` | `admin` | назначения графика (`valid_to`) |
| `GET /shift-windows` | `admin` | каталог активных окон организации для конструктора графика (ADR 0024): `window_id`, `resource_id`, `resource_name`, `site_name`, `code`, `starts_local`, `duration_minutes`, `paid_minutes` |
| `GET /schedule-assignments/{id}/plan?from&to` | `admin` | план назначения по дням (ADR 0024), период не больше 92 дней |
| `PUT,DELETE /schedule-assignments/{id}/exceptions/{day}` | `admin` | правка одного дня и возврат его к циклу (ADR 0024) |
| `GET /duties?from&to&team_id\|site_id`; `POST /duties/{id}/cancel` | `commander`, `admin`, `owner` | наряды команды |
| `GET /seats/mine?from&to` | все с `is_schedulable` | свои места и места, от которых вызывающий отказался, пока они свободны (`absence`, ADR 0015) |
| `GET /seats/open?from&to` | `guard`, `commander` | доска: открытые места, доступные вызывающему |
| `GET /seats/{id}/assignable` | `commander`, `admin`, `owner` по области места | кого можно поставить на место (ADR 0022): `employee_id`, `full_name`, `eligible`, `excluded_by`, `warnings`, `rest_before_minutes`; командиру — подчинённые, администратору — все в графике; порядок: подходят, с предупреждениями, исключены |
| `GET /seats/{id}`; `GET /seats/{id}/versions` | по области: посты команд командира и места его подчинённых (ADR 0021) | место и история |
| `POST /seats/{id}/confirm` | сотрудник места | подтверждение своей смены |
| `POST /seats/{id}/decline` | сотрудник места | отказ от своей смены: невыход от первого лица |
| `POST /seats/{id}/book` | `guard`, `commander` | бронирование |
| `POST /seats/{id}/absence` | `commander`, `admin` | невыход |
| `POST /seats/{id}/assign` | `commander`, `admin` | назначение вручную |
| `POST /seats/{id}/attendance` | `commander`, `admin` | факт выхода |
| `POST /seats/{id}/search`; `POST /searches/{id}/stop` | `commander`, `admin` | запуск поиска из `open` и повторный из `escalated` (место → `searching`, новый поиск с `iteration + 1`, ADR 0021); остановка |
| `GET /searches?state`; `GET /searches/{id}` | `commander`, `admin`, `owner` | поиски со сводкой места (`site_name`, `resource_name`, `window_code`, `starts_at`, `ends_at`, `timezone`, `replaced_employee_name`, `candidates_total` — ADR 0017; `assigned_employee_id`, `assigned_employee_name` — кто взял смену, ADR 0018; `candidates_eligible`, `candidates_warned`, `candidates_excluded`, `iteration`, `seat_status`, `current_search_id` — ADR 0020), кандидаты и предложения (с `employee_name`, ADR 0016) |
| `GET,PUT /organization/settings`; `GET,PUT /organization/labor-policy` | `admin`, `owner` | настройки |
| `GET /reports/staffing`, `/reports/absences`, `/reports/searches`, `/reports/hours?format=json\|xlsx` | `owner`, `admin`; `commander` по командам | сводки |
| `POST /webhooks/telegram`, `/webhooks/max`, `/webhooks/voice/{provider}` | провайдер | входящие события |
| `GET /health`, `GET /ready`, `GET /metrics` | внутренняя сеть | состояние и метрики |

Источник истины — OpenAPI-схема сервиса; начиная с И1 этот файл генерируется из неё. До этого ниже
ручные контракты операций с местом: они несут семантику конкурентного доступа. Остальные эндпоинты
получают полные контракты вместе с реализацией модуля.

## План назначения графика

`GET /schedule-assignments/{assignment_id}/plan?from=YYYY-MM-DD&to=YYYY-MM-DD` — что стоит у
сотрудника по дням. Период ограничен периодом назначения и не может быть длиннее 92 дней
(`DOMAIN_VALIDATION`). Массив в порядке дат, элемент:

| Поле | Тип | Описание |
|---|---|---|
| `day` | date | дата в зоне объекта |
| `window_code` | string\|null | код окна; `null` — выходной |
| `source` | `cycle`\|`exception` | из цикла шаблона или из правки дня |
| `starts_at`, `ends_at` | datetime\|null | границы смены в UTC; `null` в выходной |
| `duty_id`, `seat_id` | uuid\|null | наряд и место сотрудника, если они уже созданы |
| `seat_status` | enum\|null | статус этого места |
| `comment` | string\|null | комментарий правки |

`PUT /schedule-assignments/{assignment_id}/exceptions/{day}` — тело `{"window_code": "N"\|null,
"comment": "текст"\|null}`; `null` в `window_code` означает выходной. `DELETE` того же адреса
возвращает день к циклу. День должен быть не раньше сегодняшнего и внутри периода назначения,
код окна — среди действующих окон ресурса; иначе `DOMAIN_VALIDATION`, отсутствие правки на
`DELETE` — `NOT_FOUND`. Ответ обеих операций:

| Поле | Тип | Описание |
|---|---|---|
| `day` | date | день правки |
| `window_code` | string\|null | что теперь стоит на этот день |
| `duties_created`, `seats_created` | int | наряд и место, созданные сразу же |
| `released_seats` | int | места сотрудника, освобождённые правкой; по ним запускается поиск замены |

## Представление места

```json
{
  "seat_id": "6f1d2c3e-0000-4000-8000-000000000001",
  "duty": {
    "duty_id": "6f1d2c3e-0000-4000-8000-000000000002",
    "site_id": "6f1d2c3e-0000-4000-8000-000000000003",
    "site_name": "Заря",
    "resource_id": "6f1d2c3e-0000-4000-8000-000000000004",
    "resource_name": "Пост 1",
    "resource_kind": "post",
    "window_code": "D",
    "starts_at": "2026-09-10T05:00:00Z",
    "ends_at": "2026-09-10T17:00:00Z",
    "paid_minutes": 660
  },
  "position": 1,
  "version": {
    "version_no": 3,
    "status": "searching",
    "employee_id": null,
    "source": "system",
    "reason_code": null,
    "comment": null,
    "rule_warnings": [],
    "effective_from": null,
    "created_at": "2026-09-08T14:02:11Z",
    "actor_employee_id": null,
    "employee_name": null,
    "actor_name": null
  },
  "replaced_employee_name": "Иван Петров"
}
```

Рядом с идентификаторами версия несёт имена: `employee_name` и `actor_name` (`null`, когда сотрудник
скрыт или отсутствует) — ADR 0016; кандидаты и предложения `GET /searches/{id}` несут `employee_name`.
Для `guard` поле `employee_id` в чужих версиях не возвращается, кроме мест того же наряда:
напарника по наряду сотрудник видит. В ответе `GET /seats/open` к
представлению добавляется `"warnings": ["R_WEEKLY_REST"]` — предупреждения для вызывающего.
В `duty` есть `timezone` — IANA-зона объекта (`sites.timezone`), в ней клиент показывает время смены.
Поле `replacement` (bool): у места уже была версия с сотрудником и сейчас оно свободно — внеплановая
смена после отказа или невыхода; `false` — место не закрыто графиком. Интерфейс охранника показывает
внеплановые смены отдельным разделом.

Поле `replaced_employee_name` — кого заменяют на этом месте: последний сотрудник, отличный от текущего (у
свободного места — последний вообще); `null`, если место никто не занимал или сотрудник вернулся сам; для
охранника скрыто там же, где скрыт `employee_id`. Поле `absence` (объект или `null`) заполняется только в `GET /seats/mine`: отказ вызывающего от этого места
(или его невыход, зафиксированный командиром), пока место свободно — `reason_code` (`sick`, `family`, `transport`,
`other`), `comment` (string ≤ 500 или `null`), `reported_at` (UTC, ISO-8601). У такого места версия `open`,
`searching` или `escalated` и `replacement = true`; вернуться на него — `POST /seats/{id}/book` с текущим
`base_version_no`. Место, занятое другим сотрудником, в список не попадает (ADR 0015).

## Операции с местом

### `POST /seats/{seat_id}/book`

Бронирование места вызывающим. Авторизация: Bearer, роль `guard` или `commander`,
`is_schedulable = true`.

- Запрос: `base_version_no` — int ≥ 1, обязателен.

```json
{ "base_version_no": 3 }
```

- Ответ `200`: представление места с новой версией `planned` или `confirmed`,
  `source = "booking"`.
- Ошибки: `SEAT_NOT_FOUND`, `FORBIDDEN`, `SEAT_STATE_CONFLICT` (статус не `open`, `searching`,
  `escalated`, либо `base_version_no` устарел), `SEAT_TAKEN`, `NOT_ELIGIBLE` (`F_STATUS`, `F_CLEARANCE`,
  `F_OVERLAP`), `RULE_BLOCKED`, `SERVICE_UNAVAILABLE`.
- Идемпотентность: через `base_version_no`. Лимит: 30 запросов в минуту на сотрудника.
- Возврат на свою смену после отказа — то же бронирование: при `source = booking` и `manual` бывший
  сотрудник места не исключается фильтром `F_OVERLAP` (ADR 0015); кандидатом поиска он по-прежнему не становится.

### `POST /seats/{seat_id}/absence`

Фиксация невыхода сотрудника, назначенного на место. Авторизация: `commander` ресурса,
`admin`, `owner`.

- Запрос: `base_version_no` int ≥ 1; `reason_code` из `sick`, `family`, `transport`, `other`;
  `comment` string ≤ 500, необязателен.

```json
{ "base_version_no": 2, "reason_code": "sick", "comment": "позвонил в 07:40" }
```

- Ответ `200`:

```json
{
  "seat": { "seat_id": "6f1d2c3e-0000-4000-8000-000000000001", "version": { "version_no": 3, "status": "searching", "employee_id": null, "source": "manual", "reason_code": "sick", "comment": "позвонил в 07:40", "rule_warnings": [], "effective_from": null, "created_at": "2026-09-08T14:02:11Z" } },
  "search": { "search_id": "6f1d2c3e-0000-4000-8000-000000000010", "state": "active", "stage": "board", "urgent": false, "cutoff_at": "2026-09-10T02:00:00Z" }
}
```

  `search` равен `null`, если автопоиск выключен или место вне `search_horizon_hours`; тогда
  статус версии — `open`.
- Ошибки: `SEAT_NOT_FOUND`, `FORBIDDEN`, `SEAT_STATE_CONFLICT` (статус не `planned`/`confirmed`,
  либо `now ≥ starts_at` — использовать `attendance`), `VALIDATION`, `SERVICE_UNAVAILABLE`.
- Идемпотентность: через `base_version_no`. Лимит: нет.

### `POST /seats/{seat_id}/assign`

Назначение сотрудника вручную. Авторизация: `commander` ресурса, `admin`, `owner`.

- Запрос: `base_version_no` int ≥ 1; `employee_id` uuid; `comment` string ≤ 500 — обязателен,
  если назначение даёт предупреждения правил.

```json
{ "base_version_no": 3, "employee_id": "6f1d2c3e-0000-4000-8000-000000000020", "comment": "согласовано с сотрудником по телефону" }
```

- Ответ `200`: представление места, `source = "manual"`, `rule_warnings` заполнены.
- Ошибки: `SEAT_NOT_FOUND`, `EMPLOYEE_NOT_FOUND`, `FORBIDDEN`, `SEAT_STATE_CONFLICT`,
  `SEAT_TAKEN`, `NOT_ELIGIBLE` (`F_STATUS`, `F_CLEARANCE`, `F_OVERLAP`; `F_UNREACHABLE` не
  применяется), `RULE_BLOCKED`, `DOMAIN_VALIDATION` (нет `comment` при предупреждениях),
  `SERVICE_UNAVAILABLE`.
- Идемпотентность: через `base_version_no`. Лимит: нет.

### `POST /seats/{seat_id}/attendance`

Факт выхода. Авторизация: `commander` ресурса, `admin`, `owner`. Допустимо не раньше
`duty.starts_at`.

- Запрос: `base_version_no` int ≥ 1; `result` из `completed`, `no_show`; `search_replacement`
  bool, по умолчанию `false`, учитывается только при `no_show`; `comment` ≤ 500.

```json
{ "base_version_no": 4, "result": "no_show", "search_replacement": true, "comment": "не вышел, телефон недоступен" }
```

- Ответ `200`: `seat` — версия `no_show`; `replacement` — следующая версия `open`/`searching` с
  `effective_from`, либо `null`.
- Ошибки: `SEAT_NOT_FOUND`, `FORBIDDEN`, `SEAT_STATE_CONFLICT` (до `starts_at`; статус не
  `planned`/`confirmed`; `search_replacement` при остатке смены < 60 мин), `VALIDATION`.
- Идемпотентность: через `base_version_no`. Лимит: нет.

### `POST /seats/{seat_id}/confirm`

Подтверждение своей смены из интерфейса. Авторизация: сотрудник текущей версии места.

- Запрос: `{ "base_version_no": 2 }`.
- Ответ `200`: представление места, версия `confirmed`, `source = "confirmation"`.
- Ошибки: `SEAT_NOT_FOUND`, `FORBIDDEN`, `SEAT_STATE_CONFLICT` (статус не `planned`).

### `POST /seats/{seat_id}/decline`

Отказ от своей смены: ответ «не смогу» из ленты. Авторизация: сотрудник текущей версии места.
Допустимо до `duty.starts_at`.

- Запрос: `base_version_no` int ≥ 1; `reason_code` из `sick`, `family`, `transport`, `other`;
  `comment` string ≤ 500, необязателен.

```json
{ "base_version_no": 2, "reason_code": "family", "comment": "ребёнок заболел" }
```

- Ответ `200`: как у `POST /seats/{seat_id}/absence`: `seat` с версией `open` или `searching`,
  `source = "confirmation"`, и `search` либо `null`. Запись `absences` получает
  `reported_via = confirmation_inapp`. Отказ обратим: пока место свободно, оно остаётся в `GET /seats/mine`
  с полем `absence` (ADR 0015).
- Ошибки: `SEAT_NOT_FOUND`, `FORBIDDEN`, `SEAT_STATE_CONFLICT` (статус не `planned`/`confirmed`, либо
  `now ≥ starts_at`), `VALIDATION`.
- Идемпотентность: через `base_version_no`. Лимит: нет.

## Вебхуки

Вебхуки появляются вместе с каналами B-3, B-4; контракт зафиксирован заранее. Все вебхуки отвечают `200` за ≤ 200 мс: запись `webhook_events` (дубликат по
`provider_event_id` — `200` без действия), разбор события адаптером, действие в одной
транзакции (ответ на предложение или подтверждение вызывает `assign_seat` синхронно, чтобы
провайдер получил результат для ответной фразы или сообщения). Подлинность проверяет адаптер внутри
`parse_*` по правилам [channels.md](channels.md); провал — `401 WEBHOOK_UNAUTHORIZED`, тело не
обрабатывается. Ответ на событие `dtmf` —
`IvrDecision`, адаптер переводит его в формат провайдера. Лимит частоты вебхуков — на edge-nginx.
