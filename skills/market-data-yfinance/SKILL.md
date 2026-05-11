---
name: market-data-yfinance
description: Use this skill whenever you need price history, current quotes, fundamentals, company news, or FRED macro series. Wraps yfinance, FMP, Finnhub, and FRED via the get_quote / get_history / get_fundamentals / get_news / get_macro_series tools.
---

# When to use

- Pulling 6-month or 1-year price history for chart review or trend checks.
- Getting current ratios (P/E, P/B, ROIC, FCF yield) before a buy decision.
- Pulling the last 7 days of headlines on a ticker before earnings.
- Pulling macro series (DGS10, FEDFUNDS, UNRATE, CPIAUCSL) for regime checks.

# How

1. Quotes / history -> `get_quote`, `get_history`.
2. Fundamentals -> `get_fundamentals` (FMP).
3. News -> `get_news` (Finnhub, last 7d default).
4. Macro -> `get_macro_series` with FRED series id.

# Output discipline

- Always report numbers with units and as-of dates.
- If a value looks stale (>24h) call the tool again rather than trusting cache.
- If a fundamentals field is missing, say so — do not fabricate.
