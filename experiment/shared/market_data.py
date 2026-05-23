"""市场数据获取。所有 agent 共享同一份数据,确保对比公平。

注意:这是骨架,真实用时 yfinance 有调用频率限制,生产中应加 cache + 重试。
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Dict, List, Optional

import yfinance as yf


@dataclass
class StockSnapshot:
    """一只股票在某一天的所有 agent 都会用到的数据。"""
    ticker: str
    price: float
    market_cap: Optional[float]
    pe_ratio: Optional[float]            # trailing P/E
    forward_pe: Optional[float]
    earnings_yield: Optional[float]      # 1 / P/E
    dividend_yield: Optional[float]
    roe: Optional[float]
    eps_growth_5y: Optional[float]       # 5 年盈利增长率,用于 PEG
    peg_ratio: Optional[float]
    return_6m: Optional[float]           # 6 个月动量
    return_12m: Optional[float]          # 12 个月动量


def get_treasury_10y() -> float:
    """10 年期美债收益率,百分比形式(4.67 而不是 0.0467)。"""
    t = yf.Ticker("^TNX")
    hist = t.history(period="5d")
    if hist.empty:
        raise RuntimeError("无法获取 10Y Treasury 数据")
    return float(hist["Close"].iloc[-1])


@lru_cache(maxsize=512)
def get_stock_snapshot(ticker: str, as_of: str) -> StockSnapshot:
    """获取一只股票在 as_of 这天的快照。

    as_of 是 'YYYY-MM-DD' 字符串。lru_cache 防止同一 tick 内重复调用。
    """
    t = yf.Ticker(ticker)
    info = t.info or {}

    # 价格(用 as_of 当天的收盘价)
    end = datetime.strptime(as_of, "%Y-%m-%d") + timedelta(days=1)
    start = end - timedelta(days=400)  # 多拿一些为了算 12m return
    hist = t.history(start=start.strftime("%Y-%m-%d"), end=end.strftime("%Y-%m-%d"))
    if hist.empty:
        raise RuntimeError(f"无法获取 {ticker} 的历史价格")
    price = float(hist["Close"].iloc[-1])

    # 动量
    return_6m = _safe_return(hist, days=126)
    return_12m = _safe_return(hist, days=252)

    pe = info.get("trailingPE")
    earnings_yield = (1 / pe * 100) if pe and pe > 0 else None  # 百分比形式

    # 增长率,info 里的 earningsGrowth 是 YoY,我们用 5y CAGR 估计
    eps_growth = info.get("earningsGrowth")
    peg = info.get("pegRatio")

    return StockSnapshot(
        ticker=ticker,
        price=price,
        market_cap=info.get("marketCap"),
        pe_ratio=pe,
        forward_pe=info.get("forwardPE"),
        earnings_yield=earnings_yield,
        dividend_yield=(info.get("dividendYield") or 0) * 100 if info.get("dividendYield") else None,
        roe=(info.get("returnOnEquity") or 0) * 100 if info.get("returnOnEquity") else None,
        eps_growth_5y=eps_growth * 100 if eps_growth else None,
        peg_ratio=peg,
        return_6m=return_6m,
        return_12m=return_12m,
    )


def _safe_return(hist, days: int) -> Optional[float]:
    if len(hist) < days + 1:
        return None
    return float((hist["Close"].iloc[-1] / hist["Close"].iloc[-days] - 1) * 100)


def get_prices(tickers: List[str], as_of: str) -> Dict[str, float]:
    """批量拿价格,供 NAV 计算用。"""
    return {t: get_stock_snapshot(t, as_of).price for t in tickers}


# Universe 定义(可以放到 yaml 里,但暂时硬编码)
SP500_TICKERS: List[str] = [
    # 真实用时应该从 wikipedia 或某个 API 拉完整 500 个。
    # 骨架先放 30 个有代表性的:
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "BRK-B", "LLY", "TSM", "V",
    "JPM", "JNJ", "WMT", "XOM", "UNH", "MA", "PG", "HD", "ORCL", "AVGO",
    "KO", "PEP", "MRK", "ABBV", "COST", "BAC", "CVX", "TMO", "MCD", "ADBE",
]

MEGA_CAP_TICKERS: List[str] = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "BRK-B", "LLY", "TSM", "V",
    "JPM", "AVGO",
]
