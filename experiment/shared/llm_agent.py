"""LLM agent 决策调用。

每个 tick 把账户状态 + 市场数据 + agent 配置 喂给 Kimi K2.6
(与 prod bot 同一个模型),让它输出结构化的订单提议。
"""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_moonshot import ChatMoonshot

from .account import Account
from .config import KIMI_BASE_URL, LLM_MAX_TOKENS, LLM_MODEL, LLM_TEMPERATURE
from .market_data import StockSnapshot, get_treasury_10y
from .risk_guard import ProposedOrder

# KIMI_API_KEY 放在主仓库根目录的 .env。我们从 docs/trading_experiment 跑,
# 所以往上三级找到仓库根的 .env(找不到也无妨,环境变量已设的情况)。
load_dotenv()  # CWD 下的 .env(如果有)
_REPO_ROOT = Path(__file__).resolve().parents[2]  # experiment/shared -> 仓库根
load_dotenv(dotenv_path=_REPO_ROOT / ".env")


# 模型回退链。k2.6 偶尔把 max_tokens 全烧在隐藏推理上、返回空 content
# (gotcha#19)。先用主模型(可被 KIMI_MODEL 覆盖),空了退到 k2.5,再退到
# moonshot-v1-32k —— v1 不是 thinking 模型,直接出答案,保证一个 agent 不会
# 因为空回复而「静默不操作」(那正是这个实验要消灭的毛病)。
def _model_chain() -> list[str]:
    primary = os.environ.get("KIMI_MODEL", LLM_MODEL)
    chain = [primary, "kimi-k2.5", "moonshot-v1-32k"]
    seen, out = set(), []
    for m in chain:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def _build_model(model: str) -> ChatMoonshot:
    # v1-* 系列输出上限较低,thinking 模型给足预算让它「想完还能出 JSON」。
    max_tokens = 4096 if model.startswith("moonshot-v1") else LLM_MAX_TOKENS
    kwargs: dict = {
        "model": model,
        "api_key": os.environ["KIMI_API_KEY"],
        "base_url": KIMI_BASE_URL,
        "max_tokens": max_tokens,
        # 流式:token 持续往回吐,避免 k2.6 长时间「思考」时非流式请求在
        # Cloudflare 上被掐成半死连接、客户端 SSL read 永久阻塞(实测的卡死病根)。
        "streaming": True,
        # 单次请求超时(流式下相当于「空窗」超时):卡住就抛错 → call_agent
        # 转下一个模型,不会无限等。可用 EXPERIMENT_LLM_TIMEOUT 覆盖。
        "request_timeout": float(os.environ.get("EXPERIMENT_LLM_TIMEOUT", "180")),
        "max_retries": 1,
    }
    if LLM_TEMPERATURE is not None:  # k2.6 / k2.5 只接受默认 temperature
        kwargs["temperature"] = LLM_TEMPERATURE
    return ChatMoonshot(**kwargs)


@dataclass
class AgentDecision:
    summary_en: str
    summary_zh: str
    reasoning: str
    proposed_orders: List[ProposedOrder]
    raw_response: str  # 完整原始输出,留档


SYSTEM_PROMPT_BASE = """你是一个量化交易 agent。每个交易日收盘后,你会收到:
- 你的账户状态(现金、持仓、NAV)
- 你的 universe 里每只股票的最新数据
- 当前 10 年期美债收益率

你的任务:根据你的投资哲学,输出今天的操作。

【你的投资哲学】
{philosophy}

【硬性约束(无论你怎么想都要遵守)】
{constraints}

【输出格式】
你必须输出一个 JSON 对象,放在 <decision> 标签里,字段如下:
{{
  "summary_en": "英文 summary,1-2 句话",
  "summary_zh": "中文大白话 summary,1-2 句话。读者是完全不懂股票的小白:不要用英文缩写或专业术语(PEG、earnings yield、ROE、动量等),要么换成大白话,要么顺手用一句话解释清楚。像跟外行朋友聊天一样,讲你今天做了什么、为什么。",
  "reasoning": "详细推理,可以长一些(这部分可以用专业术语)",
  "orders": [
    {{"ticker": "MSFT", "side": "BUY", "shares": 1.85, "reason": "为什么买"}},
    ...
  ]
}}

shares 支持小数(碎股)。账户本金较小,请按你的目标仓位金额精确计算股数,
不要被整股限制:例如想用约 $1000 买现价 $540 的某股,就写 shares=1.85。
如果今天不操作,orders 留空数组 []。
不要在 JSON 外加 markdown,直接输出 <decision>{{...}}</decision>。
"""


def build_user_message(
    account: Account,
    snapshots: Dict[str, StockSnapshot],
    treasury_10y: float,
) -> str:
    nav = account.nav({t: s.price for t, s in snapshots.items()})
    lines = [
        f"## 账户状态",
        f"NAV: ${nav:,.2f}",
        f"现金: ${account.cash:,.2f} ({account.cash/nav:.1%})",
        f"持仓数: {len(account.positions)}",
    ]
    if account.positions:
        lines.append("\n持仓明细:")
        for t, pos in account.positions.items():
            price = snapshots[t].price if t in snapshots else 0
            mv = pos.market_value(price)
            pnl = pos.unrealized_pnl(price)
            lines.append(
                f"  {t}: {pos.shares} 股 @ avg ${pos.avg_cost:.2f}, "
                f"现价 ${price:.2f}, 市值 ${mv:,.0f} ({mv/nav:.1%}), 浮盈 ${pnl:+,.0f}"
            )
    else:
        lines.append("\n⚠️ 你当前没有任何持仓,100% 是现金。不要假设你已经持有任何股票。")

    lines.append(f"\n## 市场数据")
    lines.append(f"10Y Treasury: {treasury_10y:.2f}%")
    lines.append(f"\nUniverse 快照(只列出有数据的):")
    for t, s in snapshots.items():
        ey = f"{s.earnings_yield:.2f}%" if s.earnings_yield else "N/A"
        peg = f"{s.peg_ratio:.2f}" if s.peg_ratio else "N/A"
        dy = f"{s.dividend_yield:.2f}%" if s.dividend_yield else "N/A"
        r12 = f"{s.return_12m:+.1f}%" if s.return_12m else "N/A"
        lines.append(
            f"  {t}: 价 ${s.price:.2f}, P/E={s.pe_ratio:.1f}, EY={ey}, "
            f"PEG={peg}, DivY={dy}, 12mRet={r12}"
            if s.pe_ratio else
            f"  {t}: 价 ${s.price:.2f}, 估值数据不全"
        )

    lines.append("\n请决策。")
    return "\n".join(lines)


def _extract_decision(raw: str) -> dict:
    """从模型输出里抠出决策 JSON。优先 <decision>…</decision>,
    退而求其次抓第一个 {...} 块,以容忍模型偶尔漏掉标签。"""
    match = re.search(r"<decision>(.*?)</decision>", raw, re.DOTALL)
    blob = match.group(1) if match else None
    if blob is None:
        # 兜底:抓最外层花括号
        brace = re.search(r"\{.*\}", raw, re.DOTALL)
        if not brace:
            raise ValueError(f"LLM 输出不含可解析的 JSON:\n{raw[:1000]}")
        blob = brace.group(0)
    return json.loads(blob)


def call_agent(
    agent_config: dict,
    account: Account,
    snapshots: Dict[str, StockSnapshot],
) -> AgentDecision:
    treasury = get_treasury_10y()

    system_prompt = SYSTEM_PROMPT_BASE.format(
        philosophy=agent_config["philosophy"],
        constraints=agent_config["constraints_text"],
    )
    user_message = build_user_message(account, snapshots, treasury)

    base = [SystemMessage(content=system_prompt), HumanMessage(content=user_message)]
    nudge = HumanMessage(
        content="请直接输出 <decision>{...}</decision>,只要 JSON,不要任何额外文字或推理。"
    )

    # 遍历模型回退链。每个模型最多两次尝试,但只有「格式错」才值得重试(第二次
    # 追加更硬的格式指令);「空 content」是思考型模型的固有行为(gotcha#19),
    # 重试还是空,纯浪费 ~分钟级时间 → 直接换下一个模型。
    raw = ""
    decision_json = None
    used_model = LLM_MODEL
    last_err: Exception | None = None
    for model_name in _model_chain():
        model = _build_model(model_name)
        for attempt in range(2):
            msgs = base if attempt == 0 else base + [nudge]
            try:
                resp = model.invoke(msgs)
            except Exception as e:  # 网络/鉴权/超时等,换下一个模型
                last_err = e
                break
            raw = resp.content if isinstance(resp.content, str) else str(resp.content)
            if not raw.strip():
                last_err = ValueError(f"{model_name} 返回空 content")
                break  # 空回复:不重试同模型,直接换下一个
            try:
                decision_json = _extract_decision(raw)
                used_model = model_name
                break
            except (ValueError, json.JSONDecodeError) as e:
                last_err = e  # 格式错:落到第二次尝试(带 nudge)
        if decision_json is not None:
            break
    if decision_json is None:
        raise ValueError(f"整条模型回退链都没拿到有效决策 JSON: {last_err}\n最后输出:\n{raw[:800]}")
    if used_model != LLM_MODEL:
        print(f"  ⚠️ {used_model} 兜底成功(主模型 {LLM_MODEL} 失败)")

    orders = [
        ProposedOrder(
            ticker=o["ticker"],
            side=o["side"].upper(),
            shares=float(o["shares"]),
            reason=o.get("reason", ""),
        )
        for o in decision_json.get("orders", [])
    ]

    return AgentDecision(
        summary_en=decision_json.get("summary_en", ""),
        summary_zh=decision_json.get("summary_zh", ""),
        reasoning=decision_json.get("reasoning", ""),
        proposed_orders=orders,
        raw_response=raw,
    )
