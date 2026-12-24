# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
"""Run the frozen sweep/reclaim experiment and write auditable research artifacts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.research.archive import load_archives  # noqa: E402
from app.research.sweep import Bars, Config, Result, generate_signals, simulate  # noqa: E402


def stamp(date: str) -> int:
    return int(datetime.fromisoformat(date).replace(tzinfo=UTC).timestamp())


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def rounded(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def report(results: dict[str, Result], quality: dict, contract: Bars) -> str:
    lines = [
        "# SOL 回撤收回策略：30U 历史测试",
        "",
        "这是固定规则的历史研究，不是实时交易信号，也没有测试大模型选单能力。",
        "",
        "## 数据与测试方法",
        "",
        "- 标的：币安 SOLUSDT U 本位永续；初始虚拟本金 30 USDT。",
        "- 数据：2024-08 至 2026-08 官方月度归档；2024-08 仅预热，不计成绩。",
        "- 预热月有2分钟标记价在月度和日度归档均缺失。该月只用成交价计算指标，"
        "不持仓，故整月标记价不进入执行。正式测试区间无缺失。",
        "- 规则检查区间：2024-09-01 至 2025-08-31；独立检验：2025-09-01 至 2026-08-31。",
        "- 两段各自从30U开始；另有连续两年测试。基准参数事先固定，未搜索最佳参数。",
        f"- 校验通过：{quality['contract_minutes']:,} 根成交价分钟线、"
        f"{quality['mark_minutes']:,} 根标记价格分钟线、{quality['funding_events']:,} 次资金费。",
        f"- 月度归档缺失的{quality['repaired_minutes']:,}分钟已用官方日度归档补齐并校验；"
        "未插值、未使用其他交易所价格。",
        "- 主方案：等待5分钟确认、每次成交手续费假设0.05%、不利滑点假设0.10%。",
        "- 同一分钟同时触及止盈和止损时按止损计算；资金费使用真实历史结算值。",
        "- 最小下单规则无法从官方接口核实；基准假设5U最小金额、0.1 SOL数量步长。",
        "- 回撤使用分钟收盘标记权益；分钟最差权益另列保守边界，可能包括平仓后波动。",
        "",
        "## 全部场景",
        "",
        "| 场景 | 笔数 | 期末U | 净盈亏U | 胜率 | 最大回撤 | 连亏 | 手续费U | 资金费净支出U |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {
        "development": "前一年／基准",
        "holdout": "后一年／基准（独立检验）",
        "continuous": "连续两年／基准",
        "holdout_low_slippage": "后一年／滑点0.05%",
        "holdout_high_slippage": "后一年／滑点0.20%",
        "holdout_delay_0": "后一年／零确认延迟",
        "holdout_delay_10": "后一年／确认延迟10分钟",
        "holdout_min_10": "后一年／最小金额10U",
        "holdout_min_20": "后一年／最小金额20U",
        "holdout_step_001": "后一年／数量步长0.01 SOL",
    }
    for name, result in results.items():
        s = result.summary
        lines.append(
            f"| {labels[name]} | {s['trades']} | {s['final_equity']:.3f} | {s['net_pnl']:+.3f} | "
            f"{rounded(s['win_rate_pct'])}% | {s['max_drawdown_pct']:.2f}% | "
            f"{s['max_losing_streak']} | {s['fees']:.3f} | {s['funding_cost']:.4f} |"
        )
    lines += [
        "",
        "每个场景会重新检查追价、风险预算和下单门槛，因而成交笔数不同。"
        "较高滑点场景亏得较少可能只是因为少做了交易，并不表示高滑点有利。",
    ]
    if "holdout" in results:
        result = results["holdout"]
        s = result.summary
        lines += ["", "## 独立检验结论", ""]
        if s["unsupported_margin_alert"]:
            lines.append("出现未建模的低保证金边界，结果不足以用于判断策略有效性。")
        elif s["net_pnl"] <= 0:
            lines.append(
                "**基准方案没有表现出扣除成本后的盈利优势，不建议据此投入真钱或自动交易。**"
            )
        else:
            lines.append("基准方案历史净收益为正，但只支持继续模拟验证，不能证明稳定盈利。")
        if s["trades"] < 100:
            lines.append("独立检验不足100笔，只是初步样本；100笔本身也不是有效性的保证。")
        lines += [
            f"- 最差单笔：{rounded(s['worst_trade'], 4)}U；最好单笔："
            f"{rounded(s['best_trade'], 4)}U；利润因子：{rounded(s['profit_factor'], 3)}。",
            f"- 任意连续30天最佳收益：{rounded(s['best_30d_return_pct'])}%；"
            f"最差：{rounded(s['worst_30d_return_pct'])}%。这不是未来收益承诺。",
            f"- 分钟最差权益保守边界：{s['adverse_minute_equity_floor']:.3f}U。",
            f"- 超过入场计划风险预算的交易：{s['entry_budget_overruns']}笔"
            "（例如跳空、资金费和成交价偏离）；止损预算不是绝对损失上限。",
            f"- 双触发按止损处理：{s['both_touch_stop_first']}笔；"
            f"触发日内停止新增交易：{s['daily_halts']}天。",
            f"- 滑点已体现在成交价格中，折合{s['slippage_cost_already_in_pnl']:.4f}U，"
            "不得在净盈亏里重复扣除。资金费为负表示净收取。",
            "",
            "### 为什么没有下单",
            "",
        ]
        reason_labels = {
            "ENTERED": "进入交易",
            "ALREADY_HOLDING": "已有持仓，不重复开仓",
            "DAILY_HALT": "达到当日亏损阈值",
            "PRICE_MOVED": "确认时价格变化过大",
            "TARGET_OBSTRUCTED": "到目标前已有相反关键价位",
            "BELOW_EXCHANGE_MINIMUM": "按风险预算计算的数量/金额低于假设下单门槛",
            "INVALID_STOP": "入场时止损位置已经失效",
            "EXPIRED": "确认时建议已过期",
        }
        for key, count in result.rejections.items():
            lines.append(f"- {reason_labels.get(key, key)}：{count}次。")
        lines += [
            "",
            "### 每月表现（按每日标记权益计算，包含浮盈亏）",
            "",
            "| 月份 | 月末权益U | 当月盈亏U |",
            "|---|---:|---:|",
        ]
        monthly = {}
        for d in result.daily:
            month = d["date"][:7]
            monthly.setdefault(month, {"pnl": 0.0})
            monthly[month]["pnl"] += d["pnl"]
            monthly[month]["equity"] = d["equity"]
        for month, values in monthly.items():
            lines.append(f"| {month} | {values['equity']:.3f} | {values['pnl']:+.3f} |")
        lines += ["", "### 多空表现", "", "| 方向 | 笔数 | 净盈亏U |", "|---|---:|---:|"]
        for side in ("LONG", "SHORT"):
            rows = [t for t in result.trades if t["side"] == side]
            lines.append(f"| {side} | {len(rows)} | {sum(t['net_pnl'] for t in rows):+.3f} |")
    if "continuous" in results:
        lines += [
            "",
            "## 连续测试的不同市场阶段",
            "",
            "季度价格变化只用于事后描述，不进入策略决策；±10%为粗略分类。",
            "策略盈亏按每日标记权益归属，非按平仓日期全部归属。",
            "",
            "| 季度 | SOL价格变化 | 粗略市场阶段 | 策略盈亏U |",
            "|---|---:|---|---:|",
        ]
        quarters = defaultdict(lambda: {"pnl": 0.0})
        for d in results["continuous"].daily:
            key = d["date"][:4] + "Q" + str((int(d["date"][5:7]) - 1) // 3 + 1)
            quarters[key]["pnl"] += d["pnl"]
        for i, t in enumerate(contract.time):
            if t % 86400 or t < stamp("2024-09-01"):
                continue
            date = datetime.fromtimestamp(t, UTC)
            key = f"{date.year}Q{(date.month - 1) // 3 + 1}"
            q = quarters[key]
            q.setdefault("open", contract.open[i])
            q["close"] = contract.close[min(i + 1439, len(contract) - 1)]
        for key, q in sorted(quarters.items()):
            change = (q["close"] / q["open"] - 1) * 100
            regime = "上涨" if change > 10 else "下跌" if change < -10 else "低净变化/震荡"
            label = key + (
                "（仅9月）" if key == "2024Q3" else "（仅7—8月）" if key == "2026Q3" else ""
            )
            lines.append(f"| {label} | {change:+.2f}% | {regime} | {q['pnl']:+.3f} |")
        monthly = defaultdict(lambda: {"pnl": 0.0})
        for d in results["continuous"].daily:
            monthly[d["date"][:7]]["pnl"] += d["pnl"]
        for i, t in enumerate(contract.time):
            if t % 86400 or t < stamp("2024-09-01"):
                continue
            key = datetime.fromtimestamp(t, UTC).strftime("%Y-%m")
            monthly[key].setdefault("open", contract.open[i])
            monthly[key]["close"] = contract.close[min(i + 1439, len(contract) - 1)]
        regimes = defaultdict(lambda: {"months": 0, "pnl": 0.0})
        for m in monthly.values():
            change = m["close"] / m["open"] - 1
            key = (
                "上涨月（>10%）"
                if change > 0.1
                else ("下跌月（<-10%）" if change < -0.1 else "低净变化月（±10%内）")
            )
            regimes[key]["months"] += 1
            regimes[key]["pnl"] += m["pnl"]
        lines += [
            "",
            "### 按月份价格变化分组",
            "",
            "低净变化不等于整月低波动；只作粗略市场覆盖检查，不是趋势分类模型。",
            "",
            "| 分组 | 月数 | 策略合计盈亏U |",
            "|---|---:|---:|",
        ]
        for key, r in regimes.items():
            lines.append(f"| {key} | {r['months']} | {r['pnl']:+.3f} |")
    lines += [
        "",
        "## 尚未验证",
        "",
        "- 历史订单簿、真实价差、成交队列、人工确认耗时，均没有被历史K线还原。",
        "- 交易所历史最小数量/金额、费率等级和完整强平/ADL机制未验证。",
        "- 没有加入AI调用费；净收益不能解释为软件运营后的全部利润。",
        "- EMA、量能、ATR与前高前低仅测试这一版参数；不证明任何做市商意图。",
        (
            "- 样本外已经查看，后续修改不得继续称这一段为未见过的数据。"
            if "holdout" in results
            else "- 本次仅输出前一年流程检查，未输出后一年成绩。"
        ),
        "",
        "## 复现",
        "",
        "```powershell",
        ".venv/Scripts/python.exe scripts/download_sol_research.py",
        ".venv/Scripts/python.exe scripts/repair_sol_archive_gaps.py",
        ".venv/Scripts/python.exe scripts/backtest_sol_sweep.py --stage all",
        "```",
        "",
        "原始文件及清单：`data/research/sol_sweep/`；"
        "本报告同目录有逐笔交易、每日权益、完整JSON结果和运行清单。",
        "",
        "官方数据说明：https://github.com/binance/binance-public-data",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/research/sol_sweep")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/sol_sweep_20260907")
    parser.add_argument("--stage", choices=("audit", "development", "all"), default="development")
    args = parser.parse_args()
    contract, mark, funding, quality = load_archives(args.data)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "data_quality.json").write_text(json.dumps(quality, indent=2), encoding="utf-8")
    print(f"Data valid: {quality['contract_minutes']} minutes, {quality['funding_events']} funding")
    if args.stage == "audit":
        return
    signals = generate_signals(contract)
    execution_contract = contract.since(mark.time[0])
    cfg = Config()
    scenarios = {"development": ("2024-09-01", "2025-09-01", cfg)}
    if args.stage == "all":
        scenarios.update(
            {
                "holdout": ("2025-09-01", "2026-09-01", cfg),
                "continuous": ("2024-09-01", "2026-09-01", cfg),
            }
        )
        for key, modified in {
            "low_slippage": replace(cfg, slippage=0.0005),
            "high_slippage": replace(cfg, slippage=0.002),
            "delay_0": replace(cfg, delay_minutes=0),
            "delay_10": replace(cfg, delay_minutes=10),
            "min_10": replace(cfg, minimum_notional=10),
            "min_20": replace(cfg, minimum_notional=20),
            "step_001": replace(cfg, quantity_step=0.01, minimum_quantity=0.01),
        }.items():
            scenarios[f"holdout_{key}"] = ("2025-09-01", "2026-09-01", modified)
    results = {}
    for name, (start, end, config) in scenarios.items():
        result = simulate(
            execution_contract, mark, funding, signals, stamp(start), stamp(end), config
        )
        results[name] = result
        write_csv(args.output / f"{name}_trades.csv", result.trades)
        write_csv(args.output / f"{name}_daily.csv", result.daily)
        s = result.summary
        print(
            f"{name}: {s['trades']} trades; equity={s['final_equity']:.4f}; "
            f"DD={s['max_drawdown_pct']:.2f}%; margin_alert={s['unsupported_margin_alert']}",
            flush=True,
        )
    (args.output / "results.json").write_text(
        json.dumps({k: asdict(v) for k, v in results.items()}, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    sources = [
        ROOT / "SOL_SWEEP_RESEARCH_SPEC.md",
        Path(__file__),
        ROOT / "scripts/download_sol_research.py",
        ROOT / "scripts/repair_sol_archive_gaps.py",
        ROOT / "backend/app/research/sweep.py",
        ROOT / "backend/app/research/archive.py",
    ]
    run_manifest = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "stage": args.stage,
        "dataset_manifest_sha256": quality["manifest_sha256"],
        "repair_manifest_sha256": quality["repair_manifest_sha256"],
        "sources": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources
        },
        "exchange_filters_status": "ASSUMED_NOT_VERIFIED",
        "parameters_tuned": False,
        "live_execution_allowed": False,
    }
    (args.output / "run_manifest.json").write_text(
        json.dumps(run_manifest, indent=2), encoding="utf-8"
    )
    (args.output / "REPORT.md").write_text(report(results, quality, contract), encoding="utf-8")
    print(f"Report written to {args.output.name}/REPORT.md")


if __name__ == "__main__":
    main()
