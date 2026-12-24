# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""Reproduce the preregistered SOL RSI experiment without touching runtime accounts."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.research.archive import load_archives  # noqa: E402
from app.research.rsi_scaleout import Config, make_inputs, simulate  # noqa: E402


def stamp(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp())


def save_json(path, data):
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )


def save_csv(path, rows):
    if rows:
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def main():
    folder = (
        ROOT / "outputs" / ("sol_rsi_scaleout_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    )
    folder.mkdir(parents=True, exist_ok=False)
    sources = [
        Path(__file__),
        ROOT / "SOL_RSI_SCALEOUT_SPEC.md",
        ROOT / "backend/app/research/rsi_scaleout.py",
        ROOT / "backend/app/research/sweep.py",
        ROOT / "backend/app/research/archive.py",
    ]
    save_json(
        folder / "run_manifest.json",
        dict(
            created_utc=datetime.now(UTC).isoformat(),
            evidence="ALREADY_SEEN_HISTORY_DIAGNOSTIC",
            live_execution_allowed=False,
            exchange_filters="ASSUMED_UNVERIFIED",
            parameters_tuned=False,
            sources={
                str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sources
            },
        ),
    )
    contract, mark, funding, quality = load_archives(ROOT / "data/research/sol_sweep")
    save_json(folder / "data_quality.json", quality)
    signals, trends, counts = make_inputs(contract)
    save_json(folder / "signal_funnel_including_warmup.json", counts)
    save_csv(folder / "signals.csv", [vars(s) for s in signals.values()])
    print("Data verified. Signal funnel:", counts, flush=True)
    contract = contract.since(mark.time[0])
    base = Config()
    scenarios = [
        ("100倍_第一年", "2024-09-01", "2025-09-01", base),
        ("100倍_第二年", "2025-09-01", "2026-09-01", base),
        ("100倍_连续两年", "2024-09-01", "2026-09-01", base),
        ("100倍_不加仓", "2024-09-01", "2026-09-01", replace(base, add_enabled=False)),
        ("10倍_允许加仓", "2024-09-01", "2026-09-01", replace(base, leverage=10)),
        ("2倍_允许加仓", "2024-09-01", "2026-09-01", replace(base, leverage=2)),
        ("10倍_不加仓", "2024-09-01", "2026-09-01", replace(base, leverage=10, add_enabled=False)),
        ("100倍_维持保证金1%", "2024-09-01", "2026-09-01", replace(base, mmr=0.01)),
        ("100倍_数量步长0.01", "2024-09-01", "2026-09-01", replace(base, step=0.01, min_qty=0.01)),
        (
            "10倍_数量步长0.01",
            "2024-09-01",
            "2026-09-01",
            replace(base, leverage=10, step=0.01, min_qty=0.01),
        ),
        (
            "10倍_双倍成本",
            "2024-09-01",
            "2026-09-01",
            replace(base, leverage=10, fee=0.001, slip=0.002),
        ),
    ]
    results = {}
    for index, (name, start, end, config) in enumerate(scenarios, 1):
        result = simulate(
            contract, mark, funding, signals, trends, stamp(start), stamp(end), config
        )
        results[name] = result
        for kind in ("trades", "events", "daily"):
            save_csv(folder / f"scenario_{index:02}_{kind}.csv", result[kind])
        print(name, result["summary"], result["rejections"], flush=True)
    save_json(folder / "results.json", results)
    lines = [
        "# SOL RSI＋40%止盈＋盈利加仓：历史测试",
        "",
        "**所有结果均为已看过数据的历史诊断，不能称为独立样本外或稳定复利。**",
        "",
        "固定规则见根目录SOL_RSI_SCALEOUT_SPEC.md；本次没有真实下单、修改账户或启动后台任务。",
        "1H EMA20/50趋势，15m RSI14重新穿越30/70和阴阳线确认；前高取此前20根15m最高价。",
        "多头成交必须低于前高；空头必须先越前高且成交仍高于前高。",
        "净浮盈达到0.5R平40%，60%持有至保护止损或两根1H反向收盘；盈利强趋势仅加仓一次。",
        "100倍和3%保证金均受0.5%账户计划风险约束；不得强制用满仓位。",
        "",
        "## 数据与局限",
        "",
        f"- {quality['contract_minutes']:,}根合约分钟、{quality['mark_minutes']:,}根标记分钟、"
        f"{quality['funding_events']:,}次资金费，重新校验归档哈希和时间连续性。",
        "- 2024年8月预热，2024年9月至2026年8月计分；修复/排除说明保存在data_quality.json。",
        "- 手续费每边0.05%、不利滑点每次0.10%为假设；历史资金费如实扣计。",
        "- 未核实SOL实际杠杆上限、历史维持保证金档位、订单规则和账户费率。",
        "- 基准假设维持保证金0.5%、数量步长0.1SOL、最小量0.1SOL、最小金额5U。",
        "- 保守要求部分平仓和残仓都满足最低金额；实际只减仓豁免未确认，不能认定真实无法成交。",
        "- 100倍强平模型为估算；发生近似强平则该场景不完整，即使净收益为正也不通过。",
        "- 不含历史深度、部分成交、API延迟/故障、完整清算/ADL及运营成本。",
        "- 没有参数优化；减少杠杆同时减少3%保证金上限对应的名义仓位，非纯杠杆因果比较。",
        "",
        "## 全部结果",
        "",
        "| 场景 | 完整交易 | 期末U | 净收益U | 最大回撤 | 平40%次数 | 加仓次数 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, r in results.items():
        s = r["summary"]
        lines.append(
            f"| {name} | {s['trades']} | {s['final_equity']:.4f} | {s['net_pnl']:+.4f} | "
            f"{s['max_drawdown_pct']:.2f}% | {s['partials']} | {s['adds']} |"
        )
    labels = {
        "ENTRY_WRONG_SIDE_OF_HIGH": "成交价不满足前高上下位置",
        "STOP_BEYOND_MARGIN_BUFFER": "形态止损超出逐仓保证金缓冲",
        "BELOW_MINIMUM_OR_RISK_CAP": "风险/保证金限额下数量不足",
        "CANNOT_SPLIT_40_60": "无法按假设门槛合法拆分40%/60%",
        "INVALID_STOP": "止损相对成交价或标记价无效",
    }
    lines += ["", "## 拒绝原因与结论", ""]
    for name, r in results.items():
        s = r["summary"]
        lines.append(f"### {name}\n\n状态：{s['verdict']}。")
        for key, value in r["rejections"].items():
            if value:
                lines.append(f"- {labels.get(key, key)}：{value}次。")
        if s["trades"] == 0:
            lines.append("无成交不代表稳定或安全；本条件组合无法提供收益证据。")
        elif s["net_pnl"] <= 0:
            lines.append("扣费后亏损；本场景未满足盈利目标。")
        else:
            lines.append("仅历史净收益为正，须结合样本数量；没有独立/前向证据，不能升级实盘。")
        lines.append(
            f"手续费{s['fees']:.5f}U；资金费净支出{s['funding']:.5f}U。"
            f"全分钟不利权益回撤边界{s['adverse_minute_bound_pct']:.2f}%"
            "（可能含退出后的价格，不等于真实盘中回撤）。\n"
        )
    lines += [
        "",
        "## 信号筛选（含预热）",
        "",
        json.dumps(counts, ensure_ascii=False, indent=2),
        "",
        "## 复现",
        "",
        "运行 `.venv/Scripts/python.exe scripts/backtest_sol_rsi_scaleout.py`。",
        "每次创建新目录，保留全部场景与哈希。测试文件只验证规则执行，不证明盈利。",
        "",
        "来源：[币安官方数据](https://github.com/binance/binance-public-data)、"
        "[RSI定义](https://www.tradingview.com/support/solutions/43000502338-relative-strength-index-rsi/)。",
    ]
    (folder / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("REPORT:", folder / "REPORT.md", flush=True)


if __name__ == "__main__":
    main()
