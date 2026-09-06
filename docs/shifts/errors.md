# Ошибки HTTP API

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик клиента. Единый формат тела ошибки и полный маппинг код → HTTP; новый код добавляется
сюда тем же PR, что и в enum `src/exceptions.py`.

## Формат

Тело ошибки:

```json
{ "error": { "code": "SEAT_TAKEN", "message": "Место уже занято", "details": { "current_status": "planned" } } }
```

## Коды

| Код | HTTP | Когда |
|---|---|---|
| `VALIDATION` | 422 | схема запроса (Pydantic) |
| `DOMAIN_VALIDATION` | 400 | доменное правило: токен шаблона без окна, `comment` обязателен при предупреждениях, дата вне горизонта, недоступный `search_mode` |
| `TOKEN_INVALID` | 401 | нет или невалиден токен |
| `WEBHOOK_UNAUTHORIZED` | 401 | не прошла проверка подлинности вебхука |
| `FORBIDDEN` | 403 | роль или область не позволяет |
| `EMPLOYEE_NOT_FOUND`, `TEAM_NOT_FOUND`, `SITE_NOT_FOUND`, `RESOURCE_NOT_FOUND`, `TEMPLATE_NOT_FOUND`, `ASSIGNMENT_NOT_FOUND`, `DUTY_NOT_FOUND`, `SEAT_NOT_FOUND`, `SEARCH_NOT_FOUND` | 404 | сущность не существует или в другой организации |
| `SEAT_STATE_CONFLICT` | 409 | статус места не допускает операцию, либо `base_version_no` устарел |
| `SEAT_TAKEN` | 409 | место уже занято другим сотрудником |
| `SEARCH_ACTIVE` | 409 | у места уже есть активный поиск |
| `ALREADY_EXISTS` | 409 | нарушение уникальности: имя команды, объекта, ресурса, код окна, `login`, адрес канала, допуск; `details.field` |
| `RULE_BLOCKED` | 409 | назначение нарушает правило в режиме `block`; `details.rules` |
| `NOT_ELIGIBLE` | 409 | сотрудник не проходит фильтры; `details.filters` |
| `LOGIN_EXISTS` | 409 | у сотрудника уже есть логин |
| `RATE_LIMITED` | 429 | превышен лимит; `Retry-After` |
| `UPSTREAM_UNAVAILABLE` | 502 | JWKS Keycloak или Admin API недоступны |
| `SERVICE_UNAVAILABLE` | 503 | PostgreSQL или Redis недоступны; `Retry-After` |
| `INTERNAL` | 500 | прочее |

Единый перечень кодов — enum `src/exceptions.py`, маппинг — `src/api/exception_handlers.py`.
