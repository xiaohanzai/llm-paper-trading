"""Build the DeepAgents agent: Kimi (ChatMoonshot) + SKILL.md folders +
market-data/IBKR/journal tools + SqliteSaver checkpointer.

Also exposes `step_once(agent, user_msg, tick_key)` — a generator that yields
typed events ({"kind": "ai_text"|"tool_call"|"tool_result", ...}) so the
one-shot script and the Streamlit UI share the same stream-handling logic.
"""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

from deepagents import create_deep_agent
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemPermission
from dotenv import load_dotenv
from langchain_moonshot import ChatMoonshot
from langgraph.checkpoint.sqlite import SqliteSaver

from agent.system_prompts import TRADER_SYSTEM, make_tick_prompt
from tools.ibkr import IBKR_TOOLS
from tools.journal import JOURNAL_TOOLS
from tools.market_data import MARKET_DATA_TOOLS

ET = ZoneInfo("America/New_York")

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
LANGGRAPH_DB = REPO_ROOT / "data" / "langgraph.db"


def build_model(model: str = "kimi-k2.6", temperature: float | None = None):
    # kimi-k2.6 / k2.5 only accept temperature=1 (their default). Older
    # moonshot-v1-* models accept any value.
    kwargs: dict = {
        "model": model,
        "api_key": os.environ["KIMI_API_KEY"],
        "base_url": "https://api.moonshot.ai/v1",
        "max_tokens": 4096,
        "streaming": True,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    return ChatMoonshot(**kwargs)


def build_agent(model: str = "kimi-k2.6", with_checkpointer: bool = True):
    LANGGRAPH_DB.parent.mkdir(parents=True, exist_ok=True)
    tools = [*MARKET_DATA_TOOLS, *IBKR_TOOLS, *JOURNAL_TOOLS]

    checkpointer = None
    if with_checkpointer:
        conn = sqlite3.connect(str(LANGGRAPH_DB), check_same_thread=False)
        checkpointer = SqliteSaver(conn)

    # Chroot the agent's filesystem to skills/. virtual_mode=True blocks
    # path traversal (.., ~, absolute paths) so .env and data/ stay off-limits.
    backend = FilesystemBackend(root_dir=str(SKILLS_DIR), virtual_mode=True)

    agent = create_deep_agent(
        model=build_model(model),
        tools=tools,
        system_prompt=TRADER_SYSTEM,
        backend=backend,
        skills=["/"],
        permissions=[FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")],
        checkpointer=checkpointer,
    )
    return agent


def market_session(now_et: dt.datetime) -> str:
    if now_et.weekday() >= 5:
        return "closed"
    hm = now_et.hour * 60 + now_et.minute
    if hm < 4 * 60:
        return "closed"
    if hm < 9 * 60 + 30:
        return "pre"
    if hm < 16 * 60:
        return "regular"
    if hm < 20 * 60:
        return "post"
    return "closed"


def build_tick_inputs(now_et: dt.datetime | None = None) -> tuple[str, str]:
    """Return (tick_key, user_msg) for one tick."""
    now_et = now_et or dt.datetime.now(ET)
    session = market_session(now_et)
    last_td = (now_et.date() - dt.timedelta(days=1)).isoformat()
    user_msg = make_tick_prompt(now_et.strftime("%Y-%m-%d %H:%M %Z"), session, last_td)
    tick_key = now_et.strftime("%Y%m%d-%H%M") + "-" + uuid.uuid4().hex[:6]
    return tick_key, user_msg


def step_once(agent, user_msg: str, tick_key: str) -> Iterator[dict]:
    """Stream a single tick. Yields events:
      {"kind": "ai_text", "content": str}        # streamed text chunk
      {"kind": "tool_call", "name": str, "args": dict}
      {"kind": "tool_result", "name": str, "content": Any}
    """
    config = {"configurable": {"thread_id": tick_key}}
    for mode, payload in agent.stream(
        {"messages": [{"role": "user", "content": user_msg}]},
        stream_mode=["updates", "messages"],
        config=config,
    ):
        if mode == "messages":
            msg, _meta = payload
            if msg.type == "AIMessageChunk" and msg.content:
                # Kimi returns plain strings; defensive list-handling kept
                # so a future model that emits content blocks still works.
                if isinstance(msg.content, list):
                    for block in msg.content:
                        text = block.get("text", "") if isinstance(block, dict) else ""
                        if text:
                            yield {"kind": "ai_text", "content": text}
                else:
                    yield {"kind": "ai_text", "content": msg.content}
        elif mode == "updates":
            for _node, state in payload.items():
                if not isinstance(state, dict):
                    continue
                for m in state.get("messages", []) or []:
                    if getattr(m, "type", None) == "ai":
                        for tc in getattr(m, "tool_calls", []) or []:
                            yield {
                                "kind": "tool_call",
                                "name": tc.get("name"),
                                "args": tc.get("args"),
                            }
                    elif getattr(m, "type", None) == "tool":
                        yield {
                            "kind": "tool_result",
                            "name": m.name,
                            "content": m.content,
                        }
