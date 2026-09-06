#!/usr/bin/env bash
# shifts-worker на хосте: обработчик outbox.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/dev-env.sh"
cd "$ROOT/shifts"
exec uv run python -m src.worker.main
