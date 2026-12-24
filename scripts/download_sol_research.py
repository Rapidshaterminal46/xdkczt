# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""Download checksum-verified official SOL futures archives to the workspace."""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://data.binance.vision/data/futures/um/monthly"


def months(start: str, end: str) -> list[str]:
    year, month = map(int, start.split("-"))
    result = []
    while f"{year:04d}-{month:02d}" <= end:
        result.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return result


def download_one(item: tuple[str, str], output: Path) -> dict:
    kind, month = item
    if kind == "fundingRate":
        filename = f"SOLUSDT-fundingRate-{month}.zip"
        url = f"{BASE}/{kind}/SOLUSDT/{filename}"
    else:
        filename = f"SOLUSDT-1m-{month}.zip"
        url = f"{BASE}/{kind}/SOLUSDT/1m/{filename}"
    target = output / kind / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        checksum = client.get(url + ".CHECKSUM")
        checksum.raise_for_status()
        expected = checksum.text.split()[0].lower()
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            raise ValueError(f"Invalid checksum: {url}")
        if not target.exists():
            response = client.get(url)
            response.raise_for_status()
            content = response.content
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(f"Checksum mismatch: {url}")
            target.write_bytes(content)
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Cached archive changed upstream; preserve and inspect: {target}")
        target.with_suffix(".zip.CHECKSUM").write_text(checksum.text, encoding="utf-8")
    print(f"Verified {kind} {month}", flush=True)
    return {
        "kind": kind,
        "month": month,
        "source_url": url,
        "path": str(target.relative_to(output)),
        "sha256": actual,
        "bytes": target.stat().st_size,
        "verified_at_utc": datetime.now(UTC).isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2024-08")
    parser.add_argument("--end", default="2026-08")
    parser.add_argument("--output", type=Path, default=ROOT / "data/research/sol_sweep")
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "data"):
        raise SystemExit("Downloads must remain inside this project's data directory")
    kinds = ("klines", "markPriceKlines", "fundingRate")
    tasks = [(kind, month) for month in months(args.start, args.end) for kind in kinds]
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda item: download_one(item, output), tasks))
    manifest = {
        "source": "BINANCE_USDM_OFFICIAL_ARCHIVE",
        "symbol": "SOLUSDT",
        "interval": "1m",
        "start_month": args.start,
        "end_month": args.end,
        "files": records,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Complete: {len(records)} files; {sum(r['bytes'] for r in records)} bytes")


if __name__ == "__main__":
    main()
