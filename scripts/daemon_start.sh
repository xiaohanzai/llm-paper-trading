#!/usr/bin/env bash
# Register and start the daemon as a launchd service.
# After this runs, the daemon survives terminal-close and reboot, and
# launchd auto-restarts it if it crashes.
set -euo pipefail
cd "$(dirname "$0")/.."
PLIST="$(pwd)/deploy/com.you.llminvestor.plist"

if launchctl list | grep -q llminvestor; then
    echo "daemon already loaded — use scripts/daemon_status.sh or scripts/daemon_stop.sh"
    exit 0
fi

launchctl load "$PLIST"
sleep 1
launchctl list | grep llminvestor && echo "started." || echo "load reported no error but service not listed — check data/daemon.stderr.log"
