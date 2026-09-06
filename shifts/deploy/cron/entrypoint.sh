#!/bin/sh
# cron не наследует env контейнера: сохраняем его в файл, который читает run-cron.sh.
# С аргументами (docker compose run shifts-cron python -m src.cron.run <job>) выполняем команду вместо демона.
set -eu
if [ "$#" -gt 0 ]; then
  exec "$@"
fi
printenv | grep -v -E '^(PWD|SHLVL|_|HOME)=' | sed 's/^\(.*\)$/export \1/' > /app/cron.env
cp /app/deploy/cron/crontab /etc/cron.d/shifts
chmod 0644 /etc/cron.d/shifts
crontab /etc/cron.d/shifts
exec cron -f
