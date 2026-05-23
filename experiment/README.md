# Trading Experiment 骨架

这是 5-agent 对比实验的 Python 骨架代码。重点在于**结构清晰**和**关注点分离**:

- `shared/`:所有 agent 共享的基础设施(数据、风控、调度、日志)
- `agents/`:每个 agent 的配置 YAML(策略差异只在这里)
- `accounts/`:每个 agent 独立的账户状态(运行时生成)
- `analysis/`:跑完后出对比报表

## 设计要点

1. **Agent 是数据,不是代码**:每个 agent = 一份 YAML 配置 + 共享代码。新增 agent 不需要写新代码。
2. **风控在共享层**:`risk_guard.py` 是所有订单的必经之路。无论 agent prompt 说什么,过不了风控就执行不了。
3. **LLM 调用是工具,不是大脑**:agent 的"思考"通过 prompt + 工具调用完成,但**仓位约束、universe 过滤这些硬规则在代码里强制执行**,不依赖 LLM 自觉。
4. **可回放**:所有决策、订单、NAV 都写结构化日志,事后能完整复盘。

## 怎么跑

```bash
# 1. 装依赖
pip install anthropic pyyaml pandas yfinance

# 2. 设环境变量
export ANTHROPIC_API_KEY=sk-ant-...

# 3. 初始化所有 agent 账户
python -m shared.init_accounts

# 4. 跑一天的 tick(对所有 agent)
python -m shared.tick_runner --date 2026-05-22

# 5. 跑一段时间(每天跑一次,可以挂 cron)
python -m shared.tick_runner --date $(date +%Y-%m-%d)

# 6. 出对比报表
python -m analysis.compare --since 2026-02-22
```

## 文件清单

- `shared/config.py` — 全局常量
- `shared/account.py` — 账户状态读写
- `shared/market_data.py` — 数据获取(包装 yfinance)
- `shared/risk_guard.py` — 硬性风控
- `shared/llm_agent.py` — LLM 决策调用
- `shared/tick_runner.py` — 每日调度
- `shared/init_accounts.py` — 初始化账户
- `agents/agent_a_baseline.yaml` — 对照组
- `agents/agent_c_aggressive.yaml` — 示例:aggressive 多元化版
- `analysis/compare.py` — 对比报表

`agent_b/d/e` 的 YAML 留给 Claude Code 按照 `agent_a` 和 `agent_c` 的模板补上。
