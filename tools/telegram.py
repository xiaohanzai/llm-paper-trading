"""Telegram push notifier. Fire-and-forget — never raises, so a Telegram
outage can't crash a tick.

Env (in .env):
  TELEGRAM_BOT_TOKEN=...      # from @BotFather
  TELEGRAM_CHAT_ID=...        # your numeric chat_id (see README)
"""

from __future__ import annotations

import html
import logging
import os
import sqlite3
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "trader.db"
_API = "https://api.telegram.org"
_MAX_LEN = 4000  # Telegram hard cap is 4096; leave a safety margin

log = logging.getLogger("telegram")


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


def _latest_decision(tick_key: str) -> dict | None:
    try:
        with sqlite3.connect(_DB_PATH) as con:
            con.row_factory = sqlite3.Row
            row = con.execute(
                "SELECT action, tickers, summary, full_reasoning, skills_used"
                " FROM decisions WHERE tick_key=? ORDER BY id DESC LIMIT 1",
                (tick_key,),
            ).fetchone()
            return dict(row) if row else None
    except Exception as e:
        log.warning("journal read failed: %s", e)
        return None


def _account_snapshot() -> dict | None:
    """Pull a fresh account summary so the push reflects post-tick state."""
    try:
        from tools.ibkr import get_account_summary
        out = get_account_summary.invoke({})
        return out if isinstance(out, dict) and "error" not in out else None
    except Exception as e:
        log.warning("account snapshot failed: %s", e)
        return None


def _fmt_money(v: float | None) -> str:
    return f"${v:,.2f}" if v is not None else "—"


def _fmt_pct(v: float | None) -> str:
    return f"{v * 100:+.2f}%" if v is not None else "—"


def send_tick_summary(tick_key: str, source: str, ok: bool, err: str | None = None) -> None:
    """Post a Telegram message summarizing the tick. Safe to call without a
    bot configured (no-op)."""
    if not _enabled():
        return

    if not ok:
        text = (
            f"⚠️ <b>Tick FAILED</b>\n"
            f"<code>{html.escape(tick_key)}</code> · {html.escape(source)}\n\n"
            f"<pre>{html.escape((err or 'unknown')[:1500])}</pre>"
        )
        _post(text)
        return

    dec = _latest_decision(tick_key) or {}
    acct = _account_snapshot() or {}

    action = dec.get("action") or "—"
    tickers = dec.get("tickers") or "[]"
    summary = dec.get("summary") or "(no summary)"
    full = dec.get("full_reasoning") or ""

    head = (
        f"✅ <b>{html.escape(action)}</b> {html.escape(tickers)}\n"
        f"<code>{html.escape(tick_key)}</code> · {html.escape(source)}"
    )

    if acct:
        snap = (
            f"\n\n<b>Account</b>\n"
            f"NAV {_fmt_money(acct.get('net_liq'))} · "
            f"Cash {_fmt_money(acct.get('cash'))}\n"
            f"Day {_fmt_money(acct.get('day_pnl_dollars'))} "
            f"({_fmt_pct(acct.get('day_pnl_pct'))})"
        )
    else:
        snap = ""

    body = f"\n\n<b>Summary</b>\n{html.escape(summary)}"

    # Plain-Chinese explainer — costs one extra Kimi call, fails soft.
    from tools.explainer import explain
    plain = explain(action, tickers, summary, full)
    plain_section = f"\n\n📖 <b>大白话</b>\n{html.escape(plain)}" if plain else ""

    # full_reasoning can be long — budget what's left after head/snap/body/plain.
    used = len(head) + len(snap) + len(body) + len(plain_section)
    room = _MAX_LEN - used - 60  # 60 for the "<b>Reasoning</b>\n<pre>...</pre>" wrap
    if full and room > 200:
        truncated = full[:room]
        if len(full) > room:
            truncated += "\n…(truncated)"
        reason = f"\n\n<b>Reasoning</b>\n<pre>{html.escape(truncated)}</pre>"
    else:
        reason = ""

    _post(head + snap + body + plain_section + reason)
