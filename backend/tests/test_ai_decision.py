from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.domain.trading import AiDecisionState
from app.services.ai_decision import AiDecisionError, AiDecisionService


def _write_run(root: Path) -> str:
    run_id = "SOL_20260913_173842"
    folder = root / ".local" / "results" / "reports" / run_id
    (folder / "2_research").mkdir(parents=True)
    (folder / "3_trading").mkdir()
    (folder / "4_risk").mkdir()
    (folder / "5_portfolio").mkdir()
    (folder / "1_analysts").mkdir()
    for path in (
        folder / "1_analysts" / "market.md",
        folder / "2_research" / "bull.md",
        folder / "2_research" / "bear.md",
        folder / "3_trading" / "trader.md",
        folder / "4_risk" / "neutral.md",
        folder / "5_portfolio" / "decision.md",
    ):
        path.write_text(path.stem, encoding="utf-8")
    (folder / "complete_report.md").write_text("# report", encoding="utf-8")
    receipt = {
        "status": "completed",
        "date_utc": "2026-09-13",
        "source": "OKX SOL-USDT-SWAP 1Dutc",
        "decision": "Hold",
        "models": ["quick", "deep"],
        "elapsed_seconds": 310,
        "usage": {"tokens_in": 100, "tokens_out": 50},
        "tool_requests": [
            {
                "name": "TraderProposal",
                "args": {
                    "action": "Buy",
                    "entry_price": 100,
                    "stop_loss": 94,
                    "position_sizing": "5%",
                },
            },
            {
                "name": "PortfolioDecision",
                "args": {
                    "rating": "Overweight",
                    "executive_summary": "summary",
                    "investment_thesis": "thesis",
                    "price_target": 112,
                    "time_horizon": "1-4 weeks",
                },
            },
        ],
    }
    (folder / "run_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    return run_id


def test_snapshot_normalizes_latest_decision(tmp_path: Path) -> None:
    run_id = _write_run(tmp_path)
    service = AiDecisionService(tmp_path)

    snapshot = service.snapshot()

    assert snapshot.available is False
    assert snapshot.state is AiDecisionState.UNAVAILABLE
    assert snapshot.latest is not None
    assert snapshot.latest.run_id == run_id
    assert snapshot.latest.rating == "Overweight"
    assert snapshot.latest.risk_level == "MEDIUM"
    assert snapshot.latest.tokens_in + snapshot.latest.tokens_out == 150


def test_report_rejects_path_traversal_and_loads_sections(tmp_path: Path) -> None:
    run_id = _write_run(tmp_path)
    service = AiDecisionService(tmp_path)

    report = service.report(run_id)
    assert report.complete_report == "# report"
    assert report.sections["bull"] == "bull"

    with pytest.raises(AiDecisionError, match="AI_REPORT_ID_INVALID"):
        service.report("../.env")
