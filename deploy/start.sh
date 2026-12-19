#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
WEB_DIR="$ROOT_DIR/web"

echo "=== EdgeGate ANPR Edge Server Startup ==="

# 1. Build React frontend if dist/ is missing
if [ ! -f "$WEB_DIR/dist/index.html" ] && command -v npm >/dev/null 2>&1; then
  echo "[1/3] Building Web Admin UI..."
  (cd "$WEB_DIR" && npm install && npm run build)
fi

# 2. Ensure Python virtualenv
if [ ! -x "$BACKEND_DIR/.venv/bin/python" ]; then
  echo "[2/3] Creating Python virtual environment..."
  python3 -m venv "$BACKEND_DIR/.venv"
  "$BACKEND_DIR/.venv/bin/pip" install --upgrade pip
  "$BACKEND_DIR/.venv/bin/pip" install -r "$BACKEND_DIR/requirements.txt"
fi

# 3. Start single-port Edge Server (Backend + AI + Proxy + Web UI)
export ANPR_PORT="${ANPR_PORT:-18472}"
export PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
export PADDLE_PDX_CACHE_HOME="$BACKEND_DIR/models/.paddlex"
export FLAGS_use_mkldnn=0

ASSIGNED_PORT="$("$BACKEND_DIR/.venv/bin/python" -c "import socket,sys; p=int(sys.argv[1]); s=socket.socket(); print(p if s.connect_ex(('127.0.0.1',p))!=0 else p+1)" "$ANPR_PORT")"
if [ "$ASSIGNED_PORT" != "$ANPR_PORT" ]; then
  echo "[WARN] Port $ANPR_PORT is in use; reassigning EdgeGate to port $ASSIGNED_PORT"
  export ANPR_PORT="$ASSIGNED_PORT"
fi

echo "[3/3] Starting EdgeGate Server on http://0.0.0.0:$ANPR_PORT ..."
cd "$BACKEND_DIR"
exec "$BACKEND_DIR/.venv/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port "$ANPR_PORT"
