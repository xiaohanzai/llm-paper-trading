#!/usr/bin/env bash
# "Are the experiment jobs scheduled, and what did they do last?"
set -u
cd "$(dirname "$0")/.."

echo "--- launchctl (PID '-' = 不在跑,日/月任务之间正常如此) ---"
ENTRY=$(launchctl list | grep "com.you.experiment" || true)
if [ -z "$ENTRY" ]; then
    echo "  (都没加载 — 跑 scripts/experiment_start.sh 调度)"
else
    echo "$ENTRY"
    echo "  cols: PID  LAST_EXIT_CODE  LABEL"
fi

echo
echo "--- 日 tick 最近 12 行 (data/experiment.stdout.log) ---"
tail -12 data/experiment.stdout.log 2>/dev/null || echo "  (还没跑过)"

echo
echo "--- 月 compare 最近 8 行 (data/experiment-compare.stdout.log) ---"
tail -8 data/experiment-compare.stdout.log 2>/dev/null || echo "  (还没跑过)"

echo
echo "--- stderr 速查 ---"
for f in data/experiment.stderr.log data/experiment-compare.stderr.log; do
    [ -s "$f" ] && { echo "  $f:"; tail -4 "$f"; } || echo "  $f: (空)"
done
