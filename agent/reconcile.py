"""Boot-time reconciliation between IBKR truth and our SQLite journal.

Per supplement §3: if IB shows positions our DB doesn't (or vice versa),
trust IB, rewrite the DB snapshot, and record a RECONCILE decision so the
journal stays honest about why state changed without an agent tick.

Also backfills any fills IB knows about that we don't (e.g. orders that
filled while the daemon was off, or manual interventions in TWS).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
from pathlib import Path

from tools.ibkr import (
    _account_values_async,
    _conn,
    _ensure_connected_async,
    _ib,
    _ib_positions_async,
    _run_on_ib,
    _snapshot_to_db,
)

log = logging.getLogger(__name__)


def _now() -> str:
    return dt.datetime.utcnow().isoformat() + "Z"


def _db_latest_positions(con: sqlite3.Connection) -> dict[str, int]:
    rows = con.execute(
        """
        SELECT p.symbol, p.qty
        FROM positions_snapshot p
        JOIN (SELECT symbol, MAX(ts) AS mx FROM positions_snapshot GROUP BY symbol) m
          ON p.symbol = m.symbol AND p.ts = m.mx
        WHERE p.qty != 0
        """
    ).fetchall()
    return {sym: int(qty) for sym, qty in rows}


def _existing_fill_exec_ids(con: sqlite3.Connection) -> set[str]:
    rows = con.execute("SELECT DISTINCT ib_order_id FROM fills").fetchall()
    return {str(r[0]) for r in rows}


def reconcile_at_boot() -> dict:
    """Run before the first tick. Returns a small summary dict."""
    _run_on_ib(_ensure_connected_async())
    ib_pos = _run_on_ib(_ib_positions_async())
    ib_map = {p["symbol"]: p["qty"] for p in ib_pos}

    with _conn() as con:
        db_map = _db_latest_positions(con)

        mismatch = ib_map != db_map
        if mismatch:
            log.warning("Position mismatch IB=%s vs DB=%s", ib_map, db_map)
            _snapshot_to_db(con, _run_on_ib(_account_values_async()), ib_pos)
            con.execute(
                "INSERT INTO decisions(ts, tick_key, summary, full_reasoning,"
                " skills_used, action, tickers) VALUES (?,?,?,?,?,?,?)",
                (
                    _now(),
                    "reconcile",
                    "Boot reconciliation: DB rewritten from IB.",
                    f"IB positions: {ib_map}\nDB positions before: {db_map}",
                    json.dumps([]),
                    "RECONCILE",
                    json.dumps(sorted(ib_map.keys())),
                ),
            )

        # Backfill any executions IB has that we don't.
        known = _existing_fill_exec_ids(con)
        backfilled = 0
        for trade in _ib.trades():
            ib_oid = trade.order.orderId
            if str(ib_oid) in known:
                continue
            for f in trade.fills:
                ts = f.time.isoformat() if f.time else _now()
                commission = (
                    float(f.commissionReport.commission)
                    if f.commissionReport else 0.0
                )
                con.execute(
                    "INSERT INTO fills(ts, ib_order_id, symbol, side, qty, price, commission)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (ts, ib_oid, trade.contract.symbol, trade.order.action,
                     int(f.execution.shares), float(f.execution.price), commission),
                )
                backfilled += 1

    return {
        "ib_positions": ib_map,
        "mismatch": mismatch,
        "fills_backfilled": backfilled,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(json.dumps(reconcile_at_boot(), indent=2, default=str))
