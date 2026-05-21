"""Translate Kimi's tick reasoning into plain Chinese for a beginner
investor. Fail-soft: any error returns None so the Telegram push still
goes out without the explainer section."""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("explainer")

_SYSTEM = """\
你是给投资小白讲解的金融翻译官。下面会给你一个 AI 投资 agent 今天 tick 的决策摘要、
完整推理、以及它的动作（BUY/SELL/HOLD）。请用大白话中文 4-6 句话告诉用户：

1. 今天做了什么（如果什么都没做就直说"今天没买没卖"）。
2. 为什么这么决定（用人话，避开金融术语；非用不可的术语就用括号一句话解释，例如
   "P/E 比"→"市盈率，简单说就是花多少块钱买 1 块钱年利润"）。
3. 接下来该关心什么——给一个具体的、可观察的信号（例如"如果 MSFT 跌到 $400
   以下就是加仓机会"或"留意下周三的 CPI 数据"）。

风格要求：
- 像一个耐心的老股民给侄女讲今天发生了什么。
- 不要 markdown，不要列表，就是几句连贯的话。
- 不要客套，不要复读决策的字面，要给出"为什么"。
- 千万不要造数据；只能用给到的事实和数字。
- 最多 6 句话。
"""


def _user_prompt(action: str, tickers: str, summary: str, full: str) -> str:
    return (
        f"action: {action}\n"
        f"tickers: {tickers}\n\n"
        f"summary:\n{summary}\n\n"
        f"full_reasoning:\n{full}"
    )


def explain(action: str, tickers: str, summary: str, full_reasoning: str) -> str | None:
    """Return a 4-6 sentence plain-Chinese explainer, or None on any failure."""
    if not os.environ.get("KIMI_API_KEY"):
        return None
    try:
        # Lazy import — avoids paying ChatMoonshot startup cost when Telegram
        # is disabled or the daemon hasn't ticked yet.
        from langchain_moonshot import ChatMoonshot
        # Default to a non-thinking model — kimi-k2.6 burns the whole
        # max_tokens budget in hidden reasoning blocks and returns empty
        # visible content for a task this simple. moonshot-v1-32k is cheap,
        # fast, and emits its answer directly.
        llm = ChatMoonshot(
            model=os.environ.get("EXPLAINER_MODEL", "moonshot-v1-32k"),
            api_key=os.environ["KIMI_API_KEY"],
            base_url="https://api.moonshot.ai/v1",
            max_tokens=600,
            temperature=0.3,
            streaming=False,
        )
        resp = llm.invoke([
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": _user_prompt(action, tickers, summary, full_reasoning)},
        ])
        text = (resp.content or "").strip()
        return text or None
    except Exception as e:
        log.warning("explainer failed: %s", e)
        return None
