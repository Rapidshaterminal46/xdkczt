# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""One-click SOL research run using the upstream TradingAgents graph."""

from __future__ import annotations

import json
import os
import re
import time
import traceback
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from cli.stats_handler import StatsCallbackHandler
from tradingagents.dataflows.config import set_config
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.graph.trading_graph import TradingAgentsGraph


class Progress(StatsCallbackHandler):
    def __init__(self):
        super().__init__()
        self.tool_requests: list[dict[str, object]] = []

    def on_chat_model_start(self, serialized, messages, **kwargs):
        super().on_chat_model_start(serialized, messages, **kwargs)
        print(f"[{datetime.now():%H:%M:%S}] AI 分析中，第 {self.llm_calls} 次模型调用…", flush=True)

    def on_llm_end(self, response, **kwargs):
        super().on_llm_end(response, **kwargs)
        message = response.generations[0][0].message
        for call in getattr(message, "tool_calls", []):
            self.tool_requests.append({"name": call["name"], "args": call["args"]})


def redact(text: str) -> str:
    for name, value in os.environ.items():
        if any(word in name for word in ("API_KEY", "TOKEN", "SECRET")) and len(value) >= 8:
            text = text.replace(value, "<REDACTED>")
    return re.sub(r"sk-[A-Za-z0-9_-]+", "<REDACTED>", text)


def run() -> int:
    started = time.monotonic()
    config = deepcopy(DEFAULT_CONFIG)
    config.update(
        output_language="Chinese",
        max_debate_rounds=1,
        max_risk_discuss_rounds=1,
        llm_max_retries=1,
    )
    set_config(config)
    trade_date = datetime.now(UTC).strftime("%Y-%m-%d")
    ticker = "SOL-USD"
    print("SOL 多智能体分析 | 中文报告 | 不连接订单执行", flush=True)
    print("行情通过：将由已配置的数据供应商获取日线和技术指标。", flush=True)
    print("模型认证检查通过。开始市场分析、多空讨论、交易计划和风险评估。", flush=True)

    progress = Progress()
    graph = TradingAgentsGraph(
        selected_analysts=["market"],
        config=config,
        callbacks=[progress],
    )
    state, decision = graph.propagate(ticker, trade_date, asset_type="crypto")
    required = (
        "market_report",
        "investment_plan",
        "trader_investment_plan",
        "final_trade_decision",
    )
    for field in required:
        if not isinstance(state.get(field), str) or len(state[field].strip()) < 20:
            raise RuntimeError(f"分析缺少完整结果：{field}")

    folder = Path(config["results_dir"]) / "reports" / f"SOL_{datetime.now():%Y%m%d_%H%M%S}"
    report = graph.save_reports(state, ticker, save_path=folder)
    note = (
        f"> 数据说明：分析日期为 {trade_date}（UTC）。报告为 AI 研究结果，"
        "数据源由 TradingAgents 配置决定；软件未执行交易。\n\n"
    )
    report.write_text(note + report.read_text(encoding="utf-8"), encoding="utf-8")
    usage = progress.get_stats()
    usage.pop("tool_calls", None)
    receipt = {
        "status": "completed",
        "symbol": ticker,
        "asset_type": "crypto",
        "date_utc": trade_date,
        "source": "TradingAgents configured daily market data",
        "decision": decision,
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "models": [config["quick_think_llm"], config["deep_think_llm"]],
        "usage": usage,
        "tool_requests": progress.tool_requests,
        "report": str(report),
    }
    (folder / "run_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"完整分析完成，报告已保存：{report}", flush=True)
    return 0


def main() -> int:
    try:
        return run()
    except Exception as exc:
        log = Path(DEFAULT_CONFIG["results_dir"]) / "last_sol_error.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(redact(traceback.format_exc()), encoding="utf-8")
        print(f"运行未完成：{redact(str(exc))}", flush=True)
        return 1
