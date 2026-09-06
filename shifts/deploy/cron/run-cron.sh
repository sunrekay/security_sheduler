#!/bin/sh
# Разовый запуск задания из crontab с окружением контейнера; venv образа — /opt/venv (deploy/Dockerfile).
set -eu
. /app/cron.env
cd /app
exec /opt/venv/bin/python -m src.cron.run "$@"
