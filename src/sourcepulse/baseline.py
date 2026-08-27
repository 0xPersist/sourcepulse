"""Per-source baselines: cadence and volume profiles from historical logs.

Statistics are deliberately robust (median and MAD, gap percentiles)
so one outage in the training window does not poison the profile.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

BASELINE_VERSION = 1


def _median(values: list[float]) -> float:
    values = sorted(values)
    n = len(values)
    mid = n // 2
    return values[mid] if n % 2 else (values[mid - 1] + values[mid]) / 2


def _percentile(values: list[float], pct: float) -> float:
    values = sorted(values)
    if not values:
        return 0.0
    idx = min(len(values) - 1, max(0, round(pct / 100 * (len(values) - 1))))
    return values[idx]


@dataclass
class SourceProfile:
    events: int
    first_seen: float          # epoch seconds, UTC
    last_seen: float
    p50_gap: float             # seconds between consecutive events
    p95_gap: float
    max_gap: float
    median_hourly: float       # events per active hour
    active_hours: int          # distinct UTC hours with any events

    def to_dict(self) -> dict:
        return asdict(self)


def build_profiles(events) -> dict[str, SourceProfile]:
    """events: iterable of (datetime, source)."""
    per_source: dict[str, list[float]] = {}
    for ts, src in events:
        per_source.setdefault(src, []).append(ts.timestamp())

    profiles: dict[str, SourceProfile] = {}
    for src, stamps in per_source.items():
        stamps.sort()
        gaps = [b - a for a, b in zip(stamps, stamps[1:]) if b > a]
        hours: dict[int, int] = {}
        for s in stamps:
            bucket = int(s // 3600)
            hours[bucket] = hours.get(bucket, 0) + 1
        hourly_counts = [float(c) for c in hours.values()]
        profiles[src] = SourceProfile(
            events=len(stamps),
            first_seen=stamps[0],
            last_seen=stamps[-1],
            p50_gap=_median(gaps) if gaps else 0.0,
            p95_gap=_percentile(gaps, 95) if gaps else 0.0,
            max_gap=max(gaps) if gaps else 0.0,
            median_hourly=_median(hourly_counts) if hourly_counts else 0.0,
            active_hours=len(hours),
        )
    return profiles


def save_baseline(path: Path, profiles: dict[str, SourceProfile],
                  built_at: datetime) -> None:
    payload = {
        "version": BASELINE_VERSION,
        "built_at": built_at.astimezone(timezone.utc).isoformat(),
        "sources": {src: p.to_dict() for src, p in sorted(profiles.items())},
    }
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n")


def load_baseline(path: Path) -> dict[str, SourceProfile]:
    payload = json.loads(path.read_text())
    if payload.get("version") != BASELINE_VERSION:
        raise ValueError(f"unsupported baseline version in {path}")
    return {src: SourceProfile(**data)
            for src, data in payload["sources"].items()}
