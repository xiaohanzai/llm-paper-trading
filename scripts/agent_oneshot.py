"""Build the agent, run ONE tick, stream every event to stdout.
Run: .venv/bin/python -m scripts.agent_oneshot"""

import datetime as dt
import json
import uuid
from zoneinfo import ZoneInfo

from agent.runner import build_agent
from agent.system_prompts import make_tick_prompt

ET = ZoneInfo("America/New_York")


def _market_session(now_et: dt.datetime) -> str:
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


def _pretty(obj):
    try:
        return json.dumps(obj, indent=2, default=str)[:1500]
    except Exception:
        return str(obj)[:1500]


def main():
    agent = build_agent()

    now_et = dt.datetime.now(ET)
    session = _market_session(now_et)
    last_td = (now_et.date() - dt.timedelta(days=1)).isoformat()
    user_msg = make_tick_prompt(now_et.strftime("%Y-%m-%d %H:%M %Z"), session, last_td)

    tick_key = f"oneshot-{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": tick_key}}

    print(f"=== tick_key={tick_key} ===")
    print(user_msg)
    print("=" * 60)

    for mode, payload in agent.stream(
        {"messages": [{"role": "user", "content": user_msg}]},
        stream_mode=["updates", "messages"],
        config=config,
    ):
        if mode == "messages":
            msg, _meta = payload
            if msg.type == "AIMessageChunk" and msg.content:
                print(msg.content, end="", flush=True)
        elif mode == "updates":
            for node, state in payload.items():
                if not isinstance(state, dict):
                    continue
                for m in state.get("messages", []) or []:
                    if getattr(m, "type", None) == "ai":
                        for tc in getattr(m, "tool_calls", []) or []:
                            print(f"\n>> tool_call {tc.get('name')}({_pretty(tc.get('args'))})")
                    elif getattr(m, "type", None) == "tool":
                        print(f"\n<< tool_result [{m.name}]: {_pretty(m.content)}\n")

    print("\n=== DONE ===")


if __name__ == "__main__":
    main()
