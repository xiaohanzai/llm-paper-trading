#!/usr/bin/env bash
# Show whether the launchd-managed daemon is running, plus the last few
# log lines. Use this when you want a quick "is it alive?" check.
set -u
cd "$(dirname "$0")/.."

echo "--- launchctl ---"
ENTRY=$(launchctl list | grep llminvestor || true)
if [ -z "$ENTRY" ]; then
    echo "  (not loaded — run scripts/daemon_start.sh to start it)"
else
    echo "  $ENTRY"
    echo "  cols: PID  LAST_EXIT_CODE  LABEL"
fi

echo
echo "--- last 20 lines of data/daemon.log ---"
tail -20 data/daemon.log 2>/dev/null || echo "  (no log yet)"

echo
echo "--- last 10 lines of data/daemon.stderr.log ---"
tail -10 data/daemon.stderr.log 2>/dev/null || echo "  (no stderr log yet)"
