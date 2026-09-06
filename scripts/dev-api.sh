#!/usr/bin/env bash
# shifts-api на хосте: uvicorn с автоперезагрузкой, порт 8000.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/scripts/dev-env.sh"
cd "$ROOT/shifts"
exec uv run uvicorn main:app --host 127.0.0.1 --port 8000 --reload --reload-dir src
