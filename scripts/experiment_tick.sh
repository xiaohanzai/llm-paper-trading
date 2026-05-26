#!/usr/bin/env bash
# Daily multi-agent experiment tick. Invoked by launchd
# (deploy/com.you.experiment-agents.plist) ~16:45 ET on trading days.
#
# - Computes the ET trading date so --date is correct regardless of the Mac's
#   timezone.
# - Skips weekends AND US market holidays (NYSE calendar). On a non-trading
#   day it exits 0 without running, so launchd doesn't treat it as a failure.
set -euo pipefail

# Self-locating: use whichever repo copy this script lives in. launchd points
# at the non-CloudStorage copy (~/Documents) because it can't exec/getcwd files
# under ~/Library/CloudStorage/Dropbox (File Provider denies background procs).
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$REPO/.venv/bin/python"
cd "$REPO/experiment"

DATE="$(TZ=America/New_York date +%F)"

# Trading-day gate: NYSE valid_days is empty on weekends/holidays.
if ! "$PY" - "$DATE" <<'PYEOF'
import sys
import pandas_market_calendars as mcal
d = sys.argv[1]
days = mcal.get_calendar("NYSE").valid_days(start_date=d, end_date=d)
sys.exit(0 if len(days) else 1)
PYEOF
then
    echo "$(date '+%F %T')  $DATE 不是交易日(周末/节假日),跳过"
    exit 0
fi

echo "$(date '+%F %T')  开始 experiment tick @ $DATE"
exec "$PY" -u -m shared.tick_runner --date "$DATE"
