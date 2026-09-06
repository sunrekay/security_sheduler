#!/usr/bin/env bash
# Разовое задание cron на хосте: scripts/dev-cron.sh <job> [args]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/dev-env.sh"
cd "$ROOT/shifts"
exec uv run python -m src.cron.run "$@"
