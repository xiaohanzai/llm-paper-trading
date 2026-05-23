#!/usr/bin/env bash
# Unregister the daily experiment tick. Stops future scheduled runs. Does NOT
# touch accounts/logs (your accumulated NAV history is safe).
set -euo pipefail
cd "$(dirname "$0")/.."
PLIST="$(pwd)/deploy/com.you.experiment-agents.plist"

if ! launchctl list | grep -q "experiment-agents"; then
    echo "experiment not loaded — nothing to stop."
    exit 0
fi

launchctl unload "$PLIST"
echo "experiment unloaded — no more scheduled ticks until you run experiment_start.sh again."
