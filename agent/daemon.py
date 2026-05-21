"""Scheduled-tick daemon. Owns the agent + IB connection (clientId=11) and
fires ticks at fixed ET slots. Also picks up data/manual_tick.flag for
UI-triggered ticks so the Streamlit process doesn't fight us for the IB
socket / SqliteSaver.

Run: .venv/bin/python -m agent.daemon
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import logging.handlers
import os
import signal
import time
from pathlib import Path
from zoneinfo import ZoneInfo

# Force the daemon clientId BEFORE importing tools.ibkr (which reads the env
# var at module-import time). This stays correct even if the user's .env
# still has IBKR_CLIENT_ID=13 from the oneshot defaults.
os.environ["IBKR_CLIENT_ID"] = "11"

from dotenv import load_dotenv

load_dotenv()
os.environ["IBKR_CLIENT_ID"] = "11"  # re-assert after load_dotenv

from agent.reconcile import reconcile_at_boot  # noqa: E402
from agent.runner import build_agent, build_tick_inputs, step_once  # noqa: E402
from tools.ibkr import _ib  # noqa: E402
from tools.telegram import send_tick_summary  # noqa: E402

ET = ZoneInfo("America/New_York")
REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
FLAG_FILE = DATA_DIR / "manual_tick.flag"
LOG_FILE = DATA_DIR / "daemon.log"

TICK_MINUTES: list[tuple[int, int]] = [(9, 35), (12, 0), (15, 45)]
POLL_SECONDS = 5
TICK_TIMEOUT_SECONDS = 600

log = logging.getLogger("daemon")
_stop = False


def _install_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5_000_000, backupCount=3
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    # Also echo to stdout so launchd captures it / manual runs are visible.
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(sh)


def _handle_signal(signum, _frame) -> None:
    global _stop
    log.info("Received signal %s, shutting down", signum)
    _stop = True


def _run_tick(agent, source: str) -> None:
    tick_key, user_msg = build_tick_inputs()
    log.info("Tick start source=%s tick_key=%s", source, tick_key)
    deadline = time.monotonic() + TICK_TIMEOUT_SECONDS
    try:
        for ev in step_once(agent, user_msg, tick_key):
            try:
                payload = json.dumps(ev, default=str)[:2000]
            except Exception:
                payload = str(ev)[:2000]
            log.info("  ev %s", payload)
            if time.monotonic() > deadline:
                log.error(
                    "Tick exceeded %ss budget, abandoning tick_key=%s",
                    TICK_TIMEOUT_SECONDS, tick_key,
                )
                send_tick_summary(tick_key, source, ok=False,
                                  err=f"tick exceeded {TICK_TIMEOUT_SECONDS}s budget")
                return
        log.info("Tick done tick_key=%s", tick_key)
        send_tick_summary(tick_key, source, ok=True)
    except Exception as e:
        log.exception("Tick failed tick_key=%s: %s", tick_key, e)
        send_tick_summary(tick_key, source, ok=False, err=f"{type(e).__name__}: {e}")


def _due_scheduled_slot(now_et: dt.datetime,
                        fired: set[tuple[dt.date, tuple[int, int]]]
                        ) -> tuple[int, int] | None:
    if now_et.weekday() >= 5:
        return None
    cur = (now_et.hour, now_et.minute)
    if cur not in TICK_MINUTES:
        return None
    key = (now_et.date(), cur)
    if key in fired:
        return None
    fired.add(key)
    return cur


def main() -> None:
    _install_logging()
    log.info("Daemon starting. IBKR_CLIENT_ID=%s tick_minutes=%s",
             os.environ.get("IBKR_CLIENT_ID"), TICK_MINUTES)

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    try:
        summary = reconcile_at_boot()
        log.info("Reconcile: %s", json.dumps(summary, default=str))
    except Exception as e:
        log.exception("reconcile_at_boot failed (continuing): %s", e)

    agent = build_agent()
    log.info("Agent built. Entering main loop.")

    fired: set[tuple[dt.date, tuple[int, int]]] = set()

    while not _stop:
        try:
            now_et = dt.datetime.now(ET)

            slot = _due_scheduled_slot(now_et, fired)
            if slot is not None:
                _run_tick(agent, source=f"schedule-{slot[0]:02d}{slot[1]:02d}")
                continue

            if FLAG_FILE.exists():
                try:
                    FLAG_FILE.unlink()
                except FileNotFoundError:
                    pass
                _run_tick(agent, source="manual-flag")
                continue

            time.sleep(POLL_SECONDS)
        except Exception as e:
            log.exception("Loop iteration error (continuing): %s", e)
            time.sleep(POLL_SECONDS)

    log.info("Daemon stopping. Disconnecting IB.")
    try:
        if _ib.isConnected():
            _ib.disconnect()
    except Exception as e:
        log.warning("IB disconnect raised: %s", e)


if __name__ == "__main__":
    main()
