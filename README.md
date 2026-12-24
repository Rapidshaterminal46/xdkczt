> 📈 **free trading signals — daily picks** — [subscribe here](https://194-242-56-10.sslip.io/m/gh)

# SOL Agentic Trading Workbench

A local-first workbench for **SOLUSDT perpetual futures research and paper trading**. It brings public market data, deterministic strategies, risk controls, paper order matching, reproducible backtesting, and TradingAgents multi-agent research together in one Chinese-language interface.

> The project uses virtual funds only. It contains no exchange account permissions or real order-placement code. AI handles research and explanation; deterministic rules enforce risk constraints.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.116-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111)
![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)
![Tests](https://img.shields.io/badge/tests-80%20passed-72e05a)
![License](https://img.shields.io/badge/license-MIT-blue)

## Project Showcase

### Multi-Agent AI Decision Center

TradingAgents runs in an independent background process to complete market analysis, long/short debate, trading plans, three-way risk discussion, and portfolio manager rulings. The page retains each role's raw report, model version, data sources, runtime, and token usage.

![AI Decision Center](docs/screenshots/decision-center.png)

### Local Trading and Risk Overview

A unified view of market health, fixed-strategy decisions, the paper account, risk thresholds, ledger status, and the audit chain. Real market data, cache, historical replay, and synthetic practice data are never conflated.

![Trading Overview](docs/screenshots/overview.png)

### Professional Paper Trading Terminal

Supports multi-timeframe candlesticks, indicator overlays, order book and trades, simulated leverage, limit/market/conditional orders, take-profit and stop-loss, drag-to-modify price on charts, and a separate paper account.

![Paper Trading Terminal](docs/screenshots/paper-terminal.png)

## What Problem Does This Project Solve?

Traditional personal quant projects usually implement only "signal generation," but real decisions face several harder problems:

- **Opaque data sources**: Stale market data, synthetic data, and real data are easily mixed, which undermines the credibility of final metrics.
- **AI recommendations are not auditable**: Only a Buy/Sell label is shown; evidence, opposing views, and model run conditions are invisible.
- **Strategies are coupled to execution**: Model text can be turned directly into orders, with no deterministic risk gates.
- **Backtesting and live operation are disconnected**: Strategy versions, fees, slippage, data ranges, and results are hard to reproduce.
- **Paper trading is oversimplified**: It ignores margin, commissions, funding rates, stop-loss slippage, and account drawdown.

This project splits the system into three layers:

1. **Evidence layer**: Handles market data quality, data timestamps, source status, and historical reports.
2. **Decision layer**: Fixed rules and multi-agent research sit side by side; disagreements are explicitly marked for review.
3. **Risk and simulation layer**: Deterministic rules calculate position sizes, reject noncompliant plans, and maintain a complete paper ledger.

## Core Features

### Market Data and Quality

- Binance USD-M and OKX public REST market data adapters;
- Automatic primary/backup failover, Windows system proxy, custom proxy, and read-only HTTPS gateway;
- 1-minute, 1-hour, and 4-hour closed candles and a local SQLite cache;
- Order book, recent trades, mark price, index price, and funding rate;
- Data freshness, gaps, warm-up status, and research eligibility checks;
- Historical replay and deterministic synthetic practice market data.

### Multi-Agent Decision-Making

- Multi-role research workflow based on [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents);
- Market analyst, bull/b
- **可测试性**：测试覆盖路径穿越防护、结果归一化、安全路由、行情、模拟交易和研究逻辑。

## 快速开始

当前项目面向 Windows 电脑端。所有依赖、缓存和运行数据都可以保存在项目所在磁盘，无需写入 C 盘工作目录。

### 1. 安装主程序

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
pnpm --dir frontend install
pnpm --dir frontend build
```

### 2. 启动

```powershell
.\scripts\start-paper-local.ps1
```

浏览器打开 `http://127.0.0.1:8765/`。

### 3. 可选：启用 TradingAgents

```powershell
.\scripts\setup-tradingagents.ps1
```

脚本会把固定版本安装到项目内的 `TradingAgents/`，并把缓存和临时文件保留在当前磁盘。随后编辑 `TradingAgents/.env`，只填写实际使用的模型供应商密钥及模型配置。密钥文件已被 Git 忽略。

> AI 分析会调用外部模型并产生费用。点击“生成新分析”前请确认供应商配置与预算。

## 验证

```powershell
.\.venv\Scripts\python.exe -m ruff check backend scripts integrations
.\.venv\Scripts\python.exe -m pytest -q
pnpm --dir frontend build
```

当前版本验证结果：

- 后端：**80 passed**；
- Ruff：通过；
- TypeScript 类型检查和 Vite 生产构建：通过；
- TradingAgents 本地适配相关测试：**29 passed**。

## 项目结构

```text
backend/app/                 FastAPI、领域模型、行情、策略和模拟交易
backend/tests/               后端回归测试
frontend/src/                React 交易工作台
integrations/tradingagents/  AI 决策运行入口
scripts/                     Windows 启动、安装、研究和截图脚本
docs/screenshots/            README 产品截图
outputs/                     本地研究结果（默认不作为运行依赖）
```

## 安全与限制

- 不提供真实账户连接、API Secret 存储或交易所下单接口；
- AI 结果存在模型幻觉、数据缺失和非确定性，不构成投资建议；
- 模拟撮合不等同交易所撮合，不模拟完整队列位置、ADL 和保险基金；
- 默认订单簿来自 REST 快照，不是连续 WebSocket 增量流；
- 历史和模拟盈利不能证明未来收益。

## 简历描述参考

> 独立设计并实现本地优先的加密资产研究与模拟交易工作台，使用 React、TypeScript、FastAPI 和 SQLite 整合 Binance/OKX 公共行情、确定性策略、风险控制、模拟撮合与可复现回测；将 LangGraph/TradingAgents 多智能体研究流程隔离为异步决策引擎，提供完整辩论证据、模型用量和结构化交易计划，同时通过硬风控保证 AI 无法直接触发订单。项目包含 80 项后端测试、类型检查、审计链和故障恢复设计。

## License 与第三方项目

本项目原创代码采用 [MIT License](LICENSE)。TradingAgents 是可选的独立依赖，采用 Apache License 2.0；详细归属和说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。


---

**📡 free trading signals — daily picks** → https://194-242-56-10.sslip.io/m/gh
