#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PLIST="$(pwd)/deploy/com.you.llminvestor-ui.plist"

if ! launchctl list | grep -q llminvestor-ui; then
    echo "UI not loaded — nothing to stop"
    exit 0
fi

launchctl unload "$PLIST"
sleep 1
if launchctl list | grep -q llminvestor-ui; then
    echo "still listed — something is wrong"
    exit 1
fi
echo "stopped."
