"""初始化每个 agent 的账户(全现金,$1M)。

跑一次就够,之后由 tick_runner 更新。
"""
from pathlib import Path

import yaml

from .account import Account
from .config import AGENTS_DIR, INITIAL_CASH


def main():
    for yf in sorted(AGENTS_DIR.glob("*.yaml")):
        with open(yf) as f:
            cfg = yaml.safe_load(f)
        name = cfg["name"]
        path = Account.path_for(name)
        if path.exists():
            print(f"  跳过 {name},账户已存在")
            continue
        acc = Account(agent_name=name, cash=INITIAL_CASH)
        acc.save()
        print(f"  初始化 {name},现金 ${INITIAL_CASH:,.0f}")


if __name__ == "__main__":
    main()
