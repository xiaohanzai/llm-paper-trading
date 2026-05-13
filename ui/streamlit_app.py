"""Streamlit UI for the paper-trading learning system.

Dev-mode shortcut (current): clicking "Step the agent" runs a tick inline
in the Streamlit process. Per supplement §10 the final design is daemon-
owned: UI writes data/manual_tick.flag and the daemon picks it up. We'll
switch when the daemon lands. Until then, do NOT run agent_oneshot and
this UI concurrently — both would use the same IBKR clientId.

Run: .venv/bin/streamlit run ui/streamlit_app.py
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from agent.runner import build_agent, build_tick_inputs, step_once
from tools.ibkr import get_account_summary, get_positions

DB = Path(__file__).resolve().parents[1] / "data" / "trader.db"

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

if "blocks" not in st.session_state:
    # Compacted view of a tick. Each block is one of:
    #   {"type": "text", "content": str}            # accumulated AI prose
    #   {"type": "tool_call", "name": str, "args": dict}
    #   {"type": "tool_result", "name": str, "content": Any}
    st.session_state.blocks = []
if "tick_key" not in st.session_state:
    st.session_state.tick_key = None
if "running" not in st.session_state:
    st.session_state.running = False
if "agent" not in st.session_state:
    st.session_state.agent = None


def _get_agent():
    if st.session_state.agent is None:
        st.session_state.agent = build_agent()
    return st.session_state.agent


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
    step_btn = st.button("Step the agent", type="primary",
                         disabled=st.session_state.running, use_container_width=True)
    if st.button("Refresh data", use_container_width=True):
        clear_caches()
        st.rerun()

    st.divider()
    st.caption("Dev mode: tick runs inline. When the daemon lands, this "
               "button will write `data/manual_tick.flag` instead.")


# ---------- main tabs ----------

tab_live, tab_pos, tab_nav, tab_journal, tab_orders = st.tabs(
    ["Live", "Positions", "NAV", "Journal", "Orders / Fills"]
)


def _render_block(target, block: dict) -> None:
    """Render one finalized block into `target` (a container or st)."""
    t = block["type"]
    if t == "text":
        target.markdown(block["content"])
    elif t == "tool_call":
        args = block.get("args") or {}
        try:
            rendered = json.dumps(args, indent=2, default=str)
        except Exception:
            rendered = str(args)
        with target.expander(f"→ tool_call  `{block['name']}`", expanded=False):
            st.code(rendered[:2000], language="json")
    elif t == "tool_result":
        content = block.get("content")
        try:
            rendered = json.dumps(content, indent=2, default=str)
        except Exception:
            rendered = str(content)
        with target.expander(f"← tool_result  `{block['name']}`", expanded=False):
            st.code(rendered[:4000], language="json")


def _block_summary(blocks: list[dict]) -> str:
    counts: dict[str, int] = {}
    for b in blocks:
        if b["type"] == "tool_call":
            counts[b["name"]] = counts.get(b["name"], 0) + 1
    if not counts:
        return "no tool calls"
    parts = [f"{n}× `{name}`" for name, n in sorted(counts.items(), key=lambda x: -x[1])]
    return " · ".join(parts)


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

    # --- bottom: raw trace ---
    header = st.empty()
    trace = st.container(border=True)

    # Replay finalized blocks first (so reruns don't blank the trace).
    for b in st.session_state.blocks:
        _render_block(trace, b)

    if st.session_state.tick_key:
        header.caption(
            f"Trace · tick `{st.session_state.tick_key}` · "
            f"{_block_summary(st.session_state.blocks)}"
        )
    else:
        header.caption("Trace")

    if step_btn and not st.session_state.running:
        st.session_state.running = True
        st.session_state.blocks = []
        agent = _get_agent()
        tick_key, user_msg = build_tick_inputs()
        st.session_state.tick_key = tick_key
        trace.info(f"Tick {tick_key} starting…")

        text_buf = ""
        text_ph = trace.empty()  # placeholder for the currently-streaming text block
        try:
            for ev in step_once(agent, user_msg, tick_key):
                kind = ev["kind"]
                if kind == "ai_text":
                    text_buf += ev["content"]
                    text_ph.markdown(text_buf)
                else:
                    # Flush the in-progress text block into session state,
                    # then render the tool event and open a fresh text placeholder.
                    if text_buf:
                        st.session_state.blocks.append({"type": "text", "content": text_buf})
                        text_buf = ""
                    block = {"type": kind, "name": ev["name"]}
                    if kind == "tool_call":
                        block["args"] = ev.get("args")
                    else:
                        block["content"] = ev.get("content")
                    st.session_state.blocks.append(block)
                    _render_block(trace, block)
                    text_ph = trace.empty()
            # End of stream: persist any trailing text block.
            if text_buf:
                st.session_state.blocks.append({"type": "text", "content": text_buf})
            trace.success("Tick complete.")
        except Exception as e:
            trace.error(f"Tick failed: {e}")
        finally:
            st.session_state.running = False
            clear_caches()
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
