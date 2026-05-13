"""Read-only smoke test: connect to IB Gateway/TWS, print account summary
and positions. Does NOT place any orders. Safe to run any time.

Run: .venv/bin/python -m scripts.ib_smoke
"""

from __future__ import annotations

import json
import os

from tools.ibkr import get_account_summary, get_positions
from agent.reconcile import reconcile_at_boot


def main():
    host = os.environ.get("IBKR_HOST", "127.0.0.1")
    port = os.environ.get("IBKR_PORT", "7497")
    cid = os.environ.get("IBKR_CLIENT_ID", "13")
    ro = os.environ.get("IBKR_READONLY", "1")
    print(f"connecting to {host}:{port} clientId={cid} readonly={ro}")

    summary = get_account_summary.invoke({})
    print("\n=== account summary ===")
    print(json.dumps(summary, indent=2, default=str))

    positions = get_positions.invoke({})
    print(f"\n=== positions ({len(positions)}) ===")
    print(json.dumps(positions, indent=2, default=str))

    print("\n=== reconcile ===")
    print(json.dumps(reconcile_at_boot(), indent=2, default=str))


if __name__ == "__main__":
    main()
