# web — клиент shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 90 дней

Читатель — разработчик клиента. Узнает, как запустить клиент локально против стека из корня
репозитория и как собрать образ. Экраны, роли и поведение описаны в
[docs/web/README.md](../docs/web/README.md); контракт API — в [docs/shifts/api.md](../docs/shifts/api.md).

## Локальный запуск

```bash
npm ci
cp .env.example .env          # VITE_KEYCLOAK_URL, VITE_KEYCLOAK_REALM, VITE_KEYCLOAK_CLIENT_ID, VITE_API_TARGET
npm run dev                   # http://localhost:5174, /api проксируется на VITE_API_TARGET (по умолчанию :8000)
npm run build                 # tsc + vite build в dist/
```

Вход — Keycloak (PKCE, клиент `web`), токен живёт в `sessionStorage` и подставляется в `Authorization`
каждого запроса к `/api/v1`; `401` от API ведёт на повторный вход.

## Образ

`Dockerfile` — двухэтапная сборка: `node:22-alpine` собирает `dist/`, `nginx:1.27-alpine` отдаёт SPA и
проксирует `/api/` на `shifts-api:8000` ([deploy/nginx.conf](deploy/nginx.conf)). Переменные `VITE_*`
вшиваются на этапе сборки — передаются как `build.args` в compose.

## Тесты

`e2e/` — pytest-playwright против живого стека (`make e2e` из корня): ничего не мокается, проверяется
поведение и структура, не тексты данных. Переменные: `E2E_BASE_URL` (по умолчанию `http://localhost:5174`),
`E2E_USERNAME`, `E2E_PASSWORD` — логин, выданный администратором.
