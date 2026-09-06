# Keycloak — контракт конфигурации

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — администратор установки и разработчик `shifts`. Контракт realm как кода: клиенты, мапперы,
организации, имена пользователей, токены и роли Admin API. Границы: проверка токена в сервисе — стандарт
prod-scope-python (perimeter); переменные окружения сервиса — [shifts/config.md](../shifts/config.md).

## Роль компонента

Keycloak — единственный источник идентичности: логины, пароли, сессии, выпуск и ротация токенов,
JWKS. Сервис `shifts` проверяет токены офлайн через фасад `TokenVerifier` и берёт роли и области
из `employees` по `idp_subject`, не из токена. Организация продукта — сущность Organizations
Keycloak 26; имя пользователя включает `slug`, потому что имя уникально в realm; realm на
организацию отклонён ([ADR 0002](../adr/0002-keycloak-single-realm-organizations.md)). Отключение
пользователя при увольнении — событие `employee.status_changed` ([shifts/events.md](../shifts/events.md)).

## Контракт realm

Экспорт realm — `deploy/keycloak/realm-shifts.json`, импортируется при старте контейнера, импорт идемпотентен.

| Параметр | Значение |
|---|---|
| realm | `shifts`; сервер слушает `/auth` (`KC_HTTP_RELATIVE_PATH`), снаружи доступен только через edge `${PUBLIC_ORIGIN}/auth`, `KC_HOSTNAME=${PUBLIC_ORIGIN}/auth`, `KC_PROXY_HEADERS=xforwarded`; локально без edge — `http://localhost:8180/auth` |
| Клиент `web` | public, Authorization Code + PKCE, redirect URI — `${PUBLIC_ORIGIN}/*` (подставляется из окружения при импорте realm) плюс локальные `localhost:8080`, `localhost:5174`; маппер audience `shifts-api`; client scopes `acr`, `basic`, `email`, `profile`, `roles`, `web-origins` (без `basic` в access token нет `sub`, и API отвечает `401 TOKEN_INVALID`; без `organization` — обычная форма логин+пароль) |
| Клиент `shifts-admin` | confidential, client credentials; роли realm-management `manage-users`, `view-users`, `query-users`; используется `shifts-api` и `shifts-worker` для логинов и отключения пользователей |
| Клиент `shifts-provisioning` | confidential; роли `manage-realm`, `manage-users`, `view-users`, `view-clients` (последняя — только чтение, для проверки выданных токенов через evaluate-scopes) только для `shifts-cron`: создание организации Keycloak при онбординге (`python -m src.cron.run provision_organization`) и синхронизация её состава; секрет рантайму не выдаётся |
| Organizations | включены; одна организация Keycloak на `organizations.keycloak_org_id`; пользователь — член ровно одной, состав ведёт `sync_organization_members` |
| Имя пользователя | `<organizations.slug>.<employees.login>`; вход только по имени пользователя (`loginWithEmailAllowed=false`), форма входа на русском (`defaultLocale=ru`) |
| Access token | RS256, время жизни 300 с; claims `sub`, `aud=shifts-api`, `preferred_username`. Client scope `organization` клиенту `web` не выдаётся: с ним Keycloak делает вход двухшаговым (логин, затем пароль), а организацию сервис берёт из `employees` по `sub` |
| Refresh | сессия Keycloak, SSO idle 8 ч, max 12 ч |
| Политика пароля | длина ≥ 8, цифра и буква; пароль задаёт администратор при выдаче логина (или система генерирует), показывается один раз, `temporary=false`, без required actions: при входе Keycloak не просит ни смены пароля, ни анкеты (email, имя и фамилия в профиле realm необязательны). Новый пароль — `POST /employees/{id}/login/reset-password` |
| Защита от перебора | brute-force lockout Keycloak: 5 попыток, блокировка 15 мин |
| Роли и области | не хранятся в Keycloak: сервис читает `employees` по `idp_subject` |
| Админ-консоль | только из внутренней сети |
| Тема входа | `shifts` (`deploy/keycloak/themes/shifts/login`): наследует `keycloak.v2`, свои CSS, логотип и русские тексты («Логин», «Войти», одно сообщение «Неверный логин или пароль»); монтируется в `/opt/keycloak/themes`; один язык `ru`, без «запомнить меня» и восстановления пароля (почты у логинов нет) |

Разделение клиентов — принцип наименьших привилегий: `manage-realm` не живёт в процессах, принимающих
трафик. Проверено на Keycloak 26.1: `POST /organizations/{id}/members` с ролями `manage-users`,
`view-users`, `query-users` отвечает `403`, с `manage-realm` — `201`. Поэтому `shifts-api` создаёт
пользователя без членства, а состав организации Keycloak ведёт задание `sync_organization_members`
(`shifts-cron`, каждые 5 минут, клиент `shifts-provisioning`): добавляет всех сотрудников с
`idp_subject`, которых в организации ещё нет. Задания `provision_organization --owner-login` и
`seed_demo` синхронизируют состав сразу. До синхронизации у токена нового пользователя нет claim
`organization`; сервис на него не опирается ([shifts/README.md](../shifts/README.md), «Задания cron»).

Форма входа остаётся в Keycloak намеренно: защита от перебора, будущие 2FA и SSO, пароли не проходят
через `shifts-api`. Собственный экран в SPA потребовал бы password grant, который Keycloak считает
небезопасным и не рекомендует.

Переименование `slug` организации запрещено после создания первого логина: имя пользователя Keycloak его
содержит.
