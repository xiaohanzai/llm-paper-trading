#!/usr/bin/env bash
# Register the daily experiment tick as a launchd service. After this, the
# 5-agent experiment runs itself at 16:45 ET on every trading day and pushes
# a combined Telegram digest. Survives reboot.
set -euo pipefail
cd "$(dirname "$0")/.."
PLIST="$(pwd)/deploy/com.you.experiment-agents.plist"

if launchctl list | grep -q "experiment-agents"; then
    echo "experiment already loaded — use scripts/experiment_status.sh or scripts/experiment_stop.sh"
    exit 0
fi

launchctl load "$PLIST"
sleep 1
if launchctl list | grep -q "experiment-agents"; then
    echo "experiment loaded. Next run: 16:45 ET on the next trading day."
    echo "Run one now by hand to verify: scripts/experiment_tick.sh"
else
    echo "load reported no error but service not listed — check data/experiment.stderr.log"
fi
