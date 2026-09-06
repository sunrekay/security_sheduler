#!/bin/sh
# cron не наследует env контейнера: сохраняем его в файл вне /app (исходники монтируются в dev-режиме),
# который читает run-cron.sh. С аргументами (docker compose run shifts-cron python -m src.cron.run <job>)
# выполняем команду вместо демона.
set -eu
if [ "$#" -gt 0 ]; then
  exec "$@"
fi
CRON_ENV=/run/shifts/cron.env
mkdir -p "$(dirname "$CRON_ENV")"
printenv | grep -v -E '^(PWD|SHLVL|_|HOME)=' | sed 's/^\(.*\)$/export \1/' > "$CRON_ENV"
chmod 600 "$CRON_ENV"
cp /app/deploy/cron/crontab /etc/cron.d/shifts
chmod 0644 /etc/cron.d/shifts
crontab /etc/cron.d/shifts
exec cron -f
