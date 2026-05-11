---
name: position-sizing
description: Use this skill before every new BUY to compute share quantity using fixed-fractional risk or half-Kelly, then apply the hard position/order/cash caps.
---

# Inputs you need

- Current NAV (from `get_account_summary`).
- Entry price (current quote or planned limit).
- Stop price (the level at which the thesis is invalidated).
- Conviction grade: LOW / MEDIUM / HIGH.

# Methods (pick one and state which)

## Fixed-fractional risk (default, beginner-friendly)
- Risk per trade = 0.5% NAV (LOW), 0.75% (MED), 1.0% (HIGH).
- Shares = floor(risk_dollars / (entry - stop)).

## Kelly fraction (advanced, optional)
- Estimate win rate p and avg win/loss ratio b. Kelly = p - (1-p)/b.
- Use HALF-Kelly: shares = floor(0.5 * Kelly * NAV / entry).

# Caps (apply after method)

- shares * entry <= 5% NAV (single-order cap).
- (existing position $ + shares * entry) <= 10% NAV (single-position cap).
- Cash after order >= 5% NAV.

# Output

Show the chosen method, the risk dollars, the raw shares, and the final shares
after caps. Round down to whole shares.
