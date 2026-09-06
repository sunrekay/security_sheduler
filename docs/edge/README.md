# edge-nginx — контракт конфигурации

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — администратор установки и дежурный. Единственная точка входа снаружи: маршруты, лимиты,
заголовки, TLS. Границы: базовые обязательные настройки nginx (resolver, WS, буферизация) — стандарт
prod-scope-python (perimeter); Keycloak публикуется отдельным TLS-ingress.

## Маршруты

| Путь | Upstream | Особенности |
|---|---|---|
| `/api/` | `shifts-api`, mTLS | `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Request-Id` |
| `/webhooks/telegram`, `/webhooks/max`, `/webhooks/voice/` | `shifts-api`, mTLS | лимит 20 запросов/с с адреса, burst 40; для телефонии — список адресов провайдера, если он не подписывает тело |
| `/health` | `shifts-api` (`/api/v1/health`) | без лимита, для балансировщика |
| `/api/v1/metrics`, `/api/v1/ready` | — | не публикуются наружу, `444`; Prometheus ходит к сервисам напрямую внутри сети |
| `/` | статика `web` (собранный dist) | SPA fallback на `index.html`, `Cache-Control` по хэшу файла |

## Правила

- Браузер и провайдеры ходят только сюда, один origin; прямые порты сервисов снаружи закрыты.
- Edge → `shifts-api`: клиентская пара edge (`proxy_ssl_certificate`), верификация upstream по CA;
  сервис в режиме `SCHED_TLS_REQUIRE_CLIENT_CERT=true`.
- `client_max_body_size 1m`: API принимает JSON, вебхуки провайдеров укладываются в это с запасом.
- `server_tokens off`; gzip для JSON и статики; `resolver 127.0.0.11 valid=10s` и upstream через
  переменные — пересозданный контейнер не теряет трафик.
- Прод: две реплики edge за keepalived; статика — собранный dist, не проксирование vite.

## Локально

TLS выключен (`SCHED_TLS_ENABLED=false`), edge поднимается TLS-оверлеем `docker-compose-local.tls.yaml`
с dev-PKI из `scripts/` (`make rag-up-tls`): снаружи открыт только `https://localhost` (edge) и Keycloak
`http://localhost:8180`; порты `web` и `shifts-api` в оверлее закрыты. Сертификат dev-CA браузеру не известен —
предупреждение о самоподписанном сертификате в dev ожидаемо. Без оверлея браузер ходит на `web` и `shifts-api` напрямую.
