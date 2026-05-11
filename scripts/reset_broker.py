"""Wipe broker tables (orders, fills, positions_snapshot, nav_snapshot) so the
next tick starts from a fresh $100k cash account. Leaves `decisions` and
`theses` untouched so the agent's learning history is preserved.

Run: .venv/bin/python -m scripts.reset_broker [--all]
With --all, also wipes decisions and theses."""

import sqlite3
import sys
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "trader.db"


def main():
    if not DB.exists():
        print(f"{DB} does not exist — nothing to reset")
        return
    wipe_all = "--all" in sys.argv
    with sqlite3.connect(DB) as con:
        for t in ("orders", "fills", "positions_snapshot", "nav_snapshot"):
            con.execute(f"DELETE FROM {t}")
        if wipe_all:
            for t in ("decisions", "theses"):
                con.execute(f"DELETE FROM {t}")
    print(f"reset broker tables in {DB}" + (" + decisions/theses" if wipe_all else ""))


if __name__ == "__main__":
    main()
