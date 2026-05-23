#!/usr/bin/env bash
# "Is the daily experiment scheduled, and what did it do last?"
set -u
cd "$(dirname "$0")/.."

echo "--- launchctl ---"
ENTRY=$(launchctl list | grep "experiment-agents" || true)
if [ -z "$ENTRY" ]; then
    echo "  (not loaded — run scripts/experiment_start.sh to schedule it)"
else
    echo "  $ENTRY"
    echo "  cols: PID  LAST_EXIT_CODE  LABEL   (PID '-' = not running now, normal between daily ticks)"
fi

echo
echo "--- last 15 lines of data/experiment.stdout.log ---"
tail -15 data/experiment.stdout.log 2>/dev/null || echo "  (no log yet — hasn't run)"

echo
echo "--- last 10 lines of data/experiment.stderr.log ---"
tail -10 data/experiment.stderr.log 2>/dev/null || echo "  (no stderr log yet)"
