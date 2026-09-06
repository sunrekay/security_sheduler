#!/usr/bin/env bash
# Окружение для процессов shifts на хосте против периферии из compose (localhost вместо имён сервисов).
# Использование: source scripts/dev-env.sh
set -a
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/.env"
POSTGRES_DSN="postgresql+asyncpg://shifts_app:${POSTGRES_APP_PASSWORD}@localhost:5432/shifts"
REDIS_URL="redis://:${REDIS_PASSWORD}@localhost:6379/0"
KEYCLOAK_BASE_URL="${KEYCLOAK_PUBLIC_URL:-http://localhost:8180/auth}"
SMTP_HOST=localhost
SMTP_PORT=1025
PUBLIC_BASE_URL="http://localhost:5174"
LOG_FORMAT=text
PYTHONPATH="$ROOT/sched_services"
set +a
