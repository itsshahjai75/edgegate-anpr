#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
WEB_DIR="$ROOT_DIR/web"
DESKTOP_DIR="$ROOT_DIR/desktop"

echo "=== Building EdgeGate ANPR macOS .app / .dmg Bundle ==="

echo "[1/3] Building React Web UI..."
(cd "$WEB_DIR" && npm install && npm run build)

echo "[2/4] Compiling core IP modules (Cython native binary if compiler present)..."
"$BACKEND_DIR/.venv/bin/python" "$DESKTOP_DIR/compile_ip.py" || true

echo "[3/4] Creating EdgeGateANPR.app..."
cd "$DESKTOP_DIR"
"$BACKEND_DIR/.venv/bin/pyinstaller" --noconfirm --clean --windowed edgegate.spec
cp -f "$DESKTOP_DIR/Install-EdgeGate-macOS.command" dist/
cp -f "$DESKTOP_DIR/Uninstall-EdgeGate-macOS.command" dist/
chmod +x dist/Install-EdgeGate-macOS.command dist/Uninstall-EdgeGate-macOS.command

echo "[4/4] Packaging macOS DMG..."
if command -v hdiutil >/dev/null 2>&1; then
  mkdir -p dist_installer
  mkdir -p dist/dmg_stage
  cp -R dist/EdgeGateANPR.app dist/dmg_stage/
  cp -f dist/Install-EdgeGate-macOS.command dist/dmg_stage/
  cp -f dist/Uninstall-EdgeGate-macOS.command dist/dmg_stage/
  hdiutil create -volname "EdgeGate ANPR" -srcfolder dist/dmg_stage -ov -format UDZO dist_installer/EdgeGate-ANPR-macOS.dmg
  rm -rf dist/dmg_stage
  echo "macOS DMG created at desktop/dist_installer/EdgeGate-ANPR-macOS.dmg"
fi
