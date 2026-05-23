#!/usr/bin/env bash
# Register the experiment's launchd services:
#   - com.you.experiment-agents   daily tick (16:45 ET, trading days) → digest
#   - com.you.experiment-compare  monthly compare (1st, 17:00) → ranking
# Both run locally (where the accounts data lives) and push to Telegram.
# Survive reboot.
set -euo pipefail
cd "$(dirname "$0")/.."

PLISTS=(
    "deploy/com.you.experiment-agents.plist"
    "deploy/com.you.experiment-compare.plist"
)

for p in "${PLISTS[@]}"; do
    label="$(basename "$p" .plist)"
    if launchctl list | grep -q "$label"; then
        echo "$label 已加载,跳过"
    else
        launchctl load "$(pwd)/$p" && echo "$label 已加载"
    fi
done

echo
echo "日 tick:16:45 ET 交易日 → Telegram 日报"
echo "月 compare:每月 1 号 17:00 → Telegram 对比"
echo "手动验证:scripts/experiment_tick.sh / scripts/experiment_compare.sh"
