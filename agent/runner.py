"""Build the DeepAgents agent: Kimi (ChatMoonshot) + SKILL.md folders +
market-data/IBKR/journal tools + SqliteSaver checkpointer."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from deepagents import create_deep_agent
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemPermission
from dotenv import load_dotenv
from langchain_moonshot import ChatMoonshot
from langgraph.checkpoint.sqlite import SqliteSaver

from agent.system_prompts import TRADER_SYSTEM
from tools.ibkr import IBKR_TOOLS
from tools.journal import JOURNAL_TOOLS
from tools.market_data import MARKET_DATA_TOOLS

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
