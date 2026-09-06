#!/usr/bin/env bash
# Прод-режим на сервере одной командой (make prod): проверка .env, внутренний PKI для mTLS, публичный сертификат
# Let's Encrypt (если его ещё нет), образы, периферия, миграции, стек за edge-nginx, демо-данные по желанию.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
COMPOSE=(docker compose --env-file .env -f docker-compose.yaml)
TLS=("${COMPOSE[@]}" -f docker-compose.tls.yaml)
step() { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

[ -f .env ] || fail ".env не найден: cp .env.example .env и заполните секреты и PUBLIC_ORIGIN"
set -a; . ./.env; set +a
ORIGIN="${PUBLIC_ORIGIN:-}"
[[ "$ORIGIN" =~ ^https://[a-zA-Z0-9.-]+$ ]] || fail "PUBLIC_ORIGIN должен быть вида https://домен (сейчас: '${ORIGIN}')"
DOMAIN="${ORIGIN#https://}"
[ "$DOMAIN" != "localhost" ] || fail "PUBLIC_ORIGIN=https://localhost — это локальный режим; на сервере укажите домен"
if grep -qE "change-me" .env; then fail "в .env остались значения change-me — задайте настоящие пароли и секреты"; fi
[[ "${LETSENCRYPT_EMAIL:-}" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] \
  || fail "LETSENCRYPT_EMAIL должен быть настоящим адресом латиницей (сейчас: '${LETSENCRYPT_EMAIL:-}'): make env-init DOMAIN=... EMAIL=..."

step "Внутренний PKI для mTLS edge → shifts-api"
./scripts/gen-dev-pki.sh >/dev/null

if [ ! -f deploy/tls/public.crt ] || cmp -s deploy/tls/public.crt deploy/tls/edge.crt; then
  step "Публичный сертификат Let's Encrypt для $DOMAIN (порт 80 должен быть свободен и смотреть на этот сервер)"
  "${TLS[@]}" stop edge >/dev/null 2>&1 || true
  ./scripts/cert.sh issue "$DOMAIN" "$LETSENCRYPT_EMAIL"
else
  step "Публичный сертификат уже есть: deploy/tls/public.crt"
fi

step "Образы (web собирается с адресом $ORIGIN/auth)"
"${TLS[@]}" build shifts-api shifts-worker shifts-cron shifts-migrate web

step "Периферия и миграции"
"${COMPOSE[@]}" up -d --wait postgres redis keycloak mailpit
"${COMPOSE[@]}" run --rm shifts-migrate
step "Производственный календарь РФ: нормы часов"  # ADR 0020: без норм сводка часов показывает «норма не загружена»
"${COMPOSE[@]}" run --rm -T shifts-cron python -m src.cron.run load_calendar_norms --path deploy/calendar/ru-2026.csv >/dev/null

step "Стек за edge-nginx"
"${TLS[@]}" up -d --wait --remove-orphans  # TLS-оверлей меняет env Keycloak — он пересоздаётся, ждём здоровья всего стека

step "Ждём edge и Keycloak за ним"
for _ in $(seq 1 60); do
  if curl -fsS -m 3 -o /dev/null "https://$DOMAIN/health" 2>/dev/null && curl -fsS -m 3 -o /dev/null "https://$DOMAIN/auth/realms/shifts" 2>/dev/null; then break; fi
  sleep 2
done
curl -fsS -m 3 -o /dev/null "https://$DOMAIN/health" || { echo "edge не отвечает по https://$DOMAIN/health: make logs"; exit 1; }
curl -fsS -m 3 -o /dev/null "https://$DOMAIN/auth/realms/shifts" || { echo "Keycloak за edge не отвечает: make logs"; exit 1; }

ORGS="$("${COMPOSE[@]}" exec -T postgres psql -U postgres -d shifts -tAc 'select count(*) from organizations' 2>/dev/null | tr -d '[:space:]' || echo 0)"
if [ "${ORGS:-0}" = "0" ]; then
  if [ "${SEED_DEMO:-no}" = "yes" ]; then
    step "База пустая, SEED_DEMO=yes — сажаю демо-организацию"
    "${COMPOSE[@]}" run --rm -T shifts-cron python -m src.cron.run seed_demo --slug demo --name Демо --demo-password "${DEMO_PASSWORD:-demo2026}" >/dev/null
  else
    step "База пустая. Создайте организацию и владельца:"
    echo "  docker compose --env-file .env -f docker-compose.yaml run --rm shifts-cron python -m src.cron.run provision_organization --slug <slug> --name '<Название>' --owner-login owner --owner-password '<пароль>'"
  fi
fi

cat <<SUMMARY

Готово.
  Приложение   $ORIGIN
  Keycloak     $ORIGIN/auth   realm shifts
  Логи         make logs      Продление сертификата: make cert-renew (cron раз в сутки)
SUMMARY
