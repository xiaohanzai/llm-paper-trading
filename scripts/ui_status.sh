#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "--- launchctl ---"
launchctl list | grep llminvestor-ui | awk '{print "  "$0}' || echo "  (not loaded)"
echo "  cols: PID  LAST_EXIT_CODE  LABEL"

echo ""
echo "--- listening on 8501? ---"
lsof -iTCP:8501 -sTCP:LISTEN 2>/dev/null || echo "  (nothing listening on 8501)"

echo ""
echo "--- last 10 lines of data/ui.stdout.log ---"
[ -f data/ui.stdout.log ] && tail -10 data/ui.stdout.log || echo "  (no log yet)"

echo ""
echo "--- last 10 lines of data/ui.stderr.log ---"
[ -f data/ui.stderr.log ] && tail -10 data/ui.stderr.log || echo "  (no stderr log yet)"
