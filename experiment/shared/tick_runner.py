"""每日 tick 调度器。

每天收盘后跑一次。对每个 agent:
1. 加载账户
2. 取它的 universe 的市场数据
3. 调 LLM 决策
4. 过风控
5. 落账、写日志、快照 NAV
"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import yaml

from .account import Account
from .config import AGENTS_DIR, LOGS_DIR
from .llm_agent import call_agent
from .notify import send_daily_digest
from .market_data import (
    SP500_TICKERS,
    MEGA_CAP_TICKERS,
    get_stock_snapshot,
    get_prices,
)
from .risk_guard import check_and_execute


UNIVERSE_MAP = {
    "sp500": SP500_TICKERS,
    "mega_cap": MEGA_CAP_TICKERS,
}


def filter_universe(tickers: list, filters: dict, as_of: str) -> dict:
    """根据 agent 配置的 universe_filter 拿快照,并过滤。

    filters 可以包含:
      - min_market_cap: 最小市值
      - min_roe: 最小 ROE(百分比)
      - others...
    """
    snapshots = {}
    for t in tickers:
        try:
            s = get_stock_snapshot(t, as_of)
        except Exception as e:
            print(f"  跳过 {t}: {e}", file=sys.stderr)
            continue

        if filters.get("min_market_cap") and s.market_cap:
            if s.market_cap < filters["min_market_cap"]:
                continue
        if filters.get("min_roe") and s.roe is not None:
            if s.roe < filters["min_roe"]:
                continue
        snapshots[t] = s
    return snapshots


def run_tick_for_agent(agent_yaml_path: Path, as_of: str) -> dict:
    with open(agent_yaml_path) as f:
        cfg = yaml.safe_load(f)

    agent_name = cfg["name"]
    print(f"\n=== Tick for {agent_name} @ {as_of} ===")

    account = Account.load(agent_name)

    universe_key = cfg.get("universe", "sp500")
    tickers = UNIVERSE_MAP[universe_key]
    snapshots = filter_universe(tickers, cfg.get("universe_filter", {}), as_of)
    print(f"  universe 过滤后 {len(snapshots)} 只")

    if not snapshots:
        print("  universe 空,跳过。")
        return {"agent": agent_name, "skipped": True}

    decision = call_agent(cfg, account, snapshots)
    print(f"  Summary: {decision.summary_zh}")
    print(f"  提议订单数: {len(decision.proposed_orders)}")

    market_prices = {t: s.price for t, s in snapshots.items()}
    # 还要加上当前持仓里的股票价格(可能不在 universe 里,例如卖出场景)
    for held_ticker in account.positions:
        if held_ticker not in market_prices:
            try:
                market_prices[held_ticker] = get_stock_snapshot(held_ticker, as_of).price
            except Exception:
                pass

    result = check_and_execute(
        account=account,
        proposed=decision.proposed_orders,
        market_prices=market_prices,
        agent_position_limits=cfg.get("position_limits", {}),
    )
    print(f"  通过: {len(result.accepted)},拒绝: {len(result.rejected)}")
    for o, why in result.rejected:
        print(f"    拒绝 {o.side} {o.shares} {o.ticker}: {why}")

    account.snapshot_nav(as_of, market_prices)
    account.save()

    # 写 tick 日志
    log_dir = LOGS_DIR / agent_name
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / f"{as_of}.json", "w") as f:
        json.dump({
            "date": as_of,
            "summary_en": decision.summary_en,
            "summary_zh": decision.summary_zh,
            "reasoning": decision.reasoning,
            "proposed_orders": [vars(o) for o in decision.proposed_orders],
            "accepted_orders": [vars(o) for o in result.accepted],
            "rejected_orders": [{"order": vars(o), "reason": r} for o, r in result.rejected],
            "raw_response": decision.raw_response,
        }, f, indent=2, ensure_ascii=False)

    return {
        "agent": agent_name,
        "accepted": len(result.accepted),
        "rejected": len(result.rejected),
        "nav": account.nav(market_prices),
    }


def _prewarm(as_of: str) -> None:
    """顺序拉一遍所有 agent universe 的并集,填满 get_stock_snapshot 的 lru_cache。
    这样随后并行的 agent 线程只命中缓存、不会 5 个一起砸 yfinance 被限流——
    并行的只剩慢的 LLM 调用,数据拉取不打架。"""
    tickers = sorted(set(SP500_TICKERS) | set(MEGA_CAP_TICKERS))
    print(f"预热行情缓存:{len(tickers)} 只...", flush=True)
    ok = 0
    for t in tickers:
        try:
            get_stock_snapshot(t, as_of)
            ok += 1
        except Exception as e:
            print(f"  预热跳过 {t}: {e}", file=sys.stderr)
    print(f"预热完成:{ok}/{len(tickers)} 命中缓存", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--date", default=datetime.utcnow().strftime("%Y-%m-%d"))
    p.add_argument("--agent", default=None, help="只跑某个 agent(yaml 文件名,不含后缀)")
    p.add_argument("--no-telegram", action="store_true", help="跳过 Telegram 合并日报")
    args = p.parse_args()

    yaml_files = sorted(AGENTS_DIR.glob("*.yaml"))
    if args.agent:
        yaml_files = [f for f in yaml_files if f.stem == args.agent]

    # 多 agent 时:先顺序预热行情缓存,再并行跑(详见 _prewarm / 下面的注释)。
    if len(yaml_files) > 1:
        _prewarm(args.date)

    # 并行:每个 agent 独立(独立账户/独立 LLM 调用/不共享可变状态),所以总耗时
    # ≈ 最慢的那个,而不是 5 个相加。k2.6 是阻塞调用但 I/O 密集(等网络时释放
    # GIL),线程池就能真并行,无需把全链路改成 async。可用 EXPERIMENT_MAX_WORKERS 覆盖。
    max_workers = max(1, int(os.environ.get("EXPERIMENT_MAX_WORKERS", str(len(yaml_files) or 1))))
    print(f"并行跑 {len(yaml_files)} 个 agent(最多 {max_workers} 个同时)...", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(run_tick_for_agent, yf, args.date): yf for yf in yaml_files}
        for fut in as_completed(futures):
            yf = futures[fut]
            try:
                results.append(fut.result())
                print(f"✓ {yf.stem} 完成", flush=True)
            except Exception as e:
                print(f"!! {yf.stem} 出错: {e}", file=sys.stderr)
                results.append({"agent": yf.stem, "error": str(e)})

    results.sort(key=lambda r: r.get("agent", ""))  # 稳定汇总顺序
    print("\n=== 当天汇总 ===")
    for r in results:
        print(r)

    # 合并 Telegram 日报:把当天所有 agent 的动作/持仓汇总成一条推送
    if not args.no_telegram:
        agent_names = [r["agent"] for r in results]
        send_daily_digest(args.date, agent_names)


if __name__ == "__main__":
    main()
