# LLM Paper-Trading Learning System

A single-agent IBKR paper trader built on **DeepAgents + LangGraph** with
SKILL.md progressive disclosure. The point is *learning*, not returns — every
decision is journaled with the reasoning a beginner can follow.

## Full spec lives in `docs/`

- `docs/Building a Minimal LLM-Driven IBKR Paper Trading Learning System_ v1 Architecture and Skills Stack.pdf`
- `docs/v1_1 supplement.pdf`

Read both before making non-trivial architectural changes. This file is the
mental-model shortcut, not the spec.

## Deviations from the docs (lock-ins for this repo)

1. **LLM = Kimi (`langchain_moonshot.ChatMoonshot`), not Anthropic Sonnet.**
   The docs assume `ChatAnthropic`. We pass a `ChatMoonshot(...)` instance
   into `create_deep_agent(model=...)`. Extended-thinking blocks are
   Anthropic-only and are NOT used — streaming events are `ai_text` +
   `tool_call` + `tool_result` only. Model factory in `agent/runner.py` keeps
   room for swapping in other models later.
   - **Default model: `kimi-k2.6`** (confirmed live via
     `GET https://api.moonshot.ai/v1/models`). `kimi-k2.5` is the fallback.
     Endpoint: `base_url="https://api.moonshot.ai/v1"`, `api_key=$KIMI_API_KEY`.
   - `ChatMoonshot` is the OpenAI-compatible chat model — `bind_tools` works
     the standard LangChain way.
2. **Python 3.12** (already pinned). The supplement says `<3.13`; we ignore
   that since 3.12 works.
3. **`SqliteSaver` checkpointer is kept** at `data/langgraph.db`, with a
   fresh `thread_id` per tick. Inter-tick memory lives in the journal
   (`data/trader.db`), not in checkpointed history — see supplement §9.
4. **`xlsx` skill dropped** from the v1 list. No spreadsheet output needed.

## Folder map

```
data/         # gitignored — trader.db (journal), langgraph.db (checkpoints),
              # daemon.{log,stdout.log,stderr.log}, manual_tick.flag
skills/       # runtime SKILL.md folders the agent loads via DeepAgents
tools/        # market_data, ibkr (real ib_async), ibkr_fake (preserved), journal, guardrails
agent/        # runner (build_agent + step_once), system_prompts, reconcile, daemon
ui/           # streamlit_app.py
scripts/      # init_db, smoke_test_data, agent_oneshot, install_skills.sh,
              # run_ui.sh, daemon_{start,stop,status}.sh, kill_all.sh
vendor/       # gitignored — install_skills.sh clones source repos here
deploy/       # launchd plist (com.you.llminvestor.plist)
docs/         # the two design PDFs
```

## Skills

The agent's `skills/` folder contains SKILL.md playbooks loaded via DeepAgents'
`skills=[...]` parameter (progressive disclosure: only frontmatter loads
upfront; the model reads the body when it decides it needs the skill).

Custom (in-repo, written from supplement §13):
- `market-data-yfinance` — when/how to call yfinance/FMP/Finnhub/FRED tools
- `ibkr-paper-trading` — order placement workflow + paper-trading caveats
- `position-sizing` — fixed-fractional + Kelly, with hard caps
- `trade-journal` — schema for `write_decision` at end of every tick

External (cloned via `scripts/install_skills.sh` into `vendor/`, then copied
into `skills/`):
- `comps-analysis`, `dcf-model` (`anthropics/financial-services-plugins`,
  under `plugins/vertical-plugins/financial-analysis/skills/`)
- `analyzing-financial-statements`, `creating-financial-models`
  (`anthropics/claude-cookbooks` under `skills/custom_skills/`; each ships
  with helper Python scripts the agent can `read_file` for reference)
- `buffett` (`agi-now/buffett-skills`, with a `references/` folder for
  deep dives on moats, capital allocation, etc.)

**Inspect every external SKILL.md before adopting** — prompt-injection risk in
community skills. The install script clones but does not auto-copy.

> `~/.claude/skills/` (deep-agents-*, langchain-*, etc.) are meta-skills for
> *building* this project. They are NOT loaded into the trading agent.

## Guardrails (cannot be overridden by the LLM)

Enforced in `tools/ibkr.py` + `tools/guardrails.py`, not in the prompt:
- **Allowlist**: S&P 100 + 6 ETFs (SPY/QQQ/IWM/XLK/XLF/XLE). Orders for
  anything else are refused by the tool.
- **Long-only, no shorting, no margin, no options.**
- **Max single position 10% NAV. Max single order 5% NAV. Cash floor 5%.**
- **Daily loss circuit breaker −3% NAV** — `place_order` returns
  `{"error": "circuit breaker"}` for the rest of the day.
- **Allowlist enforcement is in code, in the tool wrapper, period.** The
  model can attempt anything; the tool refuses.

## Working with the human

- **Always debug yourself before asking for output.** If something fails on
  the user's end, reproduce it locally — run the daemon in the background
  with output redirected to `/tmp/`, kick the UI with `streamlit run ...
  --server.headless true`, `curl` endpoints, etc. Only ask the user to
  paste logs if you genuinely lack the ability to run it (e.g. they're on a
  different machine, or the bug needs a UI click you can't script).
- Long logs are a friction tax on the user. Prefer running headless and
  `grep`-ing for the symptom over copy/paste.

## Hard rules for any contributor (including future Claude sessions)

- **Never commit `.env` or anything under `data/`.** Both are in `.gitignore`.
- **Never call live IBKR.** Port 7497 (paper) only. 7496 is live — do not use.
- **Never relax guardrails through prompt tweaks.** They live in code.
- **Pin dependencies.** This is a fast-moving stack (deepagents, langgraph,
  ib_async). Re-check pins after `uv sync`.
- **Each tick is a fresh thread_id** (the `tick_key`). Don't try to keep one
  infinite thread.

## How to run

One-time setup:
```bash
uv sync --extra ibkr            # ib_async pulled by the [ibkr] extra
cp .env.example .env            # then fill in keys
./scripts/install_skills.sh     # AFTER inspecting each upstream SKILL.md
python scripts/init_db.py
python scripts/smoke_test_data.py   # market-data tools, no IB needed
```

Day-to-day (TWS / IB Gateway on 127.0.0.1:7497 paper):
```bash
./scripts/daemon_start.sh       # launchctl load — daemon survives reboots
./scripts/daemon_status.sh      # is it alive? + tail of daemon.log
./scripts/daemon_stop.sh        # launchctl unload
./scripts/run_ui.sh             # UI on :8501 (clientId=12)
./scripts/kill_all.sh           # nuke daemons + UI + show stale IB sockets
```

The daemon owns scheduled ticks (09:35 / 12:00 / 15:45 ET, weekdays) and the
manual-tick flag. The UI's "Step the agent" button writes
`data/manual_tick.flag`; the daemon picks it up within ~5s. Don't run
`agent_oneshot` while the daemon is up — both will fight for `clientId=11`
unless you override the env var.

`IBKR_READONLY=1` (default) makes `place_order` short-circuit before any IB
call — flip to `0` in `.env` AND uncheck Read-Only in TWS API settings when
you actually want orders to fire. Restart any long-lived process after
editing `.env`.

## Sister project: multi-agent experiment (`experiment/`)

A **separate** sub-project at `experiment/` (top-level, moved out of `docs/`
in session 7). It exists because the prod bot (above) only ever holds MSFT
with near-identical reasoning daily — the suspicion is the *valuation
framework* (bond-yield gate) is too conservative, not that the market has no
opportunities. So this runs **5 agents in parallel with different investment
frameworks**, framework being the only variable, to see which deploys capital
better. Design doc: `docs/trading experiment.pdf`.

**Different stack from prod — do not confuse the two:**
- **Simulated**, not IBKR. Independent JSON accounts (`experiment/accounts/`,
  gitignored), **$10k each** (`INITIAL_CASH`, chosen to match the user's real
  asset scale), yfinance close prices + 0.05% simulated slippage. **Fractional
  shares allowed** (orders take float `shares`; the prompt tells agents to size
  precisely) — this is what keeps the experiment clean at $10k, where whole
  shares would make pricey names unbuyable and portfolios lumpy. Returns/Sharpe
  are scale-invariant, so capital size doesn't bias the comparison. One IBKR
  paper account can't be split into 5 NAV-tracked sub-portfolios, so the
  experiment is a pure forward-test that never touches IB.
- **Plain `ChatMoonshot`**, not DeepAgents. Same model as prod though —
  **Kimi K2.6 for all 5 agents** (so the framework is the only variable;
  Agent A is a deliberate replica of the prod bot). No tools, no skills — the
  agent gets account + market data in the prompt and returns a `<decision>`
  JSON.
- **"Agent = config, not code":** each agent is one YAML in `experiment/agents/`
  differing only in philosophy / universe filter / position limits. Adding an
  agent = adding a YAML.

The 5 agents:

| YAML | 玩法 |
|---|---|
| `agent_a_baseline` | A 保守派 — buy only when earnings yield clears the 10Y; else hold cash. **Replica of the prod bot.** |
| `agent_b_peg` | B 成长价值派 — PEG-based ("cheap relative to growth"); more willing to act than A. |
| `agent_c_aggressive` | C 强制分散派 — top mega-caps, forced ≥5 names and ≥50% deployed; never sits in cash. |
| `agent_d_momentum` | D 追涨动量派 — pure 6m/12m price momentum, top-10 equal-weight, ~95% invested, monthly rebalance. |
| `agent_e_dividend` | E 股息派 — dividend yield > 10Y−1% AND ROE > 15%; dividends as a bond substitute. |

**Hard risk caps live in `experiment/shared/risk_guard.py`** (independent of
prod's guardrails): single position ≤20% NAV, single trade ≤20% NAV, ≥2%
cash, long-only, no leverage. Per-agent YAML limits are tightened on top via
`min()`.

How to run (from `experiment/`, use the repo venv):
```bash
cd experiment
../.venv/bin/python -m shared.init_accounts                 # one-time, seeds $10k each
../.venv/bin/python -u -m shared.tick_runner --date $(date +%F)   # one daily tick, all 5
../.venv/bin/python -m analysis.compare --since 2026-05-22 [--telegram]  # comparison report
```
Use `python -u` — output is block-buffered otherwise and looks hung.
`--agent <stem>` runs one; `--no-telegram` skips the push.

**Two launchd jobs** (both local — cloud `/schedule` can't see the gitignored
accounts data — managed together by `scripts/experiment_{start,stop,status}.sh`):
- `com.you.experiment-agents` — daily tick at 16:45 ET on trading days
  (`experiment_tick.sh`, NYSE-calendar guarded), → daily digest.
- `com.you.experiment-compare` — monthly on the 1st at 17:00
  (`experiment_compare.sh` → `analysis.compare --telegram`), → ranking digest.
  Monthly because returns/Sharpe are noise until ~3 months of data
  (`compare`'s annualized = `(1+r)^(365/days)` is absurd on few points); the
  digest shows behavior cols (cash%/positions/trades) early and ranks by
  cumulative return once ≥2 snapshots exist.

**Runtime location: `~/paper_trading`, NOT this Dropbox copy.** launchd-spawned
processes cannot exec/getcwd/read anything under `~/Library/CloudStorage/...`
(Dropbox File Provider denies background procs → `exit 126, Operation not
permitted`). `~/Documents` is a symlink INTO the same CloudStorage domain so it
doesn't escape it either. Both experiment launchd jobs therefore load from
`~/paper_trading/deploy/`, where `~/paper_trading` is a real local copy
(rsync'd working tree + `uv sync` venv + git remote `dropbox` → this CloudStorage
repo). **Experiment accounts data and logs accumulate at `~/paper_trading/...`,
NOT here.** Edit code in this Dropbox copy, commit, then sync to local with
`cd ~/paper_trading && git pull dropbox develop`. Run `analysis.compare` from
`~/paper_trading` (that's where the data lives). The
`experiment_tick.sh`/`experiment_compare.sh` scripts are self-locating
(`REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)`) so whichever copy
invokes them uses its own venv. Prod IBKR daemon is unaffected — it's a
long-running process started from an FDA-equipped Terminal that's been alive
since, so it still accesses CloudStorage fine.

After all 5 agents run, `shared/notify.py` sends **one combined Telegram
digest** (reuses prod's `TELEGRAM_BOT_TOKEN`/`CHAT_ID`) written for a beginner:
per-agent plain-Chinese 玩法 reminder + plain action + holdings + P&L + the
agent's own one-line summary. `send_compare_digest` is the monthly variant.

Experiment-specific gotchas:
- **k2.6 returns empty content** for this structured-JSON task (same root
  cause as prod gotcha #19). `llm_agent._model_chain()` falls back
  k2.6 → kimi-k2.5 → moonshot-v1-32k so no agent ever silently no-ops. On
  empty content it skips straight to the next model (no same-model retry —
  empty is behavioral, not transient, and a retry wastes minutes). The retry
  (with a harder format nudge) is only for *parse* failures.
- **Non-streaming + long k2.6 thinking = wedged SSL read.** k2.6 can think
  for minutes; a non-streaming request behind Cloudflare gets idle-dropped and
  the client's socket read blocks forever. Fix: `_build_model` sets
  `streaming=True` (tokens keep flowing) + `request_timeout` (180s, override
  `EXPERIMENT_LLM_TIMEOUT`). Without streaming a single agent hung 11+ min.
- **`max_tokens=8000`, not higher.** Bumping to 12000 did NOT fix the empty
  case (e still emptied) and only slowed the agents that succeed. 8000 is the
  measured balance.
- **Agents run in parallel** (`ThreadPoolExecutor` in `tick_runner.main`,
  `EXPERIMENT_MAX_WORKERS` default = #agents). They're independent (separate
  accounts/LLM calls, no shared mutable state), and k2.6 is I/O-bound so
  threads give real parallelism — total wall time ≈ the slowest agent, not the
  sum. Market data is **pre-warmed sequentially** (`_prewarm`) first so 5
  threads don't stampede yfinance; `get_stock_snapshot`'s `lru_cache` then
  serves them. Per-agent stdout interleaves during the parallel phase — normal.
- **5bps slippage flips an exact-cap buy over the limit** (10.00% → 10.05% >
  10%). `risk_guard._CAP_TOLERANCE` (0.5%) absorbs slippage + LLM rounding;
  hard 20% cap is unaffected.
- Day-1 NAV shows no daily P&L until there are ≥2 snapshots — expected.

## Current state (end of session 4)

**Phase 1 done. Operational.** Daemon + scheduled ticks + launchd
integration + flag-file handoff + concurrency-safe IB lock + filtered live
UI. Agent ticks run end-to-end against the real IB paper broker, with a
long-running daemon owning the IB socket:
- 5 market-data tools (`tools/market_data.py`): yfinance quote/history, FMP
  `/stable` fundamentals, Finnhub news, FRED macro. All return `{"error": ...}`
  on failure rather than raising.
- **Real IB broker (`tools/ibkr.py`)** via `ib_async` against TWS/Gateway on
  127.0.0.1:7497. Same 4 tool signatures as the old fake broker so the agent
  code didn't change. Connects lazily on first call. Account state pulled
  from IB (`NetLiquidation`, `TotalCashValue`, `BuyingPower`); reference
  prices via yfinance (no IB market-data subscription needed). Module-level
  `IB()` singleton; `util.startLoop()` enables sync use under Streamlit/REPL.
- **Fake broker preserved** at `tools/ibkr_fake.py` — swap by changing one
  import in `agent/runner.py` if you need a hermetic test.
- Guardrail stack (`tools/guardrails.py`) unchanged — allowlist, position/
  order/cash caps, daily-loss circuit breaker, long-only enforcement.
- **Two-layer order safety**: `IBKR_READONLY=1` env flag short-circuits
  `place_order` before any IB call. Independent of TWS's "Read-Only API"
  toggle. Both default to read-only; you have to flip both off to trade.
- Trade journal (`tools/journal.py`) — `write_decision` + `read_recent_decisions`
  against `data/trader.db`.
- DeepAgents agent (`agent/runner.py`) wired up with **Kimi K2.6** via
  `ChatMoonshot(base_url="https://api.moonshot.ai/v1")`, system prompt from
  `agent/system_prompts.py`, `SqliteSaver` at `data/langgraph.db`,
  `FilesystemBackend(root_dir=skills/, virtual_mode=True)` chrooting the agent
  to skills/, write-deny permission.
- **Shared tick helpers in `agent/runner.py`**: `build_tick_inputs()` returns
  `(tick_key, user_msg)` for a single tick; `step_once(agent, user_msg,
  tick_key)` is a generator yielding typed events
  (`{"kind": "ai_text"|"tool_call"|"tool_result", ...}`). Both the one-shot
  script and the Streamlit UI consume this generator — single source of truth.
- **`agent/reconcile.py`** — `reconcile_at_boot()` per supplement §3. Pulls IB
  positions + trades, compares to DB, rewrites the snapshot on mismatch, and
  writes a `RECONCILE` decision row so the journal stays honest.
- **Streamlit UI (`ui/streamlit_app.py`)**: sidebar account snapshot + "Step
  the agent" button (writes `data/manual_tick.flag`); tabs for Live trace,
  Positions, NAV chart (plotly), decisions Journal, Orders/Fills. Live tab
  polls `data/daemon.log` every 500ms while a tick is in progress, filters
  to milestones (Tick start/done/failed, LLM response, tool_call,
  tool_result), and renders each tool call/result as a click-to-expand JSON
  block. Auto-refresh stops when the tick ends.
- 9 skills indexed: 4 custom (market-data-yfinance, ibkr-paper-trading,
  position-sizing, trade-journal) + 5 external (buffett, comps-analysis,
  dcf-model, analyzing-financial-statements, creating-financial-models)
  installed via `scripts/install_skills.sh` into `skills/`. Progressive
  disclosure verified: agent reads SKILL.md bodies via `read_file` on demand.
- Broker state persists across ticks: `place_order` writes through to
  `orders`, `fills`, `positions_snapshot`, `nav_snapshot`. With the real
  broker IB is the truth for positions/cash; the DB is the journal. The
  first `nav_snapshot` row anchors `starting_nav` (typically ~$1M on a fresh
  IB paper account, vs $100k on the fake broker).

### What's been tested

- All 5 market-data tools (`scripts/smoke_test_data.py`) — real data returns.
- `scripts/init_db.py` — DDL + opening NAV seed.
- `scripts/reset_broker.py` (with and without `--all`).
- `scripts/install_skills.sh` — syntax OK; full clone+copy ran (paths
  corrected: upstream uses `dcf-model` not `dcf-valuation`, cookbook skills
  live under `skills/custom_skills/`).
- Full BUY → partial SELL → over-sell rejection → full exit cycle, with
  state persisting through fresh-process restart.
- All 6 `validate_order` rejection branches fire correctly.
- Path-traversal block (`read_file ../.env` → denied) and write-deny
  (`write_file` anywhere → denied) confirmed.
- 4 full `scripts/agent_oneshot.py` runs, agent reading multiple SKILL.md
  bodies and writing journal entries.
- `scripts/ib_smoke.py` — read-only connect + account summary + positions +
  reconcile. Passes against live IB paper account (clientId=13).
- One full Streamlit tick: agent ran Buffett filter, sized a 121-share MSFT
  LMT at $412.50, was refused by the `IBKR_READONLY=1` soft-block, and
  journaled the refusal correctly.

### What's NOT yet built

- **xlsx skill** — intentionally dropped from v1.
- **Phase 2: closed learning loop** — agent doesn't yet revisit past
  decisions against their outcomes. See "Phase 2 plan" at the bottom.

### Session 3 additions

- `agent/daemon.py` — owns the agent + IB connection (clientId=11). Loop:
  reconcile at boot → poll every 5s for scheduled ET slots or
  `data/manual_tick.flag`. Each tick goes through the same
  `build_tick_inputs` / `step_once` path as oneshot and UI. Events stream
  into `data/daemon.log` (rotating, 5MB × 3).
- `ui/streamlit_app.py` Step button writes `data/manual_tick.flag` instead
  of running ticks inline (which fought the daemon for the IB socket).
- `scripts/run_ui.sh` — wrapper that sets `IBKR_CLIENT_ID=12`.
- `deploy/com.you.llminvestor.plist` — caffeinate -i wrapper around
  `python -m agent.daemon`, `IBKR_CLIENT_ID=11`, RunAtLoad + KeepAlive,
  stdout/stderr → `data/daemon.{stdout,stderr}.log`.

### Session 4 additions

- **IB connection lock** in `tools/ibkr.py` (`_ib_lock = RLock()`).
  LangGraph's `ToolNode` dispatches the LLM's tool calls in parallel; the
  daemon's first real tick had two threads both call `_ib.connect(...)` at
  the same time, IB rejected the second with "clientId already in use", and
  the whole tick crashed. The lock now serializes both connect and tool
  I/O. All four IB tools (`get_account_summary`, `get_positions`,
  `place_order`, `cancel_order`) hold the lock for their full body.
- **Live tab rewrite.** When ticks moved to the daemon process the UI lost
  its in-process event stream. The new live tab parses `data/daemon.log`,
  finds the most recent `Tick start`, renders filtered events with
  expanders for `tool_call`/`tool_result` payloads, and auto-reruns every
  500ms while the tick is active (no rerun when idle).
- **Operational scripts** in `scripts/`:
  - `daemon_start.sh` / `daemon_stop.sh` / `daemon_status.sh` — thin
    wrappers around `launchctl load/unload/list`. `daemon_status.sh` also
    tails `data/daemon.log` and `data/daemon.stderr.log` so a single
    invocation answers "is it alive and what did it do last."
  - `kill_all.sh` — `pkill -9` for `agent.daemon`, `scripts.agent_oneshot`,
    and the streamlit UI; reports leftover ESTABLISHED sockets on :7497;
    clears `data/manual_tick.flag`. Does NOT touch the launchd plist —
    `daemon_stop.sh` for that.
- **Plist now loaded** via `daemon_start.sh`. The daemon is the canonical
  way to tick; `python -m agent.daemon` by hand is a debugging affordance.

### Session 5 additions

- **Dedicated IB asyncio loop thread.** Session 4's `_ib_lock` serialized
  Python-level access but didn't fix a deeper concurrency bug: the daemon's
  first parallel-tool tick wedged forever after the LLM dispatched 3 tool
  calls. Diagnosed via `sample 82701`: the journal call returned in ms,
  both IB calls (`get_account_summary`, `get_positions`) hung indefinitely
  with the daemon process at <2s CPU time over 17 hours. Root cause:
  `ib_async`'s sync wrappers call `loop.run_until_complete()` on whichever
  thread invokes them; the IB socket reader is registered on the thread
  that first called `connect()`; subsequent calls from a *different*
  worker thread (LangGraph's ToolNode dispatches in parallel) send the
  request but the response is delivered to a loop that isn't running →
  hang. **Fix**: `tools/ibkr.py` now starts a single `_ib_loop` running on
  a dedicated `_ib_thread`. All four IB tools call `_run_on_ib(coro,
  timeout=...)` which uses `asyncio.run_coroutine_threadsafe`. Sync
  ib_async helpers replaced with the async equivalents (`connectAsync`,
  `accountSummaryAsync`, `reqPositionsAsync`, `qualifyContractsAsync`).
  Each tool wrapper catches exceptions and returns `{"error": ...}` so a
  future hang surfaces as a tool error rather than wedging the daemon.
  `_ib_lock` kept (still useful for higher-level "don't let two ticks
  race") but it's no longer load-bearing for the parallel-dispatch case.
- **`IBKR_CALL_TIMEOUT` env var** (default 60s) caps how long any single
  IB call can block before `Future.result()` raises `TimeoutError` and
  the tool returns an error.
- **Per-tick budget in the daemon** (`TICK_TIMEOUT_SECONDS = 600`) checked
  between events in `_run_tick`. Belt-and-suspenders behind the per-call
  timeout — if anything else hangs the loop will at least bail after 10
  minutes instead of the daemon needing a manual restart.
- **`agent/reconcile.py` migrated** to use `_run_on_ib(_ensure_connected_async())`
  and the async helpers — boot reconciliation now goes through the same
  loop-thread path as everything else.
- **Verified**: parallel test (4 IB calls from a `ThreadPoolExecutor`)
  returns immediately; full daemon tick (`20260514-1648-3b14e7`) ran
  end-to-end in ~49s, with the 3 parallel tool calls all completing
  inside 40ms.

### Session 6 additions

- **First real fill landed.** 2026-05-14 MSFT BUY 122 @ LMT 409.5
  filled at 407.79 (~$209 inside the limit). Journal, `orders`,
  `fills`, `positions_snapshot`, and `nav_snapshot` all consistent;
  verified against TWS.
- **`tick_key` injection bug fixed** (`tools/journal.py`). Pre-fix the
  LLM was passing `tick_key="oneshot"` literal in `write_decision` args
  because the tool's default was `"oneshot"` and recent journal rows
  it saw via `read_recent_decisions` reinforced the pattern. Result:
  *every* daemon-scheduled tick's journal row was mis-attributed to
  oneshot, breaking decision→tick traceability. Fix: removed `tick_key`
  from the LLM-facing signature, added `config: RunnableConfig = None`
  (auto-hidden from the schema), read from `config["configurable"]["thread_id"]`.
  `step_once` already sets `thread_id=tick_key`, so the runtime carries
  the right value through. Future journal rows attribute correctly.
- **IB `reqPnL` for true intraday P&L** (`tools/ibkr.py`). The old
  `day_pnl_pct` was `(net_liq - starting_nav)/starting_nav` —
  since-inception, useless for the −3% daily-loss circuit breaker
  because once you're up 5% lifetime the breaker would never fire even
  if you lost 4% in one day. Now subscribed once per connect to
  IB's account-level PnL stream (`_pnl: PnL`); `_daily_pnl_pct(net_liq)`
  reads `dailyPnL/net_liq`. `get_account_summary` returns both
  `day_pnl_pct` (true daily) and `inception_pnl_pct` (context). Circuit
  breaker now uses the right number. `_PNL_INIT_WAIT` (default 2s) gives
  the first-tick caller time to see a real value instead of NaN.
- **`BRK.B` no longer floods the log with yfinance errors.** yfinance
  uses dash-form class-share tickers (`BRK-B`), not the IB dot-form.
  New helper `yf_symbol()` in `tools/market_data.py` translates at the
  boundary; used by `get_quote`, `get_history`, and `tools/ibkr.py:_last_price`.
  Symbol returned to the agent stays in IB form.
- **Telegram push notifier** (`tools/telegram.py`). After every
  scheduled / manual / failed tick, posts a message to a Telegram bot
  with action+tickers, account snapshot (NAV/cash/day PnL), 1-line
  summary, plain-Chinese explainer, and (room-permitting) the full
  reasoning. Wired into `agent/daemon.py:_run_tick` on both success and
  failure paths. Fire-and-forget: any failure inside the notifier is
  logged but never propagates. Disabled when `TELEGRAM_BOT_TOKEN` or
  `TELEGRAM_CHAT_ID` env vars are empty.
- **Plain-Chinese explainer layer** (`tools/explainer.py`). Uses
  `moonshot-v1-32k` (NOT `kimi-k2.6` — see gotcha #19) to translate the
  full reasoning into 4-6 sentences a beginner investor can follow,
  with a "what to watch next" line. One extra ~$0.001 LLM call per
  tick. Returns `None` on any failure → Telegram message goes out
  without the explainer section rather than not at all.
- **Streamlit as a launchd service.** `deploy/com.you.llminvestor-ui.plist`
  + `scripts/ui_{start,stop,status}.sh` mirror the daemon's plist
  pattern. Auto-starts at login, KeepAlive resurrects on crash, logs to
  `data/ui.{stdout,stderr}.log`. Headless mode on `127.0.0.1:8501`.
  Needed `PYTHONPATH` in the plist's `EnvironmentVariables` — see
  gotcha #20.
- **Tailscale Funnel** exposes `127.0.0.1:8501` to an `https://xxx.ts.net`
  URL accessible from the user's iPhone. Setup is one-time:
  `tailscale serve --bg --https=443 http://localhost:8501` +
  `tailscale funnel 443 on`. Config persists in `tailscaled`, not a
  foreground process.

### Known gotchas / non-obvious decisions

1. **`kimi-k2.6` rejects any temperature != 1.** `build_model` only passes
   `temperature` if non-None; default-omitted lets the model use its built-in
   1.0. Same applies to `kimi-k2.5`. Older `moonshot-v1-*` models accept any
   temperature.
2. **`SqliteSaver.from_conn_string` is a context manager**, not a factory.
   `agent/runner.py` uses `sqlite3.connect(...)` + `SqliteSaver(conn)` directly
   to keep the connection alive past function return.
3. **FMP free tier returns 402 for some symbols** (BRK.B, VOO, etc.). Tools
   swallow this into `{"error": ...}` rather than raising, so one bad symbol
   doesn't kill the whole tick.
4. **yfinance `fast_info` uses camelCase keys** (`lastPrice`,
   `previousClose`), not snake_case. The snake_case versions are only
   attribute-accessible, not dict-key-accessible.
5. **The "no after-hours orders" rule lives in the system prompt, not in the
   tool.** Kimi follows it strictly. To exercise BUYs in mid-evening testing,
   either run during market hours or tighten the rule into `place_order`.
   Decision deferred — currently soft so we can test outside hours.
6. **`reset_broker` (without `--all`) preserves the `decisions` journal.**
   Pedagogically useful, but the agent may see decision rows referencing
   positions that no longer exist after a partial reset. The agent correctly
   trusts `get_positions` over the journal narrative. Use `--all` for a
   fully clean slate.
7. **DeepAgents version pins from the supplement were stale.** Current pins
   are `deepagents>=0.5.8`, `langchain>=1.2`, `langgraph>=0.6`. The
   supplement's `langchain>=0.3,<0.4` would conflict.
8. **The skills repo paths in the original PDF were partly wrong** — see
   `scripts/install_skills.sh` for the correct upstream subpaths.
9. **`IBKR_READONLY` is read at module import time** (`tools/ibkr.py` calls
   `load_dotenv()` once). After editing `.env` you must restart any
   long-lived process (Streamlit, REPL). Toggling Read-Only in TWS does NOT
   affect the env flag — they're independent layers.
10. **`util.startLoop()` is gone** as of session 5 — `tools/ibkr.py` no
    longer monkey-patches the asyncio loop. All IB I/O now runs on its
    own dedicated thread/loop (see Session 5 additions). If you ever see
    `RuntimeError: This event loop is already running` from ib_async, it
    means something is calling sync ib_async methods directly instead of
    going through `_run_on_ib(...)`.
11. **`starting_nav` carries over between brokers.** The fake broker seeds a
    $100k row; switching to real IB without `scripts/reset_broker.py --all`
    leaves the $100k anchor, so day_pnl_pct on the $1M IB account would
    immediately show ~+900%. Always reset when switching brokers.
12. **Reference prices come from yfinance even on the real broker.** Avoids
    coupling to IB market-data subscriptions and keeps prices consistent
    between fake and real. If IB-side quotes are ever needed, add a
    `reqMktData` path — for now yfinance is enough.
13. **UI is now log-poll based, not stream-based.** Ticks live in the
    daemon process; Streamlit can't subscribe to the agent stream
    cross-process. The Live tab parses `data/daemon.log` and re-runs every
    500ms while a tick is active. Sub-500ms is possible but Streamlit
    rerun-during-rerun gets clobbered by user interaction (Step button,
    tab switch). 500ms feels live enough.
14. **clientId convention is now enforced per-launcher**:
    daemon=11 (forced in `agent/daemon.py` *before* importing `tools.ibkr`,
    plus the launchd plist sets it via `EnvironmentVariables`),
    UI=12 (set by `scripts/run_ui.sh`),
    REPL/oneshot=13 (`.env.example` default). Plain
    `streamlit run ui/streamlit_app.py` will pick up 13 from `.env` and
    fight the oneshot script — always launch the UI via the script.
15. **Daemon manual-tick contract**: the daemon `unlink()`s the flag
    *before* running the tick, so a crash mid-tick doesn't loop forever.
    Trade-off: if the daemon dies between unlink and tick-start, the click
    is lost — re-click the UI button.
16. **`tools/ibkr.py` import has side effects** — at module load it spins
    up `_ib_thread` (a daemon thread running `_ib_loop.run_forever()`).
    The thread is harmless if you never call an IB tool, but it does mean
    importing `tools.ibkr` is not free and not lazy. The `IBKR_CLIENT_ID`
    env var is still read at import time, so anything that wants to
    override it (e.g. `agent/daemon.py`) must `os.environ[...] = ...`
    *before* importing `tools.ibkr`.
17. **Orphan Python procs hold clientId 11.** A `kill -9` mid-tick (or a
    terminal that goes away while the daemon is foregrounded) can leave a
    Python child still holding the IB socket. The next launchctl-spawned
    daemon then can't grab clientId 11. `./scripts/kill_all.sh` reports
    ESTABLISHED sockets on :7497 — if a row mentions `python`, kill that
    pid manually.
18. **LangGraph tools run in parallel by default — and on worker threads,
    not the main thread.** Any new tool that touches shared state must be
    thread-safe. For pure-Python state, an RLock is enough; for anything
    that owns an asyncio loop or a long-lived socket (like `ib_async`),
    a lock is NOT enough — you also need loop affinity, because the
    response-delivery thread must be the thread running the loop.
    `tools/ibkr.py` solves this with a dedicated loop thread + 
    `asyncio.run_coroutine_threadsafe`. `tools/journal.py` and
    `tools/market_data.py` need neither because each call opens its own
    `sqlite3.connect(...)` / HTTP session.
19. **`kimi-k2.6` burns its whole `max_tokens` budget in hidden reasoning
    blocks for simple translation tasks** and returns empty visible
    content (`finish_reason=length`, `content=""`). Discovered when the
    explainer kept returning None. For one-shot translation / summary
    use `moonshot-v1-32k` (or any `moonshot-v1-*` model — they're not
    thinking-mode models and emit answers directly). Override via
    `EXPLAINER_MODEL` env var if needed.
20. **launchd-spawned `streamlit` doesn't have CWD on `sys.path`** the
    way a terminal-launched one does, even with `WorkingDirectory` set
    in the plist. `from tools.ibkr import ...` raises
    `ModuleNotFoundError: No module named 'tools'`. Fix: set
    `PYTHONPATH=/...repo root...` in the plist's `EnvironmentVariables`.
    `scripts/run_ui.sh` doesn't need this because something in the
    interactive shell environment adds CWD implicitly.
21. **`tailscale serve` / `tailscale funnel` are configuration commands,
    not foreground processes.** They write to the system `tailscaled`
    daemon and return immediately; Ctrl-C is fine, config persists
    across reboot. Check with `tailscale serve status` /
    `tailscale funnel status`. Funnel makes the URL **public-internet**
    reachable (just not discoverable); for tailnet-only access, skip
    `tailscale funnel ... on`.
22. **`scripts/kill_all.sh` cannot kill the UI now that it's a launchd
    service.** `pkill` kills the process, launchd resurrects it within
    seconds. To actually stop Streamlit run `scripts/ui_stop.sh` first
    (which `launchctl unload`s the plist). Same pattern as the trading
    daemon since session 3.
23. **Streamlit `--server.address=127.0.0.1`** in the UI plist binds
    loopback only. The Tailscale Funnel terminates HTTPS on the Mac
    and proxies to `localhost:8501`, so external reach goes through
    Tailscale's auth, not Streamlit's (which has none). Do NOT change
    this to `0.0.0.0` unless you also add auth.
24. **Telegram bot won't message you unless you `/start` it first.**
    `getUpdates` returns empty until then. Easy to miss: token is valid,
    chat_id is correct, code is correct, you just never tapped Start in
    Telegram.

## Phase 2 plan — closed learning loop

Phase 1 (operational + observable) is done. Phase 2 makes the agent
*learn* from its own decisions instead of just emitting them. The
mandate has always been pedagogical, but right now `write_decision` is
fire-and-forget: the agent never sees how its theses played out.

**Goal**: weekly (or on-demand) "review tick" that reads recent
decisions + their realized outcomes and produces a structured
"what I got right / what I got wrong / how my thinking should change"
journal entry. This makes the system actually a learning system, not
just a journaled trading system.

Concrete subtasks (rough order):

1. **decisions ↔ outcomes link** — schema change. For each decision
   that resulted in an order, store the `ib_order_id` on the decision
   row (or a join table). For HOLD decisions, no link needed but
   record the position snapshot at that ts.
2. **Outcome materializer** — script / scheduled tick that, for each
   past decision older than N days, computes: realized P&L if the
   position was closed, current unrealized P&L if held, whether the
   stated invalidation condition fired, whether the price target was
   hit.
3. **`review_decisions` tool** — exposes outcomes to the agent so a
   review-tick can read "your last 10 decisions and how they did."
4. **Weekly review tick** — new schedule slot (e.g. Friday 16:00 ET)
   that uses a different system prompt: read recent decisions +
   outcomes, identify patterns, write a journal entry tagged
   `action=REVIEW`. Telegram push will surface this as a weekly digest.
5. **(Optional) review-tick UI tab** — chronological view of
   `REVIEW`-action decisions for skim-reading.

Out of scope for Phase 2 (defer):

- Stop-loss / take-profit automation (Phase 3: risk during holding).
- Sector exposure tracking + diversification rules (Phase 3).
- Universe expansion / screener (Phase 4).
- True backtest harness over historical data (Phase 4+).
- Cost/cache optimizations from supplement §4 (still <$0.20/tick,
  not urgent).

Phase 2 is small in code but high-leverage for the project's stated
purpose. Start with subtask 1 (schema) because everything else
depends on it.
