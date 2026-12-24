# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from threading import RLock, Thread

from app.domain.trading import (
    AiDecisionHistoryItem,
    AiDecisionReport,
    AiDecisionResult,
    AiDecisionSnapshot,
    AiDecisionState,
)


class AiDecisionError(RuntimeError):
    pass


class AiDecisionService:
    """Runs TradingAgents behind a small, read-only decision interface."""

    def __init__(self, trading_agents_root: Path) -> None:
        self.root = trading_agents_root.resolve()
        self.python = self.root / ".venv" / "Scripts" / "python.exe"
        self.launcher = self.root / ".local" / "run_tradingagents.py"
        self.reports_root = self.root / ".local" / "results" / "reports"
        self._lock = RLock()
        self._process: subprocess.Popen[str] | None = None
        self._state = AiDecisionState.IDLE
        self._phase = "等待开始"
        self._progress = 0
        self._started_at: datetime | None = None
        self._error: str | None = None
        self._logs: list[str] = []

    @property
    def available(self) -> bool:
        return self.python.is_file() and self.launcher.is_file()

    def snapshot(self) -> AiDecisionSnapshot:
        with self._lock:
            state = self._state if self.available else AiDecisionState.UNAVAILABLE
            phase = self._phase if self.available else "TradingAgents 尚未安装"
            return AiDecisionSnapshot(
                available=self.available,
                state=state,
                phase=phase,
                progress=self._progress,
                started_at=self._started_at,
                error=self._error,
                logs=tuple(self._logs[-80:]),
                latest=self._latest_result(),
                history=tuple(self._history()),
            )

    def start(self) -> AiDecisionSnapshot:
        with self._lock:
            if not self.available:
                raise AiDecisionError("TRADINGAGENTS_NOT_INSTALLED")
            if self._process is not None:
                raise AiDecisionError("AI_ANALYSIS_ALREADY_RUNNING")
            self._state = AiDecisionState.RUNNING
            self._phase = "检查行情和模型配置"
            self._progress = 3
            self._started_at = datetime.now(UTC)
            self._error = None
            self._logs = []
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                self._process = subprocess.Popen(
                    [str(self.python), str(self.launcher), "--sol"],
                    cwd=self.root,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=flags,
                )
            except OSError as exc:
                self._state = AiDecisionState.FAILED
                self._phase = "启动失败"
                self._error = str(exc)
                self._process = None
                raise AiDecisionError("AI_ANALYSIS_START_FAILED") from exc
            Thread(target=self._watch, daemon=True, name="tradingagents-decision").start()
        return self.snapshot()

    def stop(self) -> AiDecisionSnapshot:
        with self._lock:
            process = self._process
            if process is None:
                raise AiDecisionError("AI_ANALYSIS_NOT_RUNNING")
            process.terminate()
            self._state = AiDecisionState.STOPPED
            self._phase = "已手动停止"
            self._error = None
        return self.snapshot()

    def close(self) -> None:
        with self._lock:
            process = self._process
            if process is not None:
                process.terminate()

    def report(self, run_id: str) -> AiDecisionReport:
        if not re.fullmatch(r"SOL_\d{8}_\d{6}", run_id):
            raise AiDecisionError("AI_REPORT_ID_INVALID")
        folder = (self.reports_root / run_id).resolve()
        if folder.parent != self.reports_root.resolve() or not folder.is_dir():
            raise AiDecisionError("AI_REPORT_NOT_FOUND")
        complete = folder / "complete_report.md"
        if not complete.is_file():
            raise AiDecisionError("AI_REPORT_NOT_FOUND")
        section_files = {
            "market": folder / "1_analysts" / "market.md",
            "bull": folder / "2_research" / "bull.md",
            "bear": folder / "2_research" / "bear.md",
            "research_manager": folder / "2_research" / "manager.md",
            "trader": folder / "3_trading" / "trader.md",
            "aggressive": folder / "4_risk" / "aggressive.md",
            "conservative": folder / "4_risk" / "conservative.md",
            "neutral": folder / "4_risk" / "neutral.md",
            "portfolio": folder / "5_portfolio" / "decision.md",
        }
        sections = {
            key: path.read_text(encoding="utf-8")
            for key, path in section_files.items()
            if path.is_file()
        }
        return AiDecisionReport(
            run_id=run_id,
            complete_report=complete.read_text(encoding="utf-8"),
            sections=sections,
        )

    def _watch(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        for line in process.stdout:
            self._record_line(line.rstrip())
        code = process.wait()
        with self._lock:
            if self._state is not AiDecisionState.STOPPED:
                self._state = AiDecisionState.COMPLETED if code == 0 else AiDecisionState.FAILED
                self._phase = "分析完成" if code == 0 else "运行失败，请查看错误信息"
                self._progress = 100 if code == 0 else self._progress
                if code != 0:
                    self._error = self._logs[-1] if self._logs else f"PROCESS_EXIT_{code}"
            self._process = None

    def _record_line(self, line: str) -> None:
        if not line:
            return
        with self._lock:
            self._logs.append(line)
            if len(self._logs) > 200:
                self._logs = self._logs[-200:]
            if "行情通过" in line:
                self._phase, self._progress = "行情和指标检查通过", 12
            elif "模型认证" in line:
                self._phase, self._progress = "模型认证通过", 18
            elif "模型调用" in line:
                match = re.search(r"第\s*(\d+)\s*次", line)
                number = int(match.group(1)) if match else 1
                self._phase = f"多智能体分析中 · 第 {number} 次模型调用"
                self._progress = min(92, 18 + number * 7)
            elif "完整分析完成" in line:
                self._phase, self._progress = "报告生成完成", 100

    def _receipt_paths(self) -> list[Path]:
        if not self.reports_root.is_dir():
            return []
        return sorted(
            self.reports_root.glob("SOL_*/run_receipt.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )

    def _latest_result(self) -> AiDecisionResult | None:
        for path in self._receipt_paths():
            result = self._parse_receipt(path)
            if result is not None:
                return result
        return None

    def _history(self) -> list[AiDecisionHistoryItem]:
        items: list[AiDecisionHistoryItem] = []
        for path in self._receipt_paths()[:20]:
            result = self._parse_receipt(path)
            if result is None:
                continue
            items.append(
                AiDecisionHistoryItem(
                    run_id=result.run_id,
                    completed_at=result.completed_at,
                    rating=result.rating,
                    source=result.source,
                    elapsed_seconds=result.elapsed_seconds,
                    tokens_total=result.tokens_in + result.tokens_out,
                )
            )
        return items

    @staticmethod
    def _decimal(value: object) -> Decimal | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None

    def _parse_receipt(self, path: Path) -> AiDecisionResult | None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if payload.get("status") != "completed":
            return None
        calls = payload.get("tool_requests") or []
        structured = {
            item.get("name"): item.get("args", {})
            for item in calls
            if isinstance(item, dict) and isinstance(item.get("args"), dict)
        }
        trader = structured.get("TraderProposal", {})
        portfolio = structured.get("PortfolioDecision", {})
        research = structured.get("ResearchPlan", {})
        rating = str(portfolio.get("rating") or payload.get("decision") or "REVIEW")
        action = str(trader.get("action") or rating)
        entry = self._decimal(trader.get("entry_price"))
        stop = self._decimal(trader.get("stop_loss"))
        risk_level = "REVIEW"
        if action.lower() == "hold":
            risk_level = "OBSERVE"
        elif entry and stop and entry > 0:
            stop_pct = abs(entry - stop) / entry * Decimal("100")
            risk_level = "HIGH" if stop_pct >= 8 else "MEDIUM" if stop_pct >= 4 else "LOW"
        folder = path.parent
        evidence = tuple(
            name
            for name, relative in {
                "market": "1_analysts/market.md",
                "bull": "2_research/bull.md",
                "bear": "2_research/bear.md",
                "trader": "3_trading/trader.md",
                "risk": "4_risk/neutral.md",
                "portfolio": "5_portfolio/decision.md",
            }.items()
            if (folder / relative).is_file()
        )
        date_text = str(payload.get("date_utc") or "")
        try:
            completed_at = datetime.fromisoformat(date_text).replace(tzinfo=UTC)
        except ValueError:
            completed_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        usage = payload.get("usage") or {}
        return AiDecisionResult(
            run_id=folder.name,
            completed_at=completed_at,
            source=str(payload.get("source") or "UNKNOWN"),
            rating=rating,
            action=action,
            executive_summary=str(
                portfolio.get("executive_summary")
                or research.get("rationale")
                or "完整报告已生成，请查看证据详情。"
            ),
            investment_thesis=str(
                portfolio.get("investment_thesis")
                or trader.get("reasoning")
                or research.get("strategic_actions")
                or ""
            ),
            entry_price=entry,
            stop_loss=stop,
            target_price=self._decimal(portfolio.get("price_target")),
            position_sizing=(
                str(trader["position_sizing"]) if trader.get("position_sizing") else None
            ),
            time_horizon=(
                str(portfolio["time_horizon"]) if portfolio.get("time_horizon") else None
            ),
            risk_level=risk_level,
            data_completeness=(
                "PARTIAL"
                if {"market", "bull", "bear", "trader", "risk", "portfolio"}
                <= set(evidence)
                else "LIMITED"
            ),
            models=tuple(str(item) for item in payload.get("models") or []),
            elapsed_seconds=self._decimal(payload.get("elapsed_seconds")),
            tokens_in=int(usage.get("tokens_in") or 0),
            tokens_out=int(usage.get("tokens_out") or 0),
            evidence_available=evidence,
        )
