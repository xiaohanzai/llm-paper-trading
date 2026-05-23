"""账户状态:持仓、现金、订单历史、NAV 时序。每个 agent 一份,独立。"""
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .config import ACCOUNTS_DIR


@dataclass
class Position:
    ticker: str
    shares: float
    avg_cost: float  # 加权平均买入价

    def market_value(self, price: float) -> float:
        return self.shares * price

    def unrealized_pnl(self, price: float) -> float:
        return (price - self.avg_cost) * self.shares


@dataclass
class Order:
    timestamp: str
    ticker: str
    side: str           # "BUY" / "SELL"
    shares: float
    price: float        # 实际成交价(含滑点)
    notional: float
    reason: str = ""    # agent 提供的简短理由


@dataclass
class NavSnapshot:
    date: str
    nav: float
    cash: float
    positions_value: float
    positions: Dict[str, float]  # ticker -> market_value


@dataclass
class Account:
    agent_name: str
    cash: float
    positions: Dict[str, Position] = field(default_factory=dict)
    orders: List[Order] = field(default_factory=list)
    nav_history: List[NavSnapshot] = field(default_factory=list)

    # ---------- 序列化 ----------
    @classmethod
    def path_for(cls, agent_name: str) -> Path:
        return ACCOUNTS_DIR / agent_name / "account.json"

    @classmethod
    def load(cls, agent_name: str) -> "Account":
        p = cls.path_for(agent_name)
        if not p.exists():
            raise FileNotFoundError(
                f"账户 {agent_name} 未初始化。先跑 shared/init_accounts.py"
            )
        with open(p) as f:
            data = json.load(f)
        positions = {k: Position(**v) for k, v in data["positions"].items()}
        orders = [Order(**o) for o in data["orders"]]
        nav_history = [NavSnapshot(**n) for n in data["nav_history"]]
        return cls(
            agent_name=data["agent_name"],
            cash=data["cash"],
            positions=positions,
            orders=orders,
            nav_history=nav_history,
        )

    def save(self) -> None:
        p = self.path_for(self.agent_name)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "agent_name": self.agent_name,
            "cash": self.cash,
            "positions": {k: asdict(v) for k, v in self.positions.items()},
            "orders": [asdict(o) for o in self.orders],
            "nav_history": [asdict(n) for n in self.nav_history],
        }
        with open(p, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    # ---------- 业务逻辑 ----------
    def nav(self, prices: Dict[str, float]) -> float:
        positions_value = sum(
            pos.market_value(prices[t]) for t, pos in self.positions.items()
        )
        return self.cash + positions_value

    def apply_order(self, order: Order) -> None:
        """更新持仓和现金。注意:这里不做风控,风控在 risk_guard 里。"""
        if order.side == "BUY":
            self.cash -= order.notional
            if order.ticker in self.positions:
                old = self.positions[order.ticker]
                new_shares = old.shares + order.shares
                new_avg = (old.avg_cost * old.shares + order.price * order.shares) / new_shares
                self.positions[order.ticker] = Position(
                    ticker=order.ticker,
                    shares=new_shares,
                    avg_cost=new_avg,
                )
            else:
                self.positions[order.ticker] = Position(
                    ticker=order.ticker,
                    shares=order.shares,
                    avg_cost=order.price,
                )
        elif order.side == "SELL":
            self.cash += order.notional
            old = self.positions[order.ticker]
            new_shares = old.shares - order.shares
            if abs(new_shares) < 1e-6:
                del self.positions[order.ticker]
            else:
                self.positions[order.ticker] = Position(
                    ticker=order.ticker,
                    shares=new_shares,
                    avg_cost=old.avg_cost,  # 卖出不变成本
                )
        else:
            raise ValueError(f"未知 side: {order.side}")

        self.orders.append(order)

    def snapshot_nav(self, date: str, prices: Dict[str, float]) -> None:
        positions_value_by_ticker = {
            t: pos.market_value(prices[t]) for t, pos in self.positions.items()
        }
        positions_value = sum(positions_value_by_ticker.values())
        self.nav_history.append(NavSnapshot(
            date=date,
            nav=self.cash + positions_value,
            cash=self.cash,
            positions_value=positions_value,
            positions=positions_value_by_ticker,
        ))
