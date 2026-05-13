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
data/         # gitignored — trader.db (journal) + langgraph.db (checkpoints)
skills/       # runtime SKILL.md folders the agent loads via DeepAgents
tools/        # market_data, ibkr (real ib_async), ibkr_fake (preserved), journal, guardrails
agent/        # runner (build_agent + step_once), system_prompts, reconcile, daemon (TODO)
ui/           # streamlit_app.py
scripts/      # init_db, smoke_test_data, agent_oneshot, install_skills.sh
vendor/       # gitignored — install_skills.sh clones source repos here
deploy/       # launchd plist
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

## Hard rules for any contributor (including future Claude sessions)

- **Never commit `.env` or anything under `data/`.** Both are in `.gitignore`.
- **Never call live IBKR.** Port 7497 (paper) only. 7496 is live — do not use.
- **Never relax guardrails through prompt tweaks.** They live in code.
- **Pin dependencies.** This is a fast-moving stack (deepagents, langgraph,
  ib_async). Re-check pins after `uv sync`.
- **Each tick is a fresh thread_id** (the `tick_key`). Don't try to keep one
  infinite thread.

## How to run

```bash
uv sync --extra ibkr           # ib_async pulled by the [ibkr] extra
cp .env.example .env           # then fill in keys
./scripts/install_skills.sh    # AFTER inspecting each upstream SKILL.md
python scripts/init_db.py
python scripts/smoke_test_data.py        # market-data tools, no IB needed
# --- below requires TWS or IB Gateway running on 127.0.0.1:7497 (paper) ---
python -m scripts.ib_smoke               # read-only IB sanity check
python -m scripts.agent_oneshot          # one tick, stdout trace
streamlit run ui/streamlit_app.py        # UI on http://localhost:8501
```

`IBKR_READONLY=1` (default) makes `place_order` short-circuit before any IB
call — flip to `0` in `.env` AND uncheck Read-Only in TWS API settings when
you actually want orders to fire. Restart any long-lived process after
editing `.env`.

Launchd daemon comes in a later phase. Streamlit UI + real IBKR are wired up
as of session 2 — run `streamlit run ui/streamlit_app.py` after `uv sync
--extra ibkr` and you'll have everything except scheduled ticks.

## Current state (end of session 2)

**Phase 1 done. Chunks E (Streamlit UI) and F (real IBKR) done.** Agent ticks
run end-to-end against the real IB paper broker, with a live UI:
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
  the agent" button; tabs for Live trace, Positions, NAV chart (plotly),
  decisions Journal, Orders/Fills. Live trace buffers `ai_text` chunks into
  one streaming markdown block (per-token rendering would put each word on
  its own line) and collapses tool calls/results into expanders. The "Latest
  decision" panel above the trace pulls from the journal so the human-readable
  verdict is always on top.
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

- **Daemon / launchd plist** (supplement §1). The "scheduled tick" loop.
  Until this exists the UI's "Step the agent" runs ticks inline; once it
  exists, the UI should switch to writing `data/manual_tick.flag` per §10
  so daemon + UI don't fight over the IB socket / SqliteSaver.
- **xlsx skill** — intentionally dropped from v1.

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
10. **`util.startLoop()` at module load** in `tools/ibkr.py` patches the
    asyncio loop with `nest_asyncio` so `ib_async`'s sync wrappers work
    inside Streamlit (which already has a running loop). Without it,
    `_ib.connect()` raises `RuntimeError: This event loop is already running`.
11. **`starting_nav` carries over between brokers.** The fake broker seeds a
    $100k row; switching to real IB without `scripts/reset_broker.py --all`
    leaves the $100k anchor, so day_pnl_pct on the $1M IB account would
    immediately show ~+900%. Always reset when switching brokers.
12. **Reference prices come from yfinance even on the real broker.** Avoids
    coupling to IB market-data subscriptions and keeps prices consistent
    between fake and real. If IB-side quotes are ever needed, add a
    `reqMktData` path — for now yfinance is enough.
13. **Streamlit text-streaming gotcha.** Calling `st.markdown(chunk)` per
    token puts each chunk on its own line. The UI keeps a single `st.empty()`
    placeholder per AI turn and writes the *growing* buffer via
    `placeholder.markdown(text_buf)` so chunks compose into one paragraph.
    Tool events flush the buffer and open a fresh placeholder.
14. **UI and `agent_oneshot.py` both use clientId=13** by default. Don't run
    them concurrently — IB will drop one connection. Once the daemon exists
    (daemon=11, UI=12, REPL=13) this collision goes away.

### To resume — next session

**Daemon + launchd plist** (supplement §1). The remaining v1 piece:
- `agent/daemon.py` — long-running process that owns `build_agent()` and the
  IB connection (`clientId=11`). Checks the clock against
  `TICK_MINUTES = [(9,35), (12,0), (15,45)]` ET, runs `step_once` at each.
  Also polls `data/manual_tick.flag` so the UI's Step button works via the
  flag-file pattern from §10 instead of running inline.
- Switch `ui/streamlit_app.py`'s Step button from inline-run to
  `Path("data/manual_tick.flag").touch()`. Set UI's `IBKR_CLIENT_ID=12` so
  it can keep its own read-only connection for quotes/positions display
  without fighting the daemon.
- `deploy/com.you.llminvestor.plist` — launchd plist with `caffeinate -i`
  per supplement §1.2. Defer until the daemon loop is proven by hand first.
- Sleep prevention (§1.3): user has to install Amphetamine or use clamshell
  mode; not something we can automate.

Optional polish after that:
- Use IB's `reqPnL` for true intraday day-PnL instead of since-inception.
- Cost/cache improvements (supplement §4) — not urgent at ~$0.10/tick.
