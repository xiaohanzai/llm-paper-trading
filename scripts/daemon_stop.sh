#!/usr/bin/env bash
# Stop and deregister the daemon. Survives a reboot only if you later
# run scripts/daemon_start.sh again.
set -euo pipefail
cd "$(dirname "$0")/.."
PLIST="$(pwd)/deploy/com.you.llminvestor.plist"

if ! launchctl list | grep -q llminvestor; then
    echo "daemon not loaded — nothing to stop"
    exit 0
fi

launchctl unload "$PLIST"
sleep 1
if launchctl list | grep -q llminvestor; then
    echo "still listed — something is wrong"
    exit 1
fi
echo "stopped."
