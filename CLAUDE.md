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

- **First real fill captured in the journal.** Through session 5 the
  daemon ticks cleanly end-to-end but no orders have actually filled —
  the early hang (now fixed) blocked session 4's after-hours testing,
  and the soft "no after-hours" rule keeps Kimi conservative outside
  regular hours. Should resolve on the first scheduled tick during
  regular hours (09:35 ET weekday) with `IBKR_READONLY=0` and TWS
  Read-Only API unchecked (both already configured).
- **xlsx skill** — intentionally dropped from v1.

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

### To resume — next session

- **Capture the first real fill.** First scheduled tick during regular
  hours (09:35 ET) with `IBKR_READONLY=0` should produce an actual order in
  the `orders` table and a corresponding `fills` row. Confirm via the UI
  Orders/Fills tab and in TWS itself.
- **Sleep prevention (§1.3):** install Amphetamine or use clamshell mode —
  `caffeinate -i` keeps the system idle-awake but won't fight display sleep
  on a closed lid alone.
- Use IB's `reqPnL` for true intraday day-PnL instead of since-inception.
- Cost/cache improvements (supplement §4) — not urgent at ~$0.10/tick.
