#!/usr/bin/env bash
set -euo pipefail

APP_NAME="EdgeGateANPR.app"
DEST_APP="/Applications/$APP_NAME"
PLIST_PATH="$HOME/Library/LaunchAgents/com.edgegate.anpr.plist"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Installing EdgeGate ANPR 24x7 macOS Security System ==="
if [ ! -d "$SCRIPT_DIR/$APP_NAME" ]; then
  echo "ERROR: $APP_NAME not found alongside this installer."
  exit 1
fi

pkill -f "EdgeGateANPR" >/dev/null 2>&1 || true
rm -rf "$DEST_APP"
cp -R "$SCRIPT_DIR/$APP_NAME" "$DEST_APP"

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.edgegate.anpr</string>
  <key>ProgramArguments</key>
  <array>
    <string>$DEST_APP/Contents/MacOS/EdgeGateANPR</string>
    <string>--headless-server</string>
    <string>--no-prompt</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" >/dev/null 2>&1 || true
launchctl load -w "$PLIST_PATH"
open "$DEST_APP"
echo "Installed to $DEST_APP and started 24x7 background service."
