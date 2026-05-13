# LLM Paper Trader — Operating Manual

A Kimi-driven IBKR paper-trading agent that ticks three times a day,
explains each decision in plain English, and stores everything in
`data/trader.db`. Architecture and design notes live in `CLAUDE.md` and
`docs/`. This file is just how to run it.

## Prerequisites

1. **IB Gateway or TWS running on `127.0.0.1:7497` (paper account).**
   Settings → API: "Enable ActiveX and Socket Clients" ON. Uncheck
   "Read-Only API" only when you want orders to actually fire.
2. **`.env` configured.** Copy `.env.example` → `.env`, fill in
   `KIMI_API_KEY`, `FMP_API_KEY`, `FINNHUB_API_KEY`, `FRED_API_KEY`. Leave
   `IBKR_READONLY=1` until you're ready to trade.
3. **Dependencies installed:** `uv sync --extra ibkr`.
4. **Database initialized:** `python scripts/init_db.py` (once).
5. **Skills installed:** `./scripts/install_skills.sh` (once).

## The scripts you'll actually use

All under `scripts/`. Run from the repo root.

| Script                       | What it does                                                                                                |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `./scripts/daemon_start.sh`  | `launchctl load` the plist. Daemon (`python -m agent.daemon`) runs in the background and survives reboots.  |
| `./scripts/daemon_stop.sh`   | `launchctl unload`. Daemon stops and won't come back until you start it again.                              |
| `./scripts/daemon_status.sh` | Is it alive? Shows the launchctl row, last 20 lines of `data/daemon.log`, last 10 of `daemon.stderr.log`.   |
| `./scripts/run_ui.sh`        | Streamlit UI on `http://localhost:8501` with `IBKR_CLIENT_ID=12` so it doesn't collide with the daemon.     |
| `./scripts/kill_all.sh`      | Nuke option. Kills any `agent.daemon`, `agent_oneshot`, and streamlit processes; reports stale IB sockets.  |

Three other scripts are setup-only and you'll rarely touch them after the
first run: `scripts/init_db.py`, `scripts/install_skills.sh`,
`scripts/smoke_test_data.py`.

## Typical day

```bash
# once, ever (or after a reboot if you didn't load via launchctl):
./scripts/daemon_start.sh

# every day, to watch what's happening:
./scripts/run_ui.sh
# → open http://localhost:8501 in your browser
```

That's it. The daemon ticks the agent automatically at:

- **09:35 ET** (just after open)
- **12:00 ET**
- **15:45 ET** (just before close)

on weekdays. No interaction needed. If you want a tick *right now* instead
of waiting, click **"Step the agent"** in the UI — it writes a flag file
that the daemon picks up within 5 seconds.

## What you can see

- **Live tab.** While a tick is running, this auto-refreshes every 500ms
  and streams the agent's tool calls and results as click-to-expand JSON
  blocks. When idle, shows the most recent journaled decision on top.
- **Positions tab.** Current holdings pulled live from IB.
- **NAV tab.** Net liquidation over time (plotly line chart).
- **Journal tab.** Every decision the agent has ever written, including
  the full reasoning behind it.
- **Orders / Fills tab.** Recent order submissions and fills.

The sidebar always shows Net Liq, Cash, since-inception P&L, buying power,
and the starting-NAV anchor.

## Going live (paper trading with real orders)

Two independent gates, both default-locked:

1. **`.env`:** set `IBKR_READONLY=0`. Restart any running daemon/UI after.
2. **TWS/IB Gateway:** uncheck "Read-Only API" in API settings.

Both must be off for `place_order` to send a real order. Either one on and
the agent's order attempt is refused (and journaled accordingly).

Hardcoded guardrails apply regardless and live in `tools/guardrails.py`:
S&P 100 + 6 ETFs allowlist, long-only, max 10% position, max 5% per order,
5% cash floor, daily-loss circuit breaker at −3% NAV.

## Troubleshooting

**"Is the daemon actually alive?"**
```bash
./scripts/daemon_status.sh
```
A real PID in the first column = alive. `-` = not loaded.

**"Did a tick run? Did it do anything?"**
Open the UI → Journal tab → look at the timestamp on the latest row. Or:
```bash
grep -E "Tick start|Tick done|Tick failed" data/daemon.log | tail -10
```

**"The UI says `IB not reachable`."**
Either IB Gateway/TWS isn't running, or another process has claimed
`clientId=12`. Run `./scripts/kill_all.sh` to see leftover sockets.

**"Tick failed with `clientId already in use`."**
A previous Python process didn't release the IB socket. Run
`./scripts/kill_all.sh` and look at the ESTABLISHED rows it reports. Kill
any `python` PID listed there with `kill -9 <pid>`, then
`./scripts/daemon_start.sh` again.

**"I want to start from a clean slate."**
```bash
./scripts/daemon_stop.sh
./scripts/kill_all.sh
python scripts/reset_broker.py --all     # wipes positions + journal
./scripts/daemon_start.sh
```

**"Why won't the agent buy anything?"**
Most likely: it's outside US market hours. The system prompt has a soft
"no after-hours orders" rule and Kimi honors it — outside 09:30–16:00 ET
the agent will analyze and write HOLD/NOTHING. Wait for the next scheduled
tick during market hours, or run during hours and click Step.

## Files you should know exist

- `data/trader.db` — all journal/positions/orders/fills/NAV. **Backup
  occasionally; never commit.**
- `data/langgraph.db` — LangGraph checkpoint store. Throwaway.
- `data/daemon.log` — rotating log of every tick event, ~5 MB × 3.
- `data/daemon.stdout.log` / `.stderr.log` — launchd's captures.
- `data/manual_tick.flag` — created by the UI Step button, deleted by the
  daemon as it picks up the tick.
- `.env` — your secrets. Gitignored.
- `deploy/com.you.llminvestor.plist` — launchd service definition.

## When things change

If you edit `.env`, **restart the daemon and the UI** (`daemon_stop.sh` →
`daemon_start.sh`, and re-launch `run_ui.sh`). Module-level env reads
happen at import time only.

If you edit `tools/ibkr.py`, `agent/runner.py`, or anything the daemon
imports, restart the daemon for the change to take effect. The UI
hot-reloads on file save for its own code, but it imports `tools.ibkr` so
behavior changes to that module also need a UI restart.
