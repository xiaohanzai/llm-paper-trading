#!/usr/bin/env bash
# Unregister both experiment services (daily tick + monthly compare). Stops
# future scheduled runs. Does NOT touch accounts/logs (accumulated NAV history
# is safe).
set -euo pipefail
cd "$(dirname "$0")/.."

PLISTS=(
    "deploy/com.you.experiment-agents.plist"
    "deploy/com.you.experiment-compare.plist"
)

for p in "${PLISTS[@]}"; do
    label="$(basename "$p" .plist)"
    if launchctl list | grep -q "$label"; then
        launchctl unload "$(pwd)/$p" && echo "$label 已卸载"
    else
        echo "$label 未加载,跳过"
    fi
done
echo "已停止——重新调度跑 scripts/experiment_start.sh。"
