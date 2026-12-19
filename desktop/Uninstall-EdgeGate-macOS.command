#!/usr/bin/env bash
set -euo pipefail

PLIST_PATH="$HOME/Library/LaunchAgents/com.edgegate.anpr.plist"

echo "=== Uninstalling EdgeGate ANPR (Complete Permanent Wipe) ==="
launchctl unload "$PLIST_PATH" >/dev/null 2>&1 || true
rm -f "$PLIST_PATH"
pkill -f "EdgeGateANPR" >/dev/null 2>&1 || true
pkill -f "cloudflared" >/dev/null 2>&1 || true

rm -rf "/Applications/EdgeGateANPR.app"
rm -rf "$HOME/Applications/EdgeGateANPR.app"
rm -rf "$HOME/Library/Application Support/EdgeGateANPR"
rm -rf "$HOME/Library/Caches/com.edgegate.anpr"
rm -f "$HOME/Library/Preferences/com.edgegate.anpr.plist"
rm -rf "$HOME/Library/Saved Application State/com.edgegate.anpr.savedState"

echo "EdgeGate ANPR and all local databases, snapshots, caches, and logs have been permanently deleted."
