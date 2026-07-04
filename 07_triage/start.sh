#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT=8607
PY="$(command -v python3.14 || command -v python3)"
[ -d "$APP_DIR/.venv" ] || "$PY" -m venv "$APP_DIR/.venv"
source "$APP_DIR/.venv/bin/activate"
MARK="$APP_DIR/.venv/.deps.ok"
if [ ! -f "$MARK" ] || [ "$APP_DIR/requirements.txt" -nt "$MARK" ]; then
  pip install --quiet --upgrade pip
  pip install --quiet -r "$APP_DIR/requirements.txt"
  touch "$MARK"
fi
if lsof -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "already running: http://127.0.0.1:$PORT"
  [ -z "${NT_NO_OPEN:-}" ] && open "http://127.0.0.1:$PORT"
  exit 0
fi
if [ -z "${NT_NO_OPEN:-}" ]; then ( sleep 1.2; open "http://127.0.0.1:$PORT" ) & fi
cd "$APP_DIR"
exec "$APP_DIR/.venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port "$PORT"
