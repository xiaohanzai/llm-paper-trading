---
name: ibkr-paper-trading
description: Use this skill any time you intend to place, cancel, or inspect an order against IBKR paper. Defines the workflow, order-type discipline, and paper-trading caveats.
---

# Hard rules (the tool enforces these — don't try to bypass)

- Tickers must be in the allowlist (S&P 100 + SPY/QQQ/IWM/XLK/XLF/XLE).
- Long-only. No SELL beyond current position. No shorting.
- Max single position 10% NAV. Max single order 5% NAV. Cash floor 5%.
- If the daily-loss circuit breaker has tripped, all orders refuse.

# Order types

- `MKT` — use only when you accept any fill. Note in the journal that you used a market order so slippage can be audited later.
- `LMT` — preferred. Choose the limit at most 0.5% inside the current bid/ask for liquid names.

# Workflow

1. `get_account_summary` — confirm NAV and buying power.
2. `get_positions` — see what you hold.
3. If buying: compute size with the `position-sizing` skill first.
4. `place_order(symbol, side, quantity, order_type, limit_price)`.
5. On any non-Filled status after 60s, decide: wait, modify, or cancel via `cancel_order`.
6. Record the `order_id` in the journal entry.

# Paper-trading caveats

- Stops are simulated. Slippage in paper may understate real slippage.
- VWAP, Auction, RFQ, and Pegged-to-Market are NOT supported in paper.
- Penny option fills never happen in paper (options not in v1 anyway).
