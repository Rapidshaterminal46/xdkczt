# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.persistence.database import Database  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Export normalized SOLUSDT replay data")
    parser.add_argument("--database", type=Path, default=Path("data/runtime/paper_local.db"))
    parser.add_argument("--output", type=Path, default=Path("data/replay/solusdt.json"))
    parser.add_argument("--source", default=None)
    args = parser.parse_args()

    database = Database(args.database)
    snapshot = database.load_latest_market_snapshot("SOLUSDT")
    if snapshot is None:
        raise SystemExit("No SOLUSDT market snapshot is available")
    source = args.source or snapshot.source
    evaluation_eligible = not source.startswith(("SYNTHETIC", "HISTORICAL_REPLAY:SYNTHETIC"))
    payload = {
        "schema_version": 1,
        "origin_source": source,
        "evaluation_eligible": evaluation_eligible,
        "server_time": snapshot.source_time.isoformat(),
        "snapshot": snapshot.model_dump(mode="json"),
        "klines": {
            interval: [
                item.model_dump(mode="json")
                for item in database.load_closed_klines(
                    symbol="SOLUSDT",
                    interval=interval,
                    source=source,
                    limit=5000,
                )
            ]
            for interval in ("1h", "4h")
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    eligibility = "eligible" if evaluation_eligible else "practice-only"
    print(f"Replay exported to {args.output} ({eligibility})")


if __name__ == "__main__":
    main()
