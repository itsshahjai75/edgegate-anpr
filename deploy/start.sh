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
export ANPR_SUPERVISED=1

if "$BACKEND_DIR/.venv/bin/python" -c "import socket,sys; p=int(sys.argv[1]); s=socket.socket(); busy=(s.connect_ex(('127.0.0.1',p))==0); s.close(); sys.exit(1 if busy else 0)" "$ANPR_PORT"; then
  :
else
  if "$BACKEND_DIR/.venv/bin/python" -c "import sys,urllib.request; p=int(sys.argv[1]); sys.exit(0 if 'Edge ANPR' in urllib.request.urlopen(f'http://127.0.0.1:{p}/health',timeout=1.5).read().decode('utf-8','ignore') else 1)" "$ANPR_PORT" 2>/dev/null; then
    echo "[INFO] EdgeGate ANPR is already running on port $ANPR_PORT."
    exit 0
  fi
  read -r -p "Port $ANPR_PORT is used by another program. Enter a free port for EdgeGate: " ANPR_PORT
  export ANPR_PORT
fi

echo "[3/3] Starting EdgeGate Server on http://0.0.0.0:$ANPR_PORT ..."
cd "$BACKEND_DIR"
while true; do
  set +e
  "$BACKEND_DIR/.venv/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port "$ANPR_PORT"
  RC=$?
  set -e
  if [ "$RC" -eq 42 ]; then
    echo "[MAINTENANCE] Scheduled fresh restart triggered; relaunching..."
    sleep 1
    continue
  fi
  exit "$RC"
done
