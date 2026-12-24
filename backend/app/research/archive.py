"""Strict loader for the official archive manifest used by the sweep experiment."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from app.research.sweep import Bars


def epoch(value: str, *, funding: bool = False) -> int:
    stamp = int(value)
    if stamp >= 10**15:
        stamp //= 1000
    if funding:
        # Settlement records can be a few milliseconds after the scheduled boundary.
        # Retain originals in archives; use the containing minute in this bar simulation.
        return stamp // 60000 * 60
    if stamp % 1000:
        raise ValueError("Expected an exact second")
    return stamp // 1000


def month_bounds(month: str) -> tuple[int, int]:
    year, m = map(int, month.split("-"))
    start = datetime(year, m, 1, tzinfo=UTC)
    end = datetime(year + (m == 12), 1 if m == 12 else m + 1, 1, tzinfo=UTC)
    return int(start.timestamp()), int(end.timestamp())


def load_archives(folder: Path) -> tuple[Bars, Bars, dict[int, float], dict]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest["symbol"] != "SOLUSDT" or manifest["source"] != "BINANCE_USDM_OFFICIAL_ARCHIVE":
        raise ValueError("Wrong dataset")
    bars = {"klines": Bars(), "markPriceKlines": Bars()}
    funding: dict[int, float] = {}
    quality = []
    funding_intervals = {}
    repairs_path = folder / "repairs.json"
    repair_entries = (
        json.loads(repairs_path.read_text(encoding="utf-8")) if (repairs_path.exists()) else []
    )
    repair_rows: dict[tuple[str, str], list[list[str]]] = {}
    for repair in repair_entries:
        path = (folder / repair["path"]).resolve()
        if not path.is_relative_to(folder.resolve()):
            raise ValueError("Repair path escapes data directory")
        if hashlib.sha256(path.read_bytes()).hexdigest() != repair["sha256"]:
            raise ValueError("Repair archive checksum mismatch")
        needed = set(repair["timestamps"])
        with zipfile.ZipFile(path) as archive:
            if len(archive.namelist()) != 1:
                raise ValueError("Unexpected repair archive")
            with archive.open(archive.namelist()[0]) as raw:
                selected = [
                    r
                    for r in csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                    if r[0].isdigit() and epoch(r[0]) in needed
                ]
        if len(selected) != len(needed):
            raise ValueError("Repair data incomplete or duplicate")
        key = (repair["kind"], repair["date"][:7])
        repair_rows.setdefault(key, []).extend(selected)
    for entry in sorted(manifest["files"], key=lambda e: (e["month"], e["kind"])):
        path = (folder / entry["path"]).resolve()
        if not path.is_relative_to(folder.resolve()):
            raise ValueError("Manifest path escapes data directory")
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Archive checksum mismatch: {path.name}")
        if entry["kind"] == "markPriceKlines" and entry["month"] == "2024-08":
            # Only contract candles warm up indicators; no position exists this month.
            # Two mark minutes are absent even in official daily files: do not fabricate them.
            quality.append(
                {
                    "path": entry["path"],
                    "sha256": entry["sha256"],
                    "excluded_unused_warmup_mark_data": True,
                }
            )
            continue
        start, end = month_bounds(entry["month"])
        count = 0
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != 1 or not names[0].endswith(".csv"):
                raise ValueError("Expected a single CSV per archive")
            with archive.open(names[0]) as raw:
                rows = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                header = next(rows)
                if header[0].isdigit():
                    from itertools import chain

                    rows = chain([header], rows)
                elif entry["kind"] == "fundingRate":
                    if header != ["calc_time", "funding_interval_hours", "last_funding_rate"]:
                        raise ValueError(f"Unexpected funding schema: {header}")
                elif header[:6] != ["open_time", "open", "high", "low", "close", "volume"]:
                    raise ValueError(f"Unexpected kline schema: {header}")
                extra = repair_rows.get((entry["kind"], entry["month"]), [])
                if extra:
                    original = list(rows)
                    original_times = [epoch(r[0]) for r in original]
                    if any(
                        b <= a for a, b in zip(original_times, original_times[1:], strict=False)
                    ):
                        raise ValueError("Original monthly data unordered or duplicate")
                    if set(original_times).intersection(epoch(r[0]) for r in extra):
                        raise ValueError("Repair must not replace existing monthly rows")
                    rows = sorted(original + extra, key=lambda r: epoch(r[0]))
                for row in rows:
                    time = epoch(row[0], funding=entry["kind"] == "fundingRate")
                    if not start <= time < end:
                        raise ValueError("Timestamp outside archive month")
                    if entry["kind"] == "fundingRate":
                        if time in funding:
                            raise ValueError("Duplicate funding timestamp")
                        rate, interval = float(row[2]), float(row[1])
                        if not math.isfinite(rate) or not 0 < interval <= 24 or time % 60:
                            raise ValueError("Invalid funding event")
                        funding[time] = rate
                        funding_intervals[time] = int(interval * 3600)
                    else:
                        if time != start + count * 60:
                            raise ValueError(f"Minute gap/duplicate: {path.name} at {time}")
                        # Official kline end is inclusive, one millisecond before next bar.
                        close_stamp = int(row[6])
                        if close_stamp >= 10**15:
                            close_stamp //= 1000
                        if close_stamp != (time + 60) * 1000 - 1:
                            raise ValueError("Unexpected kline close timestamp")
                        bars[entry["kind"]].append(time, *(float(x) for x in row[1:6]))
                    count += 1
        if entry["kind"] != "fundingRate" and count != (end - start) // 60:
            raise ValueError(f"Incomplete month: {path.name}")
        quality.append({"path": entry["path"], "rows": count, "sha256": entry["sha256"]})
    times = sorted(funding)
    for previous, current in zip(times, times[1:], strict=False):
        if current - previous != funding_intervals[current]:
            raise ValueError(f"Funding gap or interval transition requires review at {current}")
    contract, mark = bars["klines"], bars["markPriceKlines"]
    if not mark.time or contract.since(mark.time[0]).time != mark.time:
        raise ValueError("Mark/contract coverage mismatch")
    if not times or times[0] - contract.time[0] > funding_intervals[times[0]]:
        raise ValueError("Funding starts too late")
    if contract.time[-1] + 60 - times[-1] > funding_intervals[times[-1]]:
        raise ValueError("Funding ends too early")
    return (
        contract,
        mark,
        funding,
        {
            "manifest_sha256": hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest(),
            "contract_minutes": len(contract),
            "mark_minutes": len(mark),
            "funding_events": len(funding),
            "files": quality,
            "missing_minutes": 0,
            "duplicate_minutes": 0,
            "unresolved_unused_warmup_mark_minutes": 2,
            "repaired_minutes": sum(len(r["timestamps"]) for r in repair_entries),
            "repair_manifest_sha256": hashlib.sha256(repairs_path.read_bytes()).hexdigest()
            if repairs_path.exists()
            else None,
        },
    )
