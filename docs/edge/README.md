# edge-nginx — контракт конфигурации

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — администратор установки и дежурный. Единственная точка входа снаружи: маршруты, лимиты,
заголовки, TLS. Границы: базовые обязательные настройки nginx (resolver, WS, буферизация) — стандарт
prod-scope-python (perimeter). Keycloak публикуется через тот же edge по пути `/auth` — один origin
для браузера, cookie и CORS без исключений.

## Маршруты

| Путь | Upstream | Особенности |
|---|---|---|
| `/api/` | `shifts-api`, mTLS | `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Request-Id` |
| `/webhooks/telegram`, `/webhooks/max`, `/webhooks/voice/` | `shifts-api`, mTLS | лимит 20 запросов/с с адреса, burst 40; для телефонии — список адресов провайдера, если он не подписывает тело |
| `/auth/` | `keycloak` (`KC_HTTP_RELATIVE_PATH=/auth`) | лимит 10 запросов/с с адреса, burst 30; заголовки `X-Forwarded-*`; `/auth/metrics`, `/auth/health` — `444` |
| `/health` | `shifts-api` (`/api/v1/health`) | без лимита, для балансировщика |
| `:80` | — | `/.well-known/acme-challenge/` из webroot certbot, остальное — `301` на https |
| `/api/v1/metrics`, `/api/v1/ready` | — | не публикуются наружу, `444`; Prometheus ходит к сервисам напрямую внутри сети |
| `/` | статика `web` (собранный dist) | SPA fallback на `index.html`, `Cache-Control` по хэшу файла |

## Сертификаты

- Публичная пара `deploy/tls/public.crt`, `public.key`: на сервере — Let's Encrypt (`make cert` для выпуска,
  `make cert-renew` в cron сервера раз в сутки, продление через webroot без остановки edge); локально —
  копия dev-сертификата edge из `scripts/gen-dev-pki.sh`.
- Внутренняя пара `edge.crt`, `edge.key` и `ca.crt` из dev-PKI — только для mTLS edge → `shifts-api`; публичный
  сертификат в этой цепочке не участвует.
- Домен задаётся одной переменной `PUBLIC_ORIGIN=https://<домен>`: из неё берутся `KC_HOSTNAME`, issuer токенов
  (`KEYCLOAK_PUBLIC_URL`), адрес Keycloak в сборке `web` и redirect URI клиента `web` в realm.

## Правила

- Браузер и провайдеры ходят только сюда, один origin; прямые порты сервисов снаружи закрыты.
- Edge → `shifts-api`: клиентская пара edge (`proxy_ssl_certificate`), верификация upstream по CA;
  сервис в режиме `SCHED_TLS_REQUIRE_CLIENT_CERT=true`.
- `client_max_body_size 1m`: API принимает JSON, вебхуки провайдеров укладываются в это с запасом.
- `server_tokens off`; gzip для JSON и статики; `resolver 127.0.0.11 valid=10s` и upstream через
  переменные — пересозданный контейнер не теряет трафик.
- Прод: две реплики edge за keepalived; статика — собранный dist, не проксирование vite.

## Локально

TLS выключен (`SCHED_TLS_ENABLED=false`), edge поднимается TLS-оверлеем `docker-compose.tls.yaml`
с dev-PKI из `scripts/` (`make stack-up-tls`): снаружи открыт только `https://localhost` (edge), Keycloak —
через него по `https://localhost/auth`; порты `web`, `shifts-api` и `keycloak` в оверлее закрыты. Сертификат dev-CA браузеру не известен —
предупреждение о самоподписанном сертификате в dev ожидаемо. Без оверлея браузер ходит на `web` и `shifts-api` напрямую.
