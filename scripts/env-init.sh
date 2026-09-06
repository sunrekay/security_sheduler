#!/usr/bin/env bash
# Подготовка .env для сервера одной командой (make env-init DOMAIN=... EMAIL=...):
# домен и почта Let's Encrypt, случайные секреты вместо change-me. Настоящие значения не трогает.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
DOMAIN="${1:?домен, например scheduler.example.ru}"
EMAIL="${2:?почта для сертификата Let’s Encrypt}"
DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN%%/*}"
[[ "$EMAIL" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] \
  || { echo "EMAIL должен быть настоящим адресом латиницей, например admin@surendoy.ru (сейчас: '$EMAIL')" >&2; exit 1; }
[ -f .env ] || cp .env.example .env

set_var() {  # set_var KEY VALUE — заменить строку KEY=... или добавить в конец; в значениях нет '|' и '&'
  local key="$1" value="$2"
  if grep -qE "^${key}=" .env; then
    sed -i.bak "s|^${key}=.*|${key}=${value}|" .env && rm -f .env.bak
  else
    printf '%s=%s\n' "$key" "$value" >> .env
  fi
}

set_var PUBLIC_ORIGIN "https://$DOMAIN"
set_var PUBLIC_BASE_URL "https://$DOMAIN"
set_var KEYCLOAK_PUBLIC_URL "https://$DOMAIN/auth"
set_var LETSENCRYPT_EMAIL "$EMAIL"
set_var SCHED_ENV "prod"

rotated=0  # случайные секреты вместо заглушек; DSN и URL с паролями пересобираем из итоговых значений
for key in POSTGRES_SUPERUSER_PASSWORD POSTGRES_APP_PASSWORD REDIS_PASSWORD KEYCLOAK_ADMIN_PASSWORD KEYCLOAK_ADMIN_CLIENT_SECRET KEYCLOAK_PROVISIONING_CLIENT_SECRET; do
  if grep -qE "^${key}=(change-me.*)?$" .env; then
    set_var "$key" "$(openssl rand -hex 24)"
    rotated=$((rotated + 1))
  fi
done
set -a; . ./.env; set +a
set_var POSTGRES_DSN "postgresql+asyncpg://shifts_app:${POSTGRES_APP_PASSWORD}@postgres:5432/shifts"
set_var REDIS_URL "redis://:${REDIS_PASSWORD}@redis:6379/0"
chmod 600 .env
echo ".env готов: PUBLIC_ORIGIN=https://$DOMAIN, LETSENCRYPT_EMAIL=$EMAIL, новых секретов: $rotated"
if [ "$rotated" -gt 0 ]; then
  echo "Секреты изменились: если периферия уже создавалась со старыми (make dev), выполните make clean перед make prod."
fi
