"""Phase-0/1 FAKE broker. Same tool signatures as the eventual ib_async wrapper,
so swapping later is a one-file change. State persists to data/trader.db
(orders, fills, positions_snapshot, nav_snapshot) so ticks carry continuity."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

import yfinance as yf
from langchain_core.tools import tool

from .guardrails import validate_order

_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "trader.db"
_STARTING_NAV = 100_000.0

_STATE: dict = {
    "cash": _STARTING_NAV,
    "starting_nav": _STARTING_NAV,
    "positions": {},  # symbol -> {"qty": int, "avg_cost": float}
    "next_order_id": 1,
}


def _conn():
    return sqlite3.connect(_DB_PATH)


def _now() -> str:
    return dt.datetime.utcnow().isoformat() + "Z"


def _load_state() -> None:
    """Rehydrate _STATE from SQLite. Falls back to defaults if DB is fresh."""
    if not _DB_PATH.exists():
        return
    try:
        with _conn() as con:
            con.row_factory = sqlite3.Row
            # Seed opening snapshot if table is empty so starting_nav anchors at $100k.
            if not con.execute("SELECT 1 FROM nav_snapshot LIMIT 1").fetchone():
                con.execute(
                    "INSERT INTO nav_snapshot(ts, net_liq, cash, buying_power,"
                    " day_pnl, unrealized, realized_ytd) VALUES (?,?,?,?,?,?,?)",
                    (_now(), _STARTING_NAV, _STARTING_NAV, _STARTING_NAV, 0.0, 0.0, 0.0),
                )
            # Latest NAV snapshot → cash + starting_nav
            row = con.execute(
                "SELECT ts, net_liq, cash FROM nav_snapshot ORDER BY ts DESC LIMIT 1"
            ).fetchone()
            if row:
                _STATE["cash"] = float(row["cash"])
                first = con.execute(
                    "SELECT net_liq FROM nav_snapshot ORDER BY ts ASC LIMIT 1"
                ).fetchone()
                _STATE["starting_nav"] = float(first["net_liq"]) if first else _STARTING_NAV
            # Latest positions per symbol (where qty != 0)
            latest = con.execute(
                """
                SELECT p.symbol, p.qty, p.avg_cost
                FROM positions_snapshot p
                JOIN (
                    SELECT symbol, MAX(ts) AS mx FROM positions_snapshot GROUP BY symbol
                ) m ON p.symbol = m.symbol AND p.ts = m.mx
                WHERE p.qty != 0
                """
            ).fetchall()
            _STATE["positions"] = {
                r["symbol"]: {"qty": int(r["qty"]), "avg_cost": float(r["avg_cost"])}
                for r in latest
            }
            # Next order id
            row = con.execute("SELECT MAX(ib_order_id) AS mx FROM orders").fetchone()
            _STATE["next_order_id"] = (int(row["mx"]) + 1) if row and row["mx"] else 1
    except sqlite3.OperationalError:
        # Tables missing — DB hasn't been initialized. Use defaults.
        pass


def _last_price(symbol: str) -> float:
    from .market_data import yf_symbol
    fi = yf.Ticker(yf_symbol(symbol)).fast_info
    return float(fi.get("lastPrice") or fi.get("previousClose") or 0.0)


def _nav() -> float:
    pos_value = sum(p["qty"] * _last_price(s) for s, p in _STATE["positions"].items())
    return _STATE["cash"] + pos_value


def _position_value(symbol: str) -> float:
    p = _STATE["positions"].get(symbol)
    return p["qty"] * _last_price(symbol) if p else 0.0


def _day_pnl_pct() -> float:
    sn = _STATE["starting_nav"] or _STARTING_NAV
    return (_nav() - sn) / sn


def _snapshot_to_db(con: sqlite3.Connection) -> None:
    ts = _now()
    nav = _nav()
    # nav_snapshot
    con.execute(
        "INSERT OR REPLACE INTO nav_snapshot(ts, net_liq, cash, buying_power,"
        " day_pnl, unrealized, realized_ytd) VALUES (?,?,?,?,?,?,?)",
        (ts, nav, _STATE["cash"], _STATE["cash"], _day_pnl_pct(), None, None),
    )
    # positions_snapshot — one row per current position
    for sym, p in _STATE["positions"].items():
        mkt = _last_price(sym)
        con.execute(
            "INSERT OR REPLACE INTO positions_snapshot(ts, symbol, qty, avg_cost,"
            " mkt_price, unrealized) VALUES (?,?,?,?,?,?)",
            (ts, sym, p["qty"], p["avg_cost"], mkt, (mkt - p["avg_cost"]) * p["qty"]),
        )


def _record_order_and_fill(con: sqlite3.Connection, order: dict) -> None:
    con.execute(
        "INSERT INTO orders(ts_submitted, ib_order_id, symbol, side, qty,"
        " order_type, limit_price, status) VALUES (?,?,?,?,?,?,?,?)",
        (order["ts"], order["order_id"], order["symbol"], order["side"],
         order["qty"], order["order_type"], order["limit_price"], order["status"]),
    )
    if order["status"] == "Filled":
        con.execute(
            "INSERT INTO fills(ts, ib_order_id, symbol, side, qty, price, commission)"
            " VALUES (?,?,?,?,?,?,?)",
            (order["ts"], order["order_id"], order["symbol"], order["side"],
             order["qty"], order["avg_fill_price"], 0.0),
        )


_load_state()


@tool
def get_account_summary() -> dict:
    """Return cash, net liquidation value, buying power, and day P&L pct."""
    return {
        "net_liq": round(_nav(), 2),
        "cash": round(_STATE["cash"], 2),
        "buying_power": round(_STATE["cash"], 2),
        "day_pnl_pct": round(_day_pnl_pct(), 4),
        "starting_nav": _STATE["starting_nav"],
    }


@tool
def get_positions() -> list[dict]:
    """List open positions with avg cost, current mkt price, and unrealized P&L."""
    out = []
    for sym, p in _STATE["positions"].items():
        mkt = _last_price(sym)
        out.append({
            "symbol": sym,
            "qty": p["qty"],
            "avg_cost": round(p["avg_cost"], 2),
            "mkt_price": round(mkt, 2),
            "unrealized": round((mkt - p["avg_cost"]) * p["qty"], 2),
        })
    return out


@tool
def place_order(
    symbol: str,
    side: str,
    quantity: int,
    order_type: str = "MKT",
    limit_price: float | None = None,
) -> dict:
    """Place a paper order. side='BUY'|'SELL'. order_type='MKT'|'LMT'.
    Enforces allowlist, position/order caps, cash floor, and daily-loss kill."""
    est_price = limit_price if order_type == "LMT" and limit_price else _last_price(symbol)
    err = validate_order(
        symbol=symbol,
        side=side,
        qty=quantity,
        order_type=order_type,
        limit_price=limit_price,
        nav=_nav(),
        cash=_STATE["cash"],
        current_position_value=_position_value(symbol),
        estimated_fill_price=est_price,
        day_pnl_pct=_day_pnl_pct(),
    )
    if err:
        return {"error": err}

    fill_price = est_price
    order_id = _STATE["next_order_id"]
    _STATE["next_order_id"] += 1

    if side == "BUY":
        _STATE["cash"] -= quantity * fill_price
        pos = _STATE["positions"].setdefault(symbol, {"qty": 0, "avg_cost": 0.0})
        new_qty = pos["qty"] + quantity
        pos["avg_cost"] = (pos["avg_cost"] * pos["qty"] + fill_price * quantity) / new_qty
        pos["qty"] = new_qty
    else:  # SELL
        pos = _STATE["positions"].get(symbol)
        if not pos or pos["qty"] < quantity:
            return {"error": "long-only: cannot sell more than held"}
        _STATE["cash"] += quantity * fill_price
        pos["qty"] -= quantity
        if pos["qty"] == 0:
            del _STATE["positions"][symbol]

    order = {
        "order_id": order_id,
        "ts": _now(),
        "symbol": symbol,
        "side": side,
        "qty": quantity,
        "order_type": order_type,
        "limit_price": limit_price,
        "status": "Filled",
        "avg_fill_price": round(fill_price, 4),
    }
    with _conn() as con:
        _record_order_and_fill(con, order)
        _snapshot_to_db(con)
    return order


@tool
def cancel_order(order_id: int) -> dict:
    """Cancel a working order. (Fake broker fills instantly, so this is mostly a no-op.)"""
    with _conn() as con:
        cur = con.execute(
            "UPDATE orders SET status='Cancelled' WHERE ib_order_id=? AND status!='Filled'",
            (order_id,),
        )
        if cur.rowcount:
            return {"cancelled": order_id}
    return {"error": "order not found or already filled"}


IBKR_TOOLS = [get_account_summary, get_positions, place_order, cancel_order]
