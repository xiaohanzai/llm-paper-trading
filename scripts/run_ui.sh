#!/usr/bin/env bash
# Launch the Streamlit UI with clientId=12 so it doesn't collide with the
# daemon (11) or the REPL/oneshot (13).
set -euo pipefail
cd "$(dirname "$0")/.."
export IBKR_CLIENT_ID=12
exec .venv/bin/streamlit run ui/streamlit_app.py "$@"
