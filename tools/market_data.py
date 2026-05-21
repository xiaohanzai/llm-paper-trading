"""Market-data tools: yfinance quotes/history, FMP fundamentals, Finnhub news,
FRED macro. Each is exposed to the agent as a @tool with a TTL cache."""

from __future__ import annotations

import datetime as dt
import os

import requests
import yfinance as yf
from dotenv import load_dotenv
from langchain_core.tools import tool

from .cache import ttl_cache

load_dotenv()

FMP_KEY = os.environ.get("FMP_API_KEY", "")
FINNHUB_KEY = os.environ.get("FINNHUB_API_KEY", "")
FRED_KEY = os.environ.get("FRED_API_KEY", "")


def yf_symbol(symbol: str) -> str:
    """Translate allowlist tickers (IB form, e.g. 'BRK.B') to yfinance's
    class-share convention ('BRK-B'). Pass-through for everything else."""
    return symbol.replace(".", "-") if "." in symbol else symbol


def _safe_get(url: str, params: dict) -> tuple[dict | list | None, str | None]:
    """Return (json, None) on success, (None, error_msg) on failure."""
    try:
        r = requests.get(url, params=params, timeout=15)
        if r.status_code >= 400:
            return None, f"HTTP {r.status_code}: {r.text[:200]}"
        return r.json(), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


@tool
@ttl_cache(maxsize=512, ttl_seconds=60)
def get_quote(symbol: str) -> dict:
    """Latest quote via yfinance. Returns last price, previous close, and pct change."""
    try:
        info = yf.Ticker(yf_symbol(symbol)).fast_info
        last = float(info.get("lastPrice") or 0.0)
        prev = float(info.get("previousClose") or 0.0)
    except Exception as e:
        return {"symbol": symbol, "error": f"{type(e).__name__}: {e}"}
    pct = (last / prev - 1.0) if prev else 0.0
    return {
        "symbol": symbol,
        "last": last,
        "prev_close": prev,
        "pct_change": round(pct, 4),
        "as_of": dt.datetime.utcnow().isoformat() + "Z",
    }


@tool
@ttl_cache(maxsize=256, ttl_seconds=3600)
def get_history(symbol: str, period: str = "6mo", interval: str = "1d") -> list[dict]:
    """OHLCV history. period e.g. '6mo','1y'; interval e.g. '1d','1h'.
    Returns a list of {date, open, high, low, close, volume}."""
    try:
        df = yf.Ticker(yf_symbol(symbol)).history(period=period, interval=interval, auto_adjust=False)
    except Exception as e:
        return [{"error": f"{type(e).__name__}: {e}"}]
    if df.empty:
        return []
    df = df.reset_index()
    date_col = "Date" if "Date" in df.columns else "Datetime"
    return [
        {
            "date": row[date_col].isoformat(),
            "open": float(row["Open"]),
            "high": float(row["High"]),
            "low": float(row["Low"]),
            "close": float(row["Close"]),
            "volume": int(row["Volume"]),
        }
        for _, row in df.iterrows()
    ]


@tool
@ttl_cache(maxsize=256, ttl_seconds=24 * 3600)
def get_fundamentals(symbol: str) -> dict:
    """Key TTM metrics + ratios from FMP /stable. Cached 24h."""
    if not FMP_KEY:
        return {"error": "FMP_API_KEY not set"}
    out: dict = {"symbol": symbol}
    for endpoint, label in [("key-metrics-ttm", "metrics"), ("ratios-ttm", "ratios")]:
        data, err = _safe_get(
            f"https://financialmodelingprep.com/stable/{endpoint}",
            {"symbol": symbol, "apikey": FMP_KEY},
        )
        if err:
            out[label] = {"error": err}
        else:
            out[label] = data[0] if isinstance(data, list) and data else (data or {})
    return out


@tool
@ttl_cache(maxsize=256, ttl_seconds=15 * 60)
def get_news(symbol: str, days: int = 7) -> list[dict]:
    """Recent company news from Finnhub. Returns up to 20 headlines."""
    if not FINNHUB_KEY:
        return [{"error": "FINNHUB_API_KEY not set"}]
    today = dt.date.today()
    items, err = _safe_get(
        "https://finnhub.io/api/v1/company-news",
        {
            "symbol": symbol,
            "from": (today - dt.timedelta(days=days)).isoformat(),
            "to": today.isoformat(),
            "token": FINNHUB_KEY,
        },
    )
    if err:
        return [{"error": err}]
    return [
        {
            "headline": x.get("headline", ""),
            "datetime": dt.datetime.fromtimestamp(x.get("datetime", 0)).isoformat(),
            "source": x.get("source", ""),
            "url": x.get("url", ""),
        }
        for x in (items or [])[:20]
    ]


@tool
@ttl_cache(maxsize=256, ttl_seconds=6 * 3600)
def get_macro_series(series_id: str, periods: int = 24) -> list[dict]:
    """Pull a FRED macro series (e.g. DGS10, FEDFUNDS, UNRATE, CPIAUCSL).
    Returns the last `periods` observations as {date, value}."""
    if not FRED_KEY:
        return [{"error": "FRED_API_KEY not set"}]
    data, err = _safe_get(
        "https://api.stlouisfed.org/fred/series/observations",
        {"series_id": series_id, "api_key": FRED_KEY, "file_type": "json"},
    )
    if err:
        return [{"error": err}]
    obs = (data or {}).get("observations", [])[-periods:]
    return [{"date": o["date"], "value": o["value"]} for o in obs]


MARKET_DATA_TOOLS = [get_quote, get_history, get_fundamentals, get_news, get_macro_series]
