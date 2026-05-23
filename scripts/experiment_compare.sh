#!/usr/bin/env bash
# Monthly experiment comparison. Invoked by launchd
# (deploy/com.you.experiment-compare.plist) on the 1st of each month. Runs
# analysis.compare since the experiment's inception and pushes the ranking
# table to Telegram. Reads the locally-accumulated experiment/accounts/ data.
set -euo pipefail

REPO="/Users/xiaohan/Library/CloudStorage/Dropbox/Mac/Documents/fun_projects/paper_trading"
PY="$REPO/.venv/bin/python"
cd "$REPO/experiment"

SINCE="2026-05-22"   # 实验起始日(第一天 tick 的日期)

echo "$(date '+%F %T')  跑月度 compare(自 $SINCE),推 Telegram"
exec "$PY" -u -m analysis.compare --since "$SINCE" --telegram
