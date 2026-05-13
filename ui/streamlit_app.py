"""Streamlit UI for the paper-trading learning system.

Step button writes data/manual_tick.flag; the daemon (agent/daemon.py)
picks it up and runs the tick on its own IB connection (clientId=11).
The UI process should use IBKR_CLIENT_ID=12 — launch via scripts/run_ui.sh.

Run: ./scripts/run_ui.sh   (or  IBKR_CLIENT_ID=12 streamlit run ui/streamlit_app.py)
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from tools.ibkr import get_account_summary, get_positions

REPO_ROOT = Path(__file__).resolve().parents[1]
DB = REPO_ROOT / "data" / "trader.db"
FLAG_FILE = REPO_ROOT / "data" / "manual_tick.flag"
DAEMON_LOG = REPO_ROOT / "data" / "daemon.log"

st.set_page_config(page_title="LLM Paper Trader", layout="wide")


# ---------- data helpers ----------

def _conn():
    return sqlite3.connect(DB)


@st.cache_data(ttl=10)
def nav_history() -> pd.DataFrame:
    with _conn() as con:
        return pd.read_sql_query(
            "SELECT ts, net_liq, cash, day_pnl FROM nav_snapshot ORDER BY ts",
            con,
            parse_dates=["ts"],
        )


@st.cache_data(ttl=10)
def decisions(limit: int = 50) -> pd.DataFrame:
    with _conn() as con:
        return pd.read_sql_query(
            "SELECT id, ts, tick_key, action, summary, full_reasoning, skills_used, tickers"
            " FROM decisions ORDER BY id DESC LIMIT ?",
            con,
            params=(limit,),
            parse_dates=["ts"],
        )


@st.cache_data(ttl=10)
def orders_recent(limit: int = 50) -> pd.DataFrame:
    with _conn() as con:
        return pd.read_sql_query(
            "SELECT ts_submitted, ib_order_id, symbol, side, qty, order_type,"
            " limit_price, status FROM orders ORDER BY id DESC LIMIT ?",
            con,
            params=(limit,),
            parse_dates=["ts_submitted"],
        )


@st.cache_data(ttl=10)
def fills_recent(limit: int = 50) -> pd.DataFrame:
    with _conn() as con:
        return pd.read_sql_query(
            "SELECT ts, ib_order_id, symbol, side, qty, price, commission"
            " FROM fills ORDER BY id DESC LIMIT ?",
            con,
            params=(limit,),
            parse_dates=["ts"],
        )


def clear_caches() -> None:
    nav_history.clear()
    decisions.clear()
    orders_recent.clear()
    fills_recent.clear()


# ---------- session state ----------

# ---------- sidebar ----------

with st.sidebar:
    st.title("Paper Trader")
    st.caption(f"DB: `{DB.relative_to(Path.cwd()) if DB.is_relative_to(Path.cwd()) else DB}`")

    try:
        summary = get_account_summary.invoke({})
        st.metric("Net Liq", f"${summary['net_liq']:,.0f}")
        st.metric("Cash", f"${summary['cash']:,.0f}")
        pnl = summary["day_pnl_pct"]
        st.metric("Since-inception P&L", f"{pnl:+.2%}",
                  delta=f"{summary['net_liq'] - summary['starting_nav']:+,.0f}")
        st.caption(f"BP: ${summary['buying_power']:,.0f}")
        st.caption(f"Anchor: ${summary['starting_nav']:,.0f}")
    except Exception as e:
        st.error(f"IB not reachable: {e}")

    st.divider()
    queued = FLAG_FILE.exists()
    step_btn = st.button(
        "Step the agent",
        type="primary",
        disabled=queued,
        use_container_width=True,
    )
    if step_btn:
        FLAG_FILE.parent.mkdir(parents=True, exist_ok=True)
        FLAG_FILE.touch()
        st.toast("Manual tick queued — daemon will pick it up within ~5s.")
        st.rerun()
    if queued:
        st.caption("⏳ Manual tick queued. Waiting for daemon…")
    if st.button("Refresh data", use_container_width=True):
        clear_caches()
        st.rerun()

    st.divider()
    st.caption("Step writes `data/manual_tick.flag`. The daemon "
               "(`python -m agent.daemon`, clientId=11) runs the tick.")


# ---------- main tabs ----------

tab_live, tab_pos, tab_nav, tab_journal, tab_orders = st.tabs(
    ["Live", "Positions", "NAV", "Journal", "Orders / Fills"]
)


_LOG_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ \w+ (.*)$")
_EV_BLOB = re.compile(r"ev (\{.*\})\s*$")


def _read_log_lines(path: Path, n: int = 2000) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            chunk = min(size, 200_000)
            f.seek(size - chunk)
            data = f.read().decode("utf-8", errors="replace")
        return data.splitlines()[-n:]
    except Exception:
        return []


def _current_tick_events(lines: list[str]) -> tuple[str | None, bool, list[dict]]:
    """Find the most recent `Tick start` and return:
      (tick_key, in_progress, events)
    where events is a list of dicts with keys:
      type: 'start' | 'llm' | 'tool_call' | 'tool_result' | 'done' | 'failed'
      ts:   'HH:MM:SS'
      name: str (for tool_*)
      args/content: original JSON value (for tool_*)
    """
    start_idx = None
    tick_key = None
    for i in range(len(lines) - 1, -1, -1):
        if "Tick start" in lines[i]:
            start_idx = i
            m = re.search(r"tick_key=(\S+)", lines[i])
            if m:
                tick_key = m.group(1)
            break
    if start_idx is None:
        return None, False, []

    in_progress = True
    events: list[dict] = []
    for line in lines[start_idx:]:
        m = _LOG_LINE.match(line)
        if not m:
            continue
        ts = m.group(1)[11:]
        body = m.group(2)
        if "Tick start" in body:
            events.append({"type": "start", "ts": ts})
        elif "Tick done" in body:
            events.append({"type": "done", "ts": ts})
            in_progress = False
        elif "Tick failed" in body:
            events.append({"type": "failed", "ts": ts})
            in_progress = False
        elif "HTTP/1.1 200 OK" in body and "chat/completions" in body:
            events.append({"type": "llm", "ts": ts})
        else:
            blob = _EV_BLOB.search(body)
            if not blob:
                continue
            try:
                ev = json.loads(blob.group(1))
            except Exception:
                continue
            kind = ev.get("kind")
            if kind == "tool_call":
                events.append({"type": "tool_call", "ts": ts,
                               "name": ev.get("name"), "args": ev.get("args")})
            elif kind == "tool_result":
                events.append({"type": "tool_result", "ts": ts,
                               "name": ev.get("name"), "content": ev.get("content")})
            # ai_text is intentionally dropped — daemon truncates them to
            # 2000 chars and a chunk-per-line dump is noisy. Could be added
            # back as a concatenated paragraph between LLM turns.
    return tick_key, in_progress, events


def _render_event(ev: dict) -> None:
    t = ev["type"]
    ts = ev["ts"]
    if t == "start":
        st.markdown(f"`{ts}` 🟢 **tick started**")
    elif t == "done":
        st.markdown(f"`{ts}` ✅ **tick done**")
    elif t == "failed":
        st.markdown(f"`{ts}` ❌ **tick failed**")
    elif t == "llm":
        st.markdown(f"`{ts}` 💭 LLM response")
    elif t == "tool_call":
        name = ev.get("name", "?")
        args = ev.get("args") or {}
        try:
            args_str = json.dumps(args, indent=2, default=str)
        except Exception:
            args_str = str(args)
        with st.expander(f"`{ts}` → tool_call  **{name}**", expanded=False):
            st.code(args_str[:4000], language="json")
    elif t == "tool_result":
        name = ev.get("name", "?")
        content = ev.get("content")
        try:
            content_str = json.dumps(content, indent=2, default=str)
        except Exception:
            content_str = str(content)
        with st.expander(f"`{ts}` ← tool_result  **{name}**", expanded=False):
            st.code(content_str[:8000], language="json")


with tab_live:
    # --- top: human-readable summary of the most recent journaled decision ---
    df_decisions = decisions(1)
    if not df_decisions.empty:
        row = df_decisions.iloc[0]
        st.subheader(f"Latest decision — {row['action']}")
        st.caption(f"{row['ts']:%Y-%m-%d %H:%M}  ·  tick `{row['tick_key']}`")
        st.write(row["summary"])
        with st.expander("Full reasoning"):
            st.write(row["full_reasoning"] or "_(empty)_")
            try:
                tickers = json.loads(row["tickers"] or "[]")
                skills = json.loads(row["skills_used"] or "[]")
            except Exception:
                tickers, skills = [], []
            if tickers:
                st.caption(f"Tickers: {', '.join(tickers)}")
            if skills:
                st.caption(f"Skills consulted: {', '.join(skills)}")
    else:
        st.info("No decisions yet. Click **Step the agent** in the sidebar.")

    st.divider()

    # --- bottom: live tick trace (auto-refresh while in progress) ---
    lines = _read_log_lines(DAEMON_LOG)
    tick_key, in_progress, events = _current_tick_events(lines)
    flag_queued = FLAG_FILE.exists()

    if flag_queued and not in_progress:
        st.info("⏳ Manual tick queued — waiting for daemon (next poll within ~5s)…")
    elif in_progress and tick_key:
        st.info(f"🟢 Tick **`{tick_key}`** in progress — {len(events)} events so far")
    elif tick_key:
        st.success(f"Last tick **`{tick_key}`** — {len(events)} events")
    else:
        st.caption("No ticks yet today.")

    if events:
        st.caption("Trace")
        trace = st.container(border=True)
        with trace:
            for ev in events:
                _render_event(ev)
    else:
        st.caption(f"Daemon log empty at `{DAEMON_LOG.relative_to(REPO_ROOT)}` — is the daemon running?")

    # Auto-refresh while a tick is active so events stream in (~500 ms).
    if flag_queued or in_progress:
        time.sleep(0.5)
        st.rerun()


with tab_pos:
    st.subheader("Current positions")
    try:
        positions = get_positions.invoke({})
        if positions:
            df = pd.DataFrame(positions)
            df["mkt_value"] = (df["qty"] * df["mkt_price"]).round(2)
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            st.info("No open positions.")
    except Exception as e:
        st.error(f"IB not reachable: {e}")


with tab_nav:
    st.subheader("Net liquidation history")
    df = nav_history()
    if df.empty:
        st.info("No NAV snapshots yet. Take a tick.")
    else:
        fig = px.line(df, x="ts", y="net_liq", title=None)
        fig.update_layout(xaxis_title="", yaxis_title="Net Liq ($)", height=400)
        st.plotly_chart(fig, use_container_width=True)
        with st.expander("Raw data"):
            st.dataframe(df, use_container_width=True, hide_index=True)


with tab_journal:
    st.subheader("Decisions journal")
    df = decisions(50)
    if df.empty:
        st.info("Journal is empty.")
    else:
        for _, row in df.iterrows():
            with st.expander(
                f"[{row['ts']:%Y-%m-%d %H:%M}] {row['action']} — {row['summary'][:100]}",
                expanded=False,
            ):
                try:
                    tickers = json.loads(row["tickers"] or "[]")
                    skills = json.loads(row["skills_used"] or "[]")
                except Exception:
                    tickers, skills = [], []
                st.markdown(f"**tick_key**: `{row['tick_key']}`")
                st.markdown(f"**action**: {row['action']}")
                if tickers:
                    st.markdown(f"**tickers**: {', '.join(tickers)}")
                if skills:
                    st.markdown(f"**skills used**: {', '.join(skills)}")
                st.markdown("**summary**")
                st.write(row["summary"])
                if row["full_reasoning"]:
                    st.markdown("**full reasoning**")
                    st.write(row["full_reasoning"])


with tab_orders:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Orders")
        df = orders_recent(50)
        if df.empty:
            st.info("No orders yet.")
        else:
            st.dataframe(df, use_container_width=True, hide_index=True)
    with col2:
        st.subheader("Fills")
        df = fills_recent(50)
        if df.empty:
            st.info("No fills yet.")
        else:
            st.dataframe(df, use_container_width=True, hide_index=True)
