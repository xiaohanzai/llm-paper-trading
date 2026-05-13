"""Build the agent, run ONE tick, stream every event to stdout.
Run: .venv/bin/python -m scripts.agent_oneshot"""

import json

from agent.runner import build_agent, build_tick_inputs, step_once


def _pretty(obj):
    try:
        return json.dumps(obj, indent=2, default=str)[:1500]
    except Exception:
        return str(obj)[:1500]


def main():
    agent = build_agent()
    tick_key, user_msg = build_tick_inputs()

    print(f"=== tick_key={tick_key} ===")
    print(user_msg)
    print("=" * 60)

    for ev in step_once(agent, user_msg, tick_key):
        if ev["kind"] == "ai_text":
            print(ev["content"], end="", flush=True)
        elif ev["kind"] == "tool_call":
            print(f"\n>> tool_call {ev['name']}({_pretty(ev['args'])})")
        elif ev["kind"] == "tool_result":
            print(f"\n<< tool_result [{ev['name']}]: {_pretty(ev['content'])}\n")

    print("\n=== DONE ===")


if __name__ == "__main__":
    main()
