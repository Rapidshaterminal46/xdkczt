# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
"""Replay the frozen retest V1 against already-seen history; never enable live orders."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.research.archive import load_archives  # noqa: E402
from app.research.retest import generate_retests, simulate_retests  # noqa: E402
from app.research.sweep import Config  # noqa: E402


def save_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
    )


def save_csv(path, rows):
    if rows:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def stamp(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def report(results, audit, quality):
    lines = [
        "# SOL 顺势回踩确认 V1：模拟验证结果",
        "",
        "**这是已看过历史的离线诊断，不是独立样本外成绩、实时前向模拟或实盘建议。**",
        "",
        "本次没有调用 AI 逐笔判断，只测试已冻结规则；未改变应用里的任何账户或策略。",
        "第一版 sweep 的结果保持原样。此次明确加入小周期突破、首次回踩、净2R及2小时退出。",
        "",
        "## 数据和假设",
        "",
        f"- 数据校验：{quality['contract_minutes']:,}根合约分钟线，"
        f"{quality['mark_minutes']:,}根标记价分钟线，{quality['funding_events']:,}次资金费。",
        "- 2024-08只预热；正式区间2024-09至2026-08。两处旧归档缺口处理沿用原审计："
        "不用预热月缺失的标记价，2026-06-29用已校验官方日度标记价修复；正式区间无缺口。",
        "- 基准：30U，单笔计划风险0.5%，最多2倍杠杆，每UTC日最多2笔，最长持仓120分钟。",
        "- 基准确认延迟1分钟；手续费每边假设0.05%，每次不利滑点假设0.10%。",
        "- 最小金额5U、最小量/步长0.1 SOL、价格步长0.001均未核实，不是币安真实规则声明。",
        "- 止盈和止损按标记价触发，合约价估算成交；同分钟双触发按止损先发生。",
        "- 所有场景预先确定，不根据成绩调参；不同成本/延迟会改变成交笔数。",
        "",
        "## 全部场景",
        "",
        "| 场景 | 成交笔数 | 期末U | 净盈亏U | 胜率 | 最大回撤 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, result in results.items():
        s = result.summary
        win = "—" if s["win_rate_pct"] is None else f"{s['win_rate_pct']:.1f}%"
        lines.append(
            f"| {name} | {s['trades']} | {s['final_equity']:.4f} | "
            f"{s['net_pnl']:+.4f} | {win} | {s['max_drawdown_pct']:.2f}% |"
        )
    main = results["后一年_基准"]
    s = main.summary
    lines += ["", "## 如何解读", ""]
    if s["trades"] == 0:
        lines.append("基准没有可成交样本，不能判断盈利能力；应先查规则门槛和小账户可执行性。")
    elif s["unsupported_margin_alert"]:
        lines.append("出现未完整建模的低保证金边界，不能据此评价策略安全性或盈利能力。")
    elif s["net_pnl"] <= 0:
        lines.append("基准仍未呈现扣成本后的盈利优势，不支持投入真钱或开启自动实盘。")
    else:
        lines.append(
            "基准历史净收益为正，但这段历史已看过，不能作为独立盈利证据；只支持继续新数据模拟。"
        )
    if s["trades"] < 100:
        lines.append("基准成交不足100笔，样本有限；即使达到100笔也不自动证明有效。")
    lines += [
        f"- 后一年手续费合计{s['fees']:.4f}U；资金费净支出{s['funding_cost']:.4f}U（负数为收入）。",
        f"- 滑点归因{s['slippage_cost_already_in_pnl']:.4f}U已经计入成交价，不得重复扣除。",
        f"- 最长连亏{s['max_losing_streak']}笔；超过计划风险预算{s['entry_budget_overruns']}笔。",
        f"- 退出原因：{json.dumps(s['exit_reasons'], ensure_ascii=False)}。",
        f"- 分钟最差权益保守边界{s['adverse_minute_equity_floor']:.4f}U，"
        "可能包括已退出后的分钟内波动。",
        "",
        "## 后一年计划为何没有成交",
        "",
    ]
    labels = {
        "ENTERED": "成交",
        "OUTSIDE_RETEST_BAND": "批准时成交价已离开回踩带",
        "NET_REWARD_BELOW_2R": "扣成本后的目标利润不足止损损失2倍",
        "BELOW_EXCHANGE_MINIMUM": "低于假设最小下单要求",
        "NO_KNOWN_TARGET": "没有已知有效目标",
        "SETUP_WHILE_HOLDING": "已有持仓或形态在持仓期间形成",
        "DAILY_TRADE_LIMIT": "当日达到两笔限制",
        "DIRECTION_CHANGED_BEFORE_APPROVAL": "批准前方向失效",
        "INVALIDATED_WHILE_WAITING": "等待确认时再次跌破/突破扫单极值",
        "MARK_OUTSIDE_PROTECTION": "标记价已在保护价范围外",
        "PLAN_EXPIRED": "计划过期",
        "APPROVAL_AFTER_SAMPLE": "批准时间超出样本末尾",
    }
    for reason, count in main.rejections.items():
        lines.append(f"- {labels.get(reason, reason)}：{count}次。")
    lines += ["", "## 后一年形态筛选（到达入场计划之前）", ""]
    counts = Counter(
        a["status"] for a in audit if stamp("2025-09-01") <= a["start"] < stamp("2026-09-01")
    )
    setup_labels = {
        "READY": "完成首次回踩，产生计划",
        "BREAK_EXPIRED": "未在15分钟内确认突破",
        "RETEST_EXPIRED": "突破后10分钟内没有回踩",
        "FIRST_RETEST_FAILED": "第一次回踩收盘未守住",
        "SWEEP_EXTREME_BROKEN": "等待中再次穿过极值",
        "DIRECTION_CHANGED": "方向条件不再满足",
    }
    for reason, count in counts.items():
        lines.append(f"- {setup_labels.get(reason, reason)}：{count}次。")
    lines += ["", "## 后一年月度权益", "", "| 月份 | 月末U | 月盈亏U |", "|---|---:|---:|"]
    monthly = {}
    for d in main.daily:
        m = monthly.setdefault(d["date"][:7], {"pnl": 0.0})
        m["pnl"] += d["pnl"]
        m["equity"] = d["equity"]
    for month, m in monthly.items():
        lines.append(f"| {month} | {m['equity']:.4f} | {m['pnl']:+.4f} |")
    lines += [
        "",
        "## 尚未验证与下一步",
        "",
        "- 没有验证AI选单能力，也没有自动启动持续监控；历史模拟不等于实时运行。",
        "- 未测实际订单簿成交、真实人工确认速度、真实费率/下单门槛、完整强平/ADL、AI费用。",
        "- 缩小滑点或提高本金后出现更好成绩，也不能据此认为原30U实盘可盈利。",
        "- 应保留本次结果；后续任何规则修改需独立版本，不把同段历史再包装成样本外。",
        "- 新行情的前向验证需要可靠币安只读实时数据；未连接前不得称已开始实时模拟。",
        "",
        "协议：SOL_RETEST_RESEARCH_SPEC.md；本目录包含信号、形态审计、逐笔、每日权益及哈希清单。",
        "",
        "数据来源：https://github.com/binance/binance-public-data",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/research/sol_sweep")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    created = datetime.now(UTC)
    output = args.output or ROOT / "outputs" / f"sol_retest_v1_{created:%Y%m%dT%H%M%S%fZ}"
    output.mkdir(parents=True, exist_ok=False)
    sources = [
        ROOT / "SOL_RETEST_RESEARCH_SPEC.md",
        Path(__file__),
        ROOT / "backend/app/research/retest.py",
        ROOT / "backend/app/research/sweep.py",
        ROOT / "backend/app/research/archive.py",
        ROOT / "backend/tests/test_retest_research.py",
    ]
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    cfg = Config(delay_minutes=1)
    scenarios = {
        "前一年_基准": ("2024-09-01", "2025-09-01", cfg),
        "后一年_基准": ("2025-09-01", "2026-09-01", cfg),
        "连续两年_基准": ("2024-09-01", "2026-09-01", cfg),
    }
    for label, changed in {
        "立即确认": replace(cfg, delay_minutes=0),
        "确认等待3分钟": replace(cfg, delay_minutes=3),
        "滑点0.05%": replace(cfg, slippage=0.0005),
        "滑点0.20%": replace(cfg, slippage=0.002),
        "最小金额10U": replace(cfg, minimum_notional=10),
        "最小金额20U": replace(cfg, minimum_notional=20),
        "数量步长0.01": replace(cfg, quantity_step=0.01, minimum_quantity=0.01),
    }.items():
        scenarios[f"后一年_{label}"] = ("2025-09-01", "2026-09-01", changed)
    manifest = {
        "created_at_utc": created.isoformat(),
        "sources": hashes,
        "evidence": "PREVIOUSLY_SEEN_HISTORY_DIAGNOSTIC_ONLY",
        "live_execution_allowed": False,
        "ai_calls": 0,
        "parameters_tuned": False,
        "scenarios": {
            k: {
                "start": a,
                "end": b,
                "execution": {x: y for x, y in asdict(c).items() if x != "daily_loss_fraction"},
            }
            for k, (a, b, c) in scenarios.items()
        },
    }
    save_json(output / "run_manifest.json", manifest)
    print("Protocol and scenarios frozen; auditing cached archives.", flush=True)
    contract, mark, funding, quality = load_archives(args.data)
    save_json(output / "data_quality.json", quality)
    manifest.update(
        dataset_manifest_sha256=quality["manifest_sha256"],
        repair_manifest_sha256=quality["repair_manifest_sha256"],
    )
    save_json(output / "run_manifest.json", manifest)
    print("Archives verified; generating causal setup transitions.", flush=True)
    signals, audit, context = generate_retests(contract)
    save_json(output / "signals.json", [asdict(s) for s in signals])
    save_csv(output / "setup_audit.csv", audit)
    print(f"Ready plans: {len(signals)}; completed setups: {len(audit)}", flush=True)
    execution = contract.since(mark.time[0])
    results = {}
    for n, (name, (a, b, config)) in enumerate(scenarios.items(), 1):
        result = simulate_retests(
            execution, mark, funding, signals, context, stamp(a), stamp(b), config
        )
        results[name] = result
        save_csv(output / f"scenario_{n:02}_trades.csv", result.trades)
        save_csv(output / f"scenario_{n:02}_daily.csv", result.daily)
        s = result.summary
        print(
            f"Scenario {n}: trades={s['trades']}; equity={s['final_equity']:.4f}; "
            f"DD={s['max_drawdown_pct']:.2f}%",
            flush=True,
        )
    save_json(output / "results.json", {k: asdict(v) for k, v in results.items()})
    (output / "REPORT.md").write_text(report(results, audit, quality), encoding="utf-8")
    print(f"REPORT={output / 'REPORT.md'}", flush=True)


if __name__ == "__main__":
    main()
