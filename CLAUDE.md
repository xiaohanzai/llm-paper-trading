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
tools/        # python @tool functions (market_data, ibkr, journal, guardrails)
agent/        # build_agent, system_prompts, runner, daemon, reconcile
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

## How to run (once Phase 0 is implemented — not yet)

```bash
uv sync
cp .env.example .env       # then fill in keys
./scripts/install_skills.sh   # AFTER inspecting each upstream SKILL.md
python scripts/init_db.py
python scripts/smoke_test_data.py
python scripts/agent_oneshot.py    # one tick against fake broker
```

Streamlit UI and the launchd daemon come in later phases.

## Current state (end of session 1)

**Phase 1 done against a fake in-memory broker.** Agent ticks work end-to-end:
- 5 market-data tools (`tools/market_data.py`): yfinance quote/history, FMP
  `/stable` fundamentals, Finnhub news, FRED macro. All return `{"error": ...}`
  on failure rather than raising.
- Fake broker (`tools/ibkr.py`) with full guardrail stack
  (`tools/guardrails.py`) — allowlist, position/order/cash caps, daily-loss
  circuit breaker, long-only enforcement.
- Trade journal (`tools/journal.py`) — `write_decision` + `read_recent_decisions`
  against `data/trader.db`.
- DeepAgents agent (`agent/runner.py`) wired up with **Kimi K2.6** via
  `ChatMoonshot(base_url="https://api.moonshot.ai/v1")`, system prompt from
  `agent/system_prompts.py`, `SqliteSaver` at `data/langgraph.db`,
  `FilesystemBackend(root_dir=skills/, virtual_mode=True)` chrooting the agent
  to skills/, write-deny permission.
- 9 skills indexed: 4 custom (market-data-yfinance, ibkr-paper-trading,
  position-sizing, trade-journal) + 5 external (buffett, comps-analysis,
  dcf-model, analyzing-financial-statements, creating-financial-models)
  installed via `scripts/install_skills.sh` into `skills/`. Progressive
  disclosure verified: agent reads SKILL.md bodies via `read_file` on demand.
- Broker state persists across ticks: `place_order` writes through to
  `orders`, `fills`, `positions_snapshot`, `nav_snapshot`. Module-load
  rehydrates from latest snapshots. `starting_nav` anchors at $100k.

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

### What's NOT yet built

- **Streamlit UI** (v1 §F + supplement §10). Reasoning trace is only visible
  via stdout when running `agent_oneshot.py`. Chunk E.
- **Real IBKR** (`ib_async` against TWS / IB Gateway). Currently using the
  in-memory fake broker. Chunk F. `ib_async` is in `[ibkr]` optional extra —
  `uv sync --extra ibkr` when ready. Also need `agent/reconcile.py` per
  supplement §3.
- **Daemon / launchd plist** (supplement §1). Chunk after F.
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

### To resume

Most likely next chunk (user pending): **F: real IBKR**. Requires user to have
IB Gateway running on port 7497 with API enabled + market-data acknowledgment
signed in Client Portal. Then:
- Add `agent/reconcile.py` (supplement §3) — sync DB ↔ IB at boot.
- Port `tools/ibkr.py` from fake-state to `ib_async.IB().connect(...)`.
  Tool signatures stay identical so the agent code doesn't change.
- `uv sync --extra ibkr` to pull `ib_async`.

Alternate: **E: Streamlit UI** if user wants visualization before real broker.
Skeleton in v1 §F.3 + thinking-block branch can be dropped (Kimi has no
thinking blocks).
