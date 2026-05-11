"""Calls each market-data tool once for AAPL and prints the result.
Run: .venv/bin/python -m scripts.smoke_test_data"""

import json
import sys

from tools.market_data import (
    get_fundamentals,
    get_history,
    get_macro_series,
    get_news,
    get_quote,
)


def show(name, value):
    print(f"\n=== {name} ===")
    if isinstance(value, list):
        print(f"({len(value)} items, showing up to 3)")
        value = value[:3]
    print(json.dumps(value, indent=2, default=str))


def main():
    symbol = sys.argv[1] if len(sys.argv) > 1 else "AAPL"
    show("get_quote", get_quote.invoke({"symbol": symbol}))
    show("get_history(6mo,1d)", get_history.invoke({"symbol": symbol, "period": "6mo"}))
    show("get_fundamentals", get_fundamentals.invoke({"symbol": symbol}))
    show("get_news(7d)", get_news.invoke({"symbol": symbol, "days": 7}))
    show("get_macro_series(DGS10,6)", get_macro_series.invoke({"series_id": "DGS10", "periods": 6}))


if __name__ == "__main__":
    main()
