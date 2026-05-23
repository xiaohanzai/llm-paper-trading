"""合并 Telegram 日报。

跑完一天所有 agent 后,把 5 个 agent 的动作 / 持仓 / 当日变化汇总成
**一条** Telegram 消息推给你。痛点是「每天看到的都一样」——所以这里把
每个 agent 的一句话 summary 都带上,变化一目了然。

Fire-and-forget:任何失败只记日志,绝不让 tick 崩。复用主仓库 .env 里的
TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID,与 tools/telegram.py 同一个 bot。
"""
from __future__ import annotations

import html
import json
import logging
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

from .account import Account
from .config import LOGS_DIR

# 复用主仓库根目录的 .env(实验在 docs/trading_experiment 下,往上三级)
load_dotenv()
_REPO_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(dotenv_path=_REPO_ROOT / ".env")

_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
_API = "https://api.telegram.org"
_MAX_LEN = 4000

log = logging.getLogger("experiment.notify")

# agent yaml 名 -> 简短显示标签
_LABELS = {
    "agent_a_baseline": "A 保守派",
    "agent_b_peg": "B 成长价值派",
    "agent_c_aggressive": "C 强制分散派",
    "agent_d_momentum": "D 追涨动量派",
    "agent_e_dividend": "E 股息派",
}

# 每个 agent 的「玩法」一句话大白话——给小白看的,避免简称记不住。
_STRATEGY = {
    "agent_a_baseline": "只在股票的盈利回报明显比国债利息高时才买,找不到便宜货就一直拿现金。这是你现在那个老 bot 的复刻,最保守。",
    "agent_b_peg": "看一只股票是不是「又便宜又能成长」(便宜程度对照它的成长速度)才买,比 A 更愿意出手。",
    "agent_c_aggressive": "只买世界顶级大公司,而且强制至少买 5 只、把大部分钱投出去,绝不长期空着现金。",
    "agent_d_momentum": "不看公司好坏,纯看最近半年到一年哪些股票涨得最猛就追哪些,每月换一批,基本满仓。",
    "agent_e_dividend": "买「分红高 + 质量好」的公司当债券替代品,边收分红边等涨。",
}


def _enabled() -> bool:
    return bool(_TOKEN and _CHAT_ID)


def _post(text: str) -> None:
    if not _enabled():
        return
    try:
        r = requests.post(
            f"{_API}/bot{_TOKEN}/sendMessage",
            json={
                "chat_id": _CHAT_ID,
                "text": text[:_MAX_LEN],
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
        if r.status_code >= 400:
            log.warning("telegram sendMessage %s: %s", r.status_code, r.text[:200])
    except Exception as e:
        log.warning("telegram post failed: %s", e)


def _read_log(agent_name: str, date: str) -> dict:
    p = LOGS_DIR / agent_name / f"{date}.json"
    if not p.exists():
        return {}
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return {}


def _action_line(log_data: dict) -> str:
    """从当天日志里压成一行大白话动作描述。"""
    accepted = log_data.get("accepted_orders") or []
    if not accepted:
        return "🟡 今天没动作"
    buys = [o["ticker"] for o in accepted if o.get("side") == "BUY"]
    sells = [o["ticker"] for o in accepted if o.get("side") == "SELL"]
    parts = []
    if buys:
        shown = "、".join(buys[:5]) + ("…" if len(buys) > 5 else "")
        parts.append(f"🟢 买入 {shown}")
    if sells:
        shown = "、".join(sells[:5]) + ("…" if len(sells) > 5 else "")
        parts.append(f"🔴 卖出 {shown}")
    return " / ".join(parts)


def _day_change(acc: Account) -> str:
    """用 nav_history 最后两条算当日盈亏(大白话)。"""
    h = acc.nav_history
    if len(h) < 2:
        return "今天是第一天,还没有盈亏可比"
    prev, cur = h[-2].nav, h[-1].nav
    if prev <= 0:
        return "—"
    pct = (cur / prev - 1) * 100
    dollars = cur - prev
    word = "赚" if dollars >= 0 else "亏"
    return f"今天{word} ${abs(dollars):,.0f}({pct:+.2f}%)"


def build_digest(date: str, agent_names: list[str]) -> str:
    blocks: list[str] = [
        f"📊 <b>实验日报 · {html.escape(date)}</b>",
        "5 个机器人各管 1 万美元,用 5 种不同思路投股票,看谁更会投。",
    ]
    for name in agent_names:
        label = _LABELS.get(name, name)
        strategy = _STRATEGY.get(name, "")
        try:
            acc = Account.load(name)
        except Exception:
            blocks.append(f"\n<b>{html.escape(label)}</b> — 账户读取失败")
            continue

        nav = acc.nav_history[-1].nav if acc.nav_history else acc.cash
        cash_pct = (acc.cash / nav * 100) if nav else 0.0
        log_data = _read_log(name, date)
        action = _action_line(log_data)
        summary = (log_data.get("summary_zh") or "").strip()
        n_pos = len(acc.positions)

        block = [f"\n━━━━━━━━\n<b>{html.escape(label)}</b>"]
        if strategy:
            block.append(f"📌 玩法:{html.escape(strategy)}")
        block.append(f"📈 今天:{html.escape(action)}")
        block.append(f"🧺 现在持有 {n_pos} 只股票,手里还有 {cash_pct:.0f}% 现金")
        block.append(f"💰 账户 ${nav:,.0f} · {html.escape(_day_change(acc))}")
        if summary:
            block.append(f"💬 它自己的话:{html.escape(summary[:200])}")
        blocks.append("\n".join(block))

    return "\n".join(blocks)


def send_daily_digest(date: str, agent_names: list[str]) -> None:
    """合并推送。无 bot 配置时静默 no-op。"""
    if not _enabled():
        log.info("telegram 未配置,跳过日报")
        return
    try:
        _post(build_digest(date, agent_names))
    except Exception as e:
        log.warning("digest 构建/发送失败: %s", e)
