"""Real IBKR broker via ib_async. Same tool signatures as tools/ibkr_fake.py
so swapping is a one-line change in agent/runner.py.

Connection settings come from .env:
  IBKR_HOST=127.0.0.1
  IBKR_PORT=7497            # paper; 7496 is live
  IBKR_CLIENT_ID=13         # 11=daemon, 12=ui, 13=repl/oneshot
  IBKR_READONLY=1           # set to 0 only when you actually want orders to fire
  IBKR_FILL_TIMEOUT=30      # seconds to wait for terminal order state
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
import os
import sqlite3
import threading
from pathlib import Path

import yfinance as yf
from dotenv import load_dotenv
from ib_async import IB, LimitOrder, MarketOrder, PnL, Stock
from langchain_core.tools import tool

from .guardrails import validate_order
from .market_data import yf_symbol

load_dotenv()

_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "trader.db"
_HOST = os.environ.get("IBKR_HOST", "127.0.0.1")
_PORT = int(os.environ.get("IBKR_PORT", "7497"))
_CLIENT_ID = int(os.environ.get("IBKR_CLIENT_ID", "13"))
_READONLY = os.environ.get("IBKR_READONLY", "1") not in ("0", "false", "False", "")
_FILL_TIMEOUT = float(os.environ.get("IBKR_FILL_TIMEOUT", "30"))
_IB_CALL_TIMEOUT = float(os.environ.get("IBKR_CALL_TIMEOUT", "60"))
_PNL_INIT_WAIT = float(os.environ.get("IBKR_PNL_INIT_WAIT", "2.0"))

# All IB I/O runs on a single dedicated thread that owns its own asyncio
# loop. ib_async registers the IB socket reader on whatever loop first calls
# connect(); if subsequent calls come from a different thread (which they
# do under LangGraph's parallel ToolNode), their responses are delivered to
# a loop that isn't running and they hang forever. Pinning everything to
# one loop fixes that. The `_ib_lock` still serializes higher-level state
# (e.g. don't let two ticks both call place_order at the same instant), but
# loop affinity is what actually unblocks the parallel dispatch case.
_ib = IB()
_ib_lock = threading.RLock()
# Set by _ensure_connected_async on first connect. ib_async fills the fields
# asynchronously via pnlEvent; reads from other threads are atomic float
# reads so no extra lock is needed.
_pnl: PnL | None = None
_ib_loop = asyncio.new_event_loop()
_ib_thread = threading.Thread(
    target=lambda: (asyncio.set_event_loop(_ib_loop), _ib_loop.run_forever()),
    name="ib-loop",
    daemon=True,
)
_ib_thread.start()


def _run_on_ib(coro, timeout: float | None = None):
    """Submit coro to the dedicated IB loop and block for the result.
    Raises concurrent.futures.TimeoutError if it doesn't return in time."""
    fut = asyncio.run_coroutine_threadsafe(coro, _ib_loop)
    return fut.result(timeout=timeout if timeout is not None else _IB_CALL_TIMEOUT)


async def _ensure_connected_async() -> None:
    global _pnl
    reconnected = False
    if not _ib.isConnected():
        await _ib.connectAsync(_HOST, _PORT, clientId=_CLIENT_ID, readonly=_READONLY)
        _pnl = None
        reconnected = True
    if _pnl is None:
        accts = _ib.managedAccounts()
        if accts:
            _pnl = _ib.reqPnL(accts[0])
            # pnlEvent fires asynchronously; give it a moment so the first
            # caller doesn't see NaN.
            if reconnected and _PNL_INIT_WAIT > 0:
                await asyncio.sleep(_PNL_INIT_WAIT)


def _daily_pnl_dollars() -> float | None:
    """IB's account-level daily PnL in dollars, or None if the subscription
    hasn't received its first update yet (NaN sentinel)."""
    if _pnl is None:
        return None
    val = _pnl.dailyPnL
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    return float(val)


def _daily_pnl_pct(net_liq: float) -> float | None:
    """Daily PnL as a fraction of current NAV. None when IB hasn't reported
    yet — callers fall back to 0.0 for the circuit-breaker check."""
    dollars = _daily_pnl_dollars()
    if dollars is None or not net_liq:
        return None
    return dollars / net_liq


def _conn():
    return sqlite3.connect(_DB_PATH)


def _now() -> str:
    return dt.datetime.utcnow().isoformat() + "Z"


async def _account_async() -> str:
    await _ensure_connected_async()
    accts = _ib.managedAccounts()
    if not accts:
        raise RuntimeError("no managed accounts returned by IB")
    return accts[0]


async def _account_values_async() -> dict[str, float]:
    """NetLiquidation, TotalCashValue, BuyingPower for the default account."""
    acct = await _account_async()
    rows = await _ib.accountSummaryAsync(acct)
    out: dict[str, float] = {}
    for r in rows:
        try:
            out[r.tag] = float(r.value)
        except (ValueError, TypeError):
            pass
    return out


def _last_price(symbol: str) -> float:
    """Reference price via yfinance — avoids IB market-data subscription
    coupling so the agent still gets sensible prices on paper accounts that
    only subscribe to the free bundle."""
    fi = yf.Ticker(yf_symbol(symbol)).fast_info
    return float(fi.get("lastPrice") or fi.get("previousClose") or 0.0)


def _starting_nav(con: sqlite3.Connection, current_net_liq: float) -> float:
    """Anchor for since-inception P&L. Returns first-ever nav_snapshot row.
    If the table is empty, writes an opening snapshot at current_net_liq."""
    row = con.execute(
        "SELECT net_liq FROM nav_snapshot ORDER BY ts ASC LIMIT 1"
    ).fetchone()
    if row:
        return float(row[0])
    con.execute(
        "INSERT INTO nav_snapshot(ts, net_liq, cash, buying_power,"
        " day_pnl, unrealized, realized_ytd) VALUES (?,?,?,?,?,?,?)",
        (_now(), current_net_liq, current_net_liq, current_net_liq, 0.0, 0.0, 0.0),
    )
    return current_net_liq


async def _ib_positions_async() -> list[dict]:
    await _ensure_connected_async()
    await _ib.reqPositionsAsync()
    out: list[dict] = []
    for pos in _ib.positions():
        if pos.position == 0:
            continue
        sym = pos.contract.symbol
        qty = int(pos.position)
        avg = float(pos.avgCost)
        mkt = _last_price(sym)
        out.append({
            "symbol": sym,
            "qty": qty,
            "avg_cost": round(avg, 2),
            "mkt_price": round(mkt, 2),
            "unrealized": round((mkt - avg) * qty, 2),
        })
    return out


def _snapshot_to_db(con: sqlite3.Connection, av: dict[str, float],
                    positions: list[dict]) -> None:
    ts = _now()
    net_liq = av.get("NetLiquidation", 0.0)
    cash = av.get("TotalCashValue", 0.0)
    bp = av.get("BuyingPower", cash)
    _starting_nav(con, net_liq)  # seed inception row if empty
    # day_pnl is now IB's true daily PnL (as a fraction of NAV), not
    # since-inception. Falls back to 0.0 when the PnL subscription is still
    # warming up so the journal column is never NULL.
    day_pnl = _daily_pnl_pct(net_liq) or 0.0
    con.execute(
        "INSERT OR REPLACE INTO nav_snapshot(ts, net_liq, cash, buying_power,"
        " day_pnl, unrealized, realized_ytd) VALUES (?,?,?,?,?,?,?)",
        (ts, net_liq, cash, bp, day_pnl, None, None),
    )
    for p in positions:
        con.execute(
            "INSERT OR REPLACE INTO positions_snapshot(ts, symbol, qty, avg_cost,"
            " mkt_price, unrealized) VALUES (?,?,?,?,?,?)",
            (ts, p["symbol"], p["qty"], p["avg_cost"], p["mkt_price"], p["unrealized"]),
        )


@tool
def get_account_summary() -> dict:
    """Return cash, net liquidation value, buying power, IB's true daily P&L
    (today only, the metric the circuit breaker uses), and since-inception
    P&L for context."""
    with _ib_lock:
        try:
            av = _run_on_ib(_account_values_async())
        except Exception as e:
            return {"error": f"ib call failed: {e!r}"}
        net_liq = av.get("NetLiquidation", 0.0)
        cash = av.get("TotalCashValue", 0.0)
        with _conn() as con:
            starting = _starting_nav(con, net_liq)
        inception_pnl = (net_liq - starting) / starting if starting else 0.0
        daily_dollars = _daily_pnl_dollars()
        daily_pct = _daily_pnl_pct(net_liq)
        return {
            "net_liq": round(net_liq, 2),
            "cash": round(cash, 2),
            "buying_power": round(av.get("BuyingPower", cash), 2),
            "day_pnl_pct": round(daily_pct, 4) if daily_pct is not None else None,
            "day_pnl_dollars": round(daily_dollars, 2) if daily_dollars is not None else None,
            "inception_pnl_pct": round(inception_pnl, 4),
            "starting_nav": round(starting, 2),
        }


@tool
def get_positions() -> list[dict]:
    """List open positions with avg cost, current mkt price, and unrealized P&L."""
    with _ib_lock:
        try:
            return _run_on_ib(_ib_positions_async())
        except Exception as e:
            return [{"error": f"ib call failed: {e!r}"}]


@tool
def place_order(
    symbol: str,
    side: str,
    quantity: int,
    order_type: str = "MKT",
    limit_price: float | None = None,
) -> dict:
    """Place a paper order. side='BUY'|'SELL'. order_type='MKT'|'LMT'.
    Enforces allowlist, position/order caps, cash floor, daily-loss kill."""
    if _READONLY:
        return {"error": "broker is read-only; set IBKR_READONLY=0 in .env to enable trading"}

    with _ib_lock:
        try:
            return _run_on_ib(
                _place_order_async(symbol, side, quantity, order_type, limit_price),
                timeout=_IB_CALL_TIMEOUT + _FILL_TIMEOUT,
            )
        except Exception as e:
            return {"error": f"ib call failed: {e!r}"}


async def _place_order_async(symbol, side, quantity, order_type, limit_price):
    await _ensure_connected_async()
    av = await _account_values_async()
    net_liq = av.get("NetLiquidation", 0.0)
    cash = av.get("TotalCashValue", 0.0)
    with _conn() as con:
        _starting_nav(con, net_liq)  # seed inception row if empty
    # Circuit breaker uses IB's true daily PnL. If the subscription hasn't
    # populated yet (NaN), default to 0.0 — the position/order/cash caps
    # still apply, but we don't trip the daily-loss kill on stale data.
    day_pnl_pct = _daily_pnl_pct(net_liq) or 0.0

    positions = await _ib_positions_async()
    held_qty = 0
    cur_val = 0.0
    for p in positions:
        if p["symbol"] == symbol:
            held_qty = p["qty"]
            cur_val = p["qty"] * p["mkt_price"]
            break

    est_price = limit_price if order_type == "LMT" and limit_price else _last_price(symbol)

    err = validate_order(
        symbol=symbol, side=side, qty=quantity, order_type=order_type,
        limit_price=limit_price, nav=net_liq, cash=cash,
        current_position_value=cur_val, estimated_fill_price=est_price,
        day_pnl_pct=day_pnl_pct,
    )
    if err:
        return {"error": err}
    if side == "SELL" and held_qty < quantity:
        return {"error": "long-only: cannot sell more than held"}

    contract = Stock(symbol, "SMART", "USD")
    qualified = await _ib.qualifyContractsAsync(contract)
    if not qualified:
        return {"error": f"could not qualify contract for {symbol}"}

    if order_type == "LMT":
        order = LimitOrder(side, quantity, limit_price)
    else:
        order = MarketOrder(side, quantity)

    trade = _ib.placeOrder(contract, order)
    deadline = asyncio.get_event_loop().time() + _FILL_TIMEOUT
    while not trade.isDone() and asyncio.get_event_loop().time() < deadline:
        await asyncio.sleep(0.5)

    status = trade.orderStatus.status
    avg_fill = float(trade.orderStatus.avgFillPrice or 0.0)
    filled_qty = int(trade.orderStatus.filled or 0)
    ib_oid = trade.order.orderId

    result = {
        "order_id": ib_oid,
        "ts": _now(),
        "symbol": symbol,
        "side": side,
        "qty": quantity,
        "order_type": order_type,
        "limit_price": limit_price,
        "status": status,
        "avg_fill_price": round(avg_fill, 4) if avg_fill else None,
        "filled_qty": filled_qty,
    }
    with _conn() as con:
        con.execute(
            "INSERT INTO orders(ts_submitted, ib_order_id, symbol, side, qty,"
            " order_type, limit_price, status) VALUES (?,?,?,?,?,?,?,?)",
            (result["ts"], ib_oid, symbol, side, quantity, order_type, limit_price, status),
        )
        for f in trade.fills:
            ts = f.time.isoformat() if f.time else _now()
            commission = float(f.commissionReport.commission) if f.commissionReport else 0.0
            con.execute(
                "INSERT INTO fills(ts, ib_order_id, symbol, side, qty, price, commission)"
                " VALUES (?,?,?,?,?,?,?)",
                (ts, ib_oid, symbol, side, int(f.execution.shares),
                 float(f.execution.price), commission),
            )
        av_after = await _account_values_async()
        positions_after = await _ib_positions_async()
        _snapshot_to_db(con, av_after, positions_after)
    return result


@tool
def cancel_order(order_id: int) -> dict:
    """Cancel a working order by IB order id."""
    with _ib_lock:
        try:
            return _run_on_ib(_cancel_order_async(order_id))
        except Exception as e:
            return {"error": f"ib call failed: {e!r}"}


async def _cancel_order_async(order_id: int) -> dict:
    await _ensure_connected_async()
    for trade in _ib.trades():
        if trade.order.orderId == order_id and not trade.isDone():
            _ib.cancelOrder(trade.order)
            with _conn() as con:
                con.execute(
                    "UPDATE orders SET status='Cancelled' WHERE ib_order_id=?",
                    (order_id,),
                )
            return {"cancelled": order_id}
    return {"error": "order not found or already done"}


IBKR_TOOLS = [get_account_summary, get_positions, place_order, cancel_order]
