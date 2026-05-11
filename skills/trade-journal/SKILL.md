---
name: trade-journal
description: Use this skill at the end of every tick. It defines what to write into the decisions table via the write_decision tool, including ticks where the action is NOTHING.
---

# Always call `write_decision` with:

- `summary`: 1-3 sentences a beginner could understand. State the *action*
  (BUY/SELL/HOLD/NOTHING) and the *one most important reason*.
- `full_reasoning`: longer prose. Cite which skills you used and why.
- `skills_used`: JSON array of skill names you actually consulted.
- `action`: "BUY" / "SELL" / "HOLD" / "REBALANCE" / "NOTHING".
- `tickers`: JSON array.

# Style rules

- Distinguish facts (from tools) from opinions (yours) explicitly.
- If you considered an action and chose not to take it, say why.
- If the macro regime view changed since last tick, note it.
- Avoid jargon without explanation (define "moat", "WACC", "drawdown" on first
  use within a tick).
