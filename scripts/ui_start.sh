#!/usr/bin/env bash
# Register Streamlit UI as a launchd service (auto-starts on login,
# auto-restarts on crash). Pairs with scripts/daemon_start.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
PLIST="$(pwd)/deploy/com.you.llminvestor-ui.plist"

if launchctl list | grep -q llminvestor-ui; then
    echo "UI already loaded — use scripts/ui_status.sh or scripts/ui_stop.sh"
    exit 0
fi

launchctl load "$PLIST"
sleep 1
launchctl list | grep llminvestor-ui && echo "started." || echo "load reported no error but service not listed — check data/ui.stderr.log"
