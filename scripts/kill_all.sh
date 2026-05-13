#!/usr/bin/env bash
# Nuke everything this repo started: daemons, oneshot, UI, stale IB sockets.
# Safe to run repeatedly. Does NOT touch IB Gateway itself.
set -u

echo "--- killing python processes ---"
pkill -9 -f "agent\.daemon"        && echo "  agent.daemon"        || echo "  (no agent.daemon)"
pkill -9 -f "scripts\.agent_oneshot" && echo "  agent_oneshot"    || echo "  (no agent_oneshot)"
pkill -9 -f "streamlit run ui/streamlit_app.py" && echo "  streamlit ui" || echo "  (no streamlit)"

echo "--- waiting 2s for sockets to release ---"
sleep 2

echo "--- remaining client connections to IB Gateway :7497 ---"
ESTAB=$(lsof -nP -i :7497 2>/dev/null | grep ESTABLISHED | grep -v "JavaAppli")
if [ -z "$ESTAB" ]; then
    echo "  (none — clean)"
else
    echo "$ESTAB"
    echo
    echo "  ^^ if a python row is above, kill its PID manually:  kill -9 <pid>"
fi

echo "--- removing stale manual tick flag ---"
rm -f data/manual_tick.flag && echo "  flag cleared" || echo "  (no flag)"

echo "done."
