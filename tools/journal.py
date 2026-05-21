"""Trade-journal tools. write_decision must be called at the end of every tick.
read_recent_decisions gives the agent context for what it did last."""

import datetime as dt
import json
import sqlite3
from pathlib import Path

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "trader.db"


def _conn():
    return sqlite3.connect(DB_PATH)


@tool
def write_decision(
    summary: str,
    full_reasoning: str,
    skills_used: list[str],
    action: str,
    tickers: list[str],
    config: RunnableConfig = None,
) -> dict:
    """Write the tick's decision to the journal. Call this at the end of every
    tick, including ticks where you do nothing.

    action in {'BUY','SELL','HOLD','REBALANCE','NOTHING'}."""
    # tick_key is injected by the runtime via RunnableConfig.thread_id —
    # the LLM never sets it, so journal rows stay attributable to the
    # daemon/oneshot tick that produced them.
    tick_key = (config or {}).get("configurable", {}).get("thread_id") or "unknown"
    ts = dt.datetime.utcnow().isoformat() + "Z"
    with _conn() as con:
        cur = con.execute(
            "INSERT INTO decisions(ts, tick_key, summary, full_reasoning,"
            " skills_used, action, tickers) VALUES (?,?,?,?,?,?,?)",
            (ts, tick_key, summary, full_reasoning,
             json.dumps(skills_used), action, json.dumps(tickers)),
        )
        return {"decision_id": cur.lastrowid, "ts": ts}


@tool
def read_recent_decisions(n: int = 10) -> list[dict]:
    """Read the last n decisions from the journal."""
    with _conn() as con:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT id, ts, tick_key, summary, action, tickers FROM decisions"
            " ORDER BY id DESC LIMIT ?",
            (n,),
        ).fetchall()
    return [
        {**dict(r), "tickers": json.loads(r["tickers"] or "[]")}
        for r in rows
    ]


JOURNAL_TOOLS = [write_decision, read_recent_decisions]
