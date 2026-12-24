# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""Audit monthly timelines and repair gaps only from checksum-verified official daily files."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.research.archive import epoch, month_bounds  # noqa: E402


def rows(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as raw:
        return [
            r for r in csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig")) if r[0].isdigit()
        ]


def main() -> None:
    folder = ROOT / "data/research/sol_sweep"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    requests = []
    audit = []
    for entry in manifest["files"]:
        if entry["kind"] == "fundingRate":
            continue
        path = folder / entry["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Checksum mismatch")
        data = rows(path)
        actual = [epoch(r[0]) for r in data]
        start, end = month_bounds(entry["month"])
        missing = sorted(set(range(start, end, 60)) - set(actual))
        if len(set(actual)) != len(actual) or actual != sorted(actual):
            raise ValueError(f"Duplicate/unordered data requires manual review: {path}")
        audit.append(
            {
                "kind": entry["kind"],
                "month": entry["month"],
                "rows": len(actual),
                "missing_minutes": len(missing),
            }
        )
        for date in sorted({datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d") for t in missing}):
            needed = [
                t for t in missing if datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d") == date
            ]
            requests.append((entry["kind"], date, needed))
        if missing:
            print(f"GAP {entry['kind']} {entry['month']}: {len(missing)} minutes", flush=True)
    (folder / "gap_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    if "--audit-only" in sys.argv:
        print(f"Daily files needed: {len(requests)}")
        return
    repairs = []
    unresolved = []
    with httpx.Client(timeout=60) as client:
        for kind, date, needed in requests:
            name = f"SOLUSDT-1m-{date}.zip"
            url = f"https://data.binance.vision/data/futures/um/daily/{kind}/SOLUSDT/1m/{name}"
            target = folder / "daily_repairs" / kind / name
            target.parent.mkdir(parents=True, exist_ok=True)
            checksum = client.get(url + ".CHECKSUM")
            checksum.raise_for_status()
            expected = checksum.text.split()[0]
            if not target.exists():
                response = client.get(url)
                response.raise_for_status()
                if hashlib.sha256(response.content).hexdigest() != expected:
                    raise ValueError("Daily checksum mismatch")
                target.write_bytes(response.content)
            if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                raise ValueError("Cached daily checksum mismatch")
            selected = {epoch(row[0]): row for row in rows(target)}
            remaining = set(needed) - selected.keys()
            if remaining:
                unresolved.append(
                    {"kind": kind, "date": date, "timestamps": sorted(remaining), "source_url": url}
                )
                print(f"Unresolved {kind} {date}: {len(remaining)} minutes", flush=True)
                needed = sorted(set(needed) - remaining)
            if not needed:
                continue
            repairs.append(
                {
                    "kind": kind,
                    "date": date,
                    "source_url": url,
                    "path": str(target.relative_to(folder)),
                    "sha256": expected,
                    "timestamps": needed,
                    "verified_at": datetime.now(UTC).isoformat(),
                }
            )
            print(f"Repaired {kind} {date}: {len(needed)} minutes", flush=True)
    (folder / "repairs.json").write_text(json.dumps(repairs, indent=2), encoding="utf-8")
    (folder / "unresolved_gaps.json").write_text(json.dumps(unresolved, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
