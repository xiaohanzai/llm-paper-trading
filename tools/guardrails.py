"""Hard-coded risk rules that orders MUST satisfy. Cannot be overridden by the
LLM — these run inside the order tool before submission."""

import os

from dotenv import load_dotenv

load_dotenv()

MAX_POSITION_PCT = float(os.environ.get("MAX_POSITION_PCT", "0.10"))
MAX_ORDER_PCT = float(os.environ.get("MAX_ORDER_PCT", "0.05"))
CASH_FLOOR_PCT = float(os.environ.get("CASH_FLOOR_PCT", "0.05"))
DAILY_LOSS_KILL = float(os.environ.get("DAILY_LOSS_KILL", "-0.03"))

# S&P 100 (subset) + broad/sector ETFs. Expand as needed.
ALLOWED_TICKERS = frozenset(
    [
        # Mega-cap tech
        "AAPL", "MSFT", "NVDA", "GOOGL", "GOOG", "AMZN", "META", "TSLA",
        # Other mega-caps
        "BRK.B", "JPM", "V", "MA", "WMT", "PG", "HD", "UNH", "JNJ", "XOM",
        "CVX", "ABBV", "LLY", "MRK", "PFE", "BAC", "COST", "KO", "PEP",
        "MCD", "TMO", "AVGO", "ADBE", "CRM", "ORCL", "CSCO", "NFLX", "AMD",
        "INTC", "QCOM", "TXN", "IBM", "DIS", "NKE", "SBUX", "BA", "CAT",
        "GE", "HON", "RTX", "UPS", "GS", "MS", "C", "WFC", "AXP", "BLK",
        # ETFs (broad + sector)
        "SPY", "QQQ", "IWM", "XLK", "XLF", "XLE",
    ]
)


def validate_order(
    symbol: str,
    side: str,
    qty: int,
    order_type: str,
    limit_price: float | None,
    nav: float,
    cash: float,
    current_position_value: float,
    estimated_fill_price: float,
    day_pnl_pct: float,
) -> str | None:
    """Returns an error string if the order is invalid, else None."""
    if symbol not in ALLOWED_TICKERS:
        return f"{symbol} not in allowlist"
    if side not in ("BUY", "SELL"):
        return f"bad side {side!r}"
    if qty <= 0 or qty > 10_000:
        return f"bad quantity {qty}"
    if order_type not in ("MKT", "LMT"):
        return f"bad order_type {order_type!r}"
    if order_type == "LMT" and (limit_price is None or limit_price <= 0):
        return "LMT order requires positive limit_price"
    if day_pnl_pct <= DAILY_LOSS_KILL:
        return "circuit breaker: daily loss limit hit"

    order_value = qty * estimated_fill_price
    if side == "BUY":
        if order_value > MAX_ORDER_PCT * nav:
            return f"order ${order_value:,.0f} exceeds {MAX_ORDER_PCT:.0%} NAV cap"
        if current_position_value + order_value > MAX_POSITION_PCT * nav:
            return f"position would exceed {MAX_POSITION_PCT:.0%} NAV cap"
        if cash - order_value < CASH_FLOOR_PCT * nav:
            return f"would breach {CASH_FLOOR_PCT:.0%} cash floor"
    elif side == "SELL":
        # Long-only: never sell more than we hold.
        if current_position_value <= 0:
            return "long-only: no position to sell"
    return None
