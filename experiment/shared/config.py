"""全局常量。所有 agent 共享。"""
from pathlib import Path

# 路径
ROOT = Path(__file__).parent.parent
AGENTS_DIR = ROOT / "agents"
ACCOUNTS_DIR = ROOT / "accounts"
LOGS_DIR = ROOT / "logs"

# 账户初始状态。$10k 贴近用户真实量级;配合「碎股」(允许小数股,见 llm_agent
# 的 prompt + risk_guard 用 float)消除「买不起整股」的零头噪音,实验仍干净
# (收益率/Sharpe 等指标与本金绝对值无关)。
INITIAL_CASH = 10_000.0

# 硬性风控(任何 agent 都不能突破,无论它的 YAML 怎么写)
HARD_MAX_SINGLE_POSITION_PCT = 0.20  # 单只股票最多 20% NAV
HARD_MAX_TRADE_PCT = 0.20            # 单笔交易最多 20% NAV
HARD_MIN_CASH_PCT = 0.02             # 始终保留 2% 现金缓冲
ALLOW_SHORT = False
ALLOW_LEVERAGE = False

# 交易摩擦
SLIPPAGE_BPS = 5  # 5 个基点 = 0.05%
COMMISSION_PER_TRADE = 0.0

# LLM 配置 —— 与 prod bot 一致:Kimi K2.6(OpenAI 兼容的 ChatMoonshot)。
# 让「框架」成为实验里唯一的变量,所以 5 个 agent 共用同一个模型。
LLM_MODEL = "kimi-k2.6"                       # 可用 KIMI_MODEL 环境变量覆盖
KIMI_BASE_URL = "https://api.moonshot.ai/v1"  # api_key 走 $KIMI_API_KEY
# k2.6 的隐藏推理会吃掉 max_tokens(见主仓库 CLAUDE.md gotcha#19)。8000 是
# 实测平衡点:a/b/c/d 在 k2.6 上能出结果,只有偶发空回复(如 agent_e)走回退链。
# 调到 12000 并不能救空回复(实测 e 照样空),只会拖慢成功的几个,故维持 8000。
LLM_MAX_TOKENS = 8000
# k2.6 / k2.5 只接受 temperature=1(它们的默认值)。None = 不传,用模型默认。
LLM_TEMPERATURE = None

# Tick 调度
TICK_TIMEZONE = "America/New_York"
TICK_TIME = "16:30"  # 收盘后半小时跑
