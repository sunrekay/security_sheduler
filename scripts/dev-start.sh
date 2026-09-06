#!/usr/bin/env bash
# Запуск стенда одной командой (make dev): .env из шаблона, образы, периферия, миграции, dev-контейнеры,
# демо-организация, если база пустая, и сводка адресов с логинами. Повторный запуск идемпотентен.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
COMPOSE=(docker compose --env-file .env -f docker-compose.yaml)
DEV=("${COMPOSE[@]}" -f docker-compose.dev.yaml)

step() { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }

if [ ! -f .env ]; then
  step ".env не найден — копирую .env.example (dev-значения, для стенда достаточно)"
  cp .env.example .env
fi

step "Образы (кэшируются, повторно — секунды)"
"${COMPOSE[@]}" build shifts-api shifts-worker shifts-cron shifts-migrate

step "Периферия: PostgreSQL, Redis, Keycloak, Mailpit"
"${COMPOSE[@]}" up -d --wait --remove-orphans postgres redis keycloak mailpit

step "Миграции"
"${COMPOSE[@]}" run --rm shifts-migrate
"${COMPOSE[@]}" run --rm -T shifts-cron python -m src.cron.run load_calendar_norms --path deploy/calendar/ru-2026.csv >/dev/null  # нормы часов (ADR 0020)

step "Приложение в dev-режиме (исходники смонтированы, перезапуск при правке)"
"${COMPOSE[@]}" -f docker-compose.tls.yaml stop edge >/dev/null 2>&1 || true
"${DEV[@]}" up -d --remove-orphans shifts-api shifts-worker shifts-cron web  # edge из TLS-оверлея в dev не нужен

step "Ждём API"
for _ in $(seq 1 60); do
  if curl -fsS -m 2 http://localhost:8000/api/v1/ready >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS -m 2 http://localhost:8000/api/v1/ready >/dev/null || { echo "API не поднялся: make dev-logs"; exit 1; }

ORGS="$("${COMPOSE[@]}" exec -T postgres psql -U postgres -d shifts -tAc 'select count(*) from organizations' 2>/dev/null | tr -d '[:space:]' || echo 0)"
if [ "${ORGS:-0}" = "0" ]; then
  step "База пустая — сажаю демо-организацию"
  "${DEV[@]}" run --rm -T shifts-cron python -m src.cron.run seed_demo --slug demo --name Демо --demo-password demo2026 >/dev/null
else
  step "Организации уже есть ($ORGS) — сидирование пропускаю"
fi

step "Ждём web (Vite ставит зависимости при первом запуске)"
for _ in $(seq 1 90); do
  if curl -fsS -m 2 http://localhost:5174/ >/dev/null 2>&1; then break; fi
  sleep 2
done

cat <<SUMMARY

Готово.
  Приложение   http://localhost:5174     (HMR; /api проксируется в shifts-api)
  API          http://localhost:8000/api/v1
  Keycloak     http://localhost:8180/auth     realm shifts
  Mailpit      http://localhost:8025
  Логины       demo.owner, demo.admin, demo.commander, demo.guard1…demo.guard5 — пароль demo2026
  Логи         make dev-logs    Остановить приложение: make dev-down    Прод-вид через edge/HTTPS: make stack-up-tls
SUMMARY
