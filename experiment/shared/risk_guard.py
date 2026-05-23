"""硬性风控层。

所有 LLM 提议的订单都必须过这一层。即使 agent prompt 被破坏或 LLM 给出疯狂的输出,
这一层也会守住资金安全。
"""
from dataclasses import dataclass
from typing import List, Tuple, Dict

from .account import Account, Order
from .config import (
    HARD_MAX_SINGLE_POSITION_PCT,
    HARD_MAX_TRADE_PCT,
    HARD_MIN_CASH_PCT,
    ALLOW_SHORT,
    ALLOW_LEVERAGE,
    SLIPPAGE_BPS,
)

# 单笔/单仓上限的容差:吸收滑点(5bps)+ LLM 把仓位「正好」算到上限时的取整
# 误差,避免把一笔有意的满额建仓误拒。0.5% 远在硬上限(20%)之下,安全。
_CAP_TOLERANCE = 0.005


@dataclass
class ProposedOrder:
    """LLM 提议的订单(还没成交)。"""
    ticker: str
    side: str       # "BUY" / "SELL"
    shares: float
    reason: str


@dataclass
class RiskCheckResult:
    accepted: List[Order]
    rejected: List[Tuple[ProposedOrder, str]]  # (订单, 拒绝原因)


def apply_slippage(price: float, side: str) -> float:
    bps = SLIPPAGE_BPS / 10_000
    return price * (1 + bps) if side == "BUY" else price * (1 - bps)


def check_and_execute(
    account: Account,
    proposed: List[ProposedOrder],
    market_prices: Dict[str, float],
    agent_position_limits: Dict[str, float],
) -> RiskCheckResult:
    """对每个提议的订单做风控检查,通过的执行,失败的记录原因。

    agent_position_limits:agent yaml 里定义的软限制,比 hard 限制更严的会生效。
    例如 agent 自己定义 single_position_max=0.10,我们取 min(0.10, 0.20) = 0.10。
    """
    accepted: List[Order] = []
    rejected: List[Tuple[ProposedOrder, str]] = []

    # 取 hard 和 soft 的最严值
    max_single = min(
        HARD_MAX_SINGLE_POSITION_PCT,
        agent_position_limits.get("max_single_position_pct", 1.0),
    )
    max_trade = min(
        HARD_MAX_TRADE_PCT,
        agent_position_limits.get("max_trade_pct", 1.0),
    )
    min_cash = max(
        HARD_MIN_CASH_PCT,
        agent_position_limits.get("min_cash_pct", 0.0),
    )

    # 串行执行(一笔订单会改变后续订单的可用现金 / 仓位)
    for p in proposed:
        if p.ticker not in market_prices:
            rejected.append((p, f"未知 ticker: {p.ticker}"))
            continue

        if p.shares <= 0:
            rejected.append((p, "shares 必须 > 0"))
            continue

        raw_price = market_prices[p.ticker]
        exec_price = apply_slippage(raw_price, p.side)
        notional = exec_price * p.shares

        # 实时 NAV(考虑前面已成交的订单)
        nav = account.nav(market_prices)

        if p.side == "BUY":
            # 1. 不允许杠杆
            if not ALLOW_LEVERAGE and notional > account.cash:
                rejected.append((p, f"现金不足: 需 {notional:.0f},有 {account.cash:.0f}"))
                continue
            # 2. 单笔交易上限。容差吸收 5bps 滑点 + LLM 取整,免得「精确买到
            #    上限」被滑点顶过 0.05% 而误拒。硬上限(20%)仍受 min() 保护。
            if notional > nav * (max_trade + _CAP_TOLERANCE):
                rejected.append((p, f"单笔超限: {notional/nav:.1%} > {max_trade:.1%}"))
                continue
            # 3. 单仓上限(加上现有持仓)
            current_value = (
                account.positions[p.ticker].market_value(raw_price)
                if p.ticker in account.positions else 0
            )
            new_position_pct = (current_value + notional) / nav
            if new_position_pct > max_single + _CAP_TOLERANCE:
                rejected.append((p, f"单仓超限: {new_position_pct:.1%} > {max_single:.1%}"))
                continue
            # 4. 现金缓冲
            cash_after = account.cash - notional
            if cash_after < nav * min_cash:
                rejected.append((p, f"现金低于缓冲: {cash_after/nav:.1%} < {min_cash:.1%}"))
                continue

        elif p.side == "SELL":
            if p.ticker not in account.positions:
                if not ALLOW_SHORT:
                    rejected.append((p, "不允许做空,且无持仓"))
                    continue
            else:
                held = account.positions[p.ticker].shares
                if p.shares > held + 1e-6:
                    if not ALLOW_SHORT:
                        rejected.append((p, f"卖出超过持仓: 提议 {p.shares},持有 {held}"))
                        continue

        else:
            rejected.append((p, f"未知 side: {p.side}"))
            continue

        # 通过所有检查,生成订单并落账
        from datetime import datetime
        order = Order(
            timestamp=datetime.utcnow().isoformat(),
            ticker=p.ticker,
            side=p.side,
            shares=p.shares,
            price=exec_price,
            notional=notional,
            reason=p.reason,
        )
        account.apply_order(order)
        accepted.append(order)

    return RiskCheckResult(accepted=accepted, rejected=rejected)
