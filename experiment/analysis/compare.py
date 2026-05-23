"""对比 5 个 agent 的表现。

跑完一段时间后:
  python -m analysis.compare --since 2026-02-22

输出:
  - 控制台打印汇总表
  - logs/compare/comparison_<date>.csv
  - logs/compare/nav_chart_<date>.png(如果装了 matplotlib)
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from shared.account import Account
from shared.config import ACCOUNTS_DIR


def compute_metrics(account: Account, since: str) -> dict:
    """从 NAV 时序算指标。"""
    history = [n for n in account.nav_history if n.date >= since]
    if len(history) < 2:
        return {"agent": account.agent_name, "error": "样本不足"}

    df = pd.DataFrame([
        {"date": n.date, "nav": n.nav, "cash": n.cash}
        for n in history
    ])
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").set_index("date")
    df["return"] = df["nav"].pct_change()

    total_return = df["nav"].iloc[-1] / df["nav"].iloc[0] - 1
    days = (df.index[-1] - df.index[0]).days
    annualized = (1 + total_return) ** (365 / max(days, 1)) - 1 if days > 0 else 0
    vol = df["return"].std() * (252 ** 0.5) if len(df) > 1 else 0
    sharpe = (annualized - 0.045) / vol if vol > 0 else 0  # 用 4.5% 作无风险

    running_max = df["nav"].cummax()
    drawdown = (df["nav"] - running_max) / running_max
    max_dd = drawdown.min()

    avg_cash_pct = (df["cash"] / df["nav"]).mean()

    return {
        "agent": account.agent_name,
        "start_nav": df["nav"].iloc[0],
        "end_nav": df["nav"].iloc[-1],
        "total_return_pct": total_return * 100,
        "annualized_pct": annualized * 100,
        "volatility_pct": vol * 100,
        "sharpe": sharpe,
        "max_drawdown_pct": max_dd * 100,
        "avg_cash_pct": avg_cash_pct * 100,
        "num_trades": len(account.orders),
        "final_positions": len(account.positions),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--since", required=True, help="YYYY-MM-DD")
    p.add_argument("--telegram", action="store_true", help="把对比表推到 Telegram")
    args = p.parse_args()

    rows = []
    for agent_dir in sorted(ACCOUNTS_DIR.iterdir()):
        if not agent_dir.is_dir():
            continue
        try:
            acc = Account.load(agent_dir.name)
            rows.append(compute_metrics(acc, args.since))
        except Exception as e:
            print(f"!! {agent_dir.name}: {e}")

    df = pd.DataFrame(rows).set_index("agent")
    print("\n=== Agent 对比 ===")
    print(df.to_string(float_format=lambda x: f"{x:,.2f}"))

    out_dir = Path("logs/compare")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M")
    df.to_csv(out_dir / f"comparison_{stamp}.csv")
    print(f"\n已写入 logs/compare/comparison_{stamp}.csv")

    if args.telegram:
        from shared.notify import send_compare_digest
        send_compare_digest(args.since)
        print("已推送对比到 Telegram")

    # NAV 曲线图(可选)
    try:
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(10, 6))
        for agent_dir in sorted(ACCOUNTS_DIR.iterdir()):
            if not agent_dir.is_dir():
                continue
            acc = Account.load(agent_dir.name)
            history = [n for n in acc.nav_history if n.date >= args.since]
            if not history:
                continue
            dates = [n.date for n in history]
            navs = [n.nav for n in history]
            ax.plot(dates, navs, label=acc.agent_name, marker="o", markersize=3)
        ax.set_title(f"NAV since {args.since}")
        ax.set_xlabel("date")
        ax.set_ylabel("NAV ($)")
        ax.legend()
        ax.grid(True, alpha=0.3)
        plt.xticks(rotation=45)
        plt.tight_layout()
        plt.savefig(out_dir / f"nav_chart_{stamp}.png", dpi=120)
        print(f"已写入 logs/compare/nav_chart_{stamp}.png")
    except ImportError:
        print("(未装 matplotlib,跳过图表)")


if __name__ == "__main__":
    main()
