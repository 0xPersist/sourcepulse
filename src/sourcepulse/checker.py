"""Detection: compare current activity against the baseline.

Three alert classes:
- silent:   a baselined source has exceeded its expected maximum gap
- degraded: a source is still talking, but at a fraction of its
            baseline rate over the recent window
- new:      a source is emitting events but has no baseline (informational;
            someone plugged something in, or someone is spoofing a feed)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from .baseline import SourceProfile

SEVERITY = {"silent": "high", "degraded": "medium", "new": "info"}


@dataclass
class Alert:
    source: str
    kind: str          # silent | degraded | new
    severity: str
    detail: str
    last_seen: float | None = None


@dataclass
class Thresholds:
    gap_multiplier: float = 3.0     # alert when gap > multiplier * p95_gap
    min_gap_seconds: float = 900.0  # never alert on gaps shorter than this
    volume_ratio: float = 0.2       # degraded when recent rate < ratio * median
    min_hourly_for_volume: float = 5.0  # volume check only for chatty sources
    window_seconds: float = 3600.0  # recent-activity window for volume


def _fmt_age(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"
    return f"{seconds // 86400}d{(seconds % 86400) // 3600}h"


def check(profiles: dict[str, SourceProfile],
          recent_events,
          now: datetime,
          th: Thresholds | None = None) -> list[Alert]:
    """recent_events: iterable of (datetime, source) from current logs."""
    th = th or Thresholds()
    now_s = now.timestamp()
    window_start = now_s - th.window_seconds

    latest: dict[str, float] = {}
    window_counts: dict[str, int] = {}
    for ts, src in recent_events:
        s = ts.timestamp()
        if s > latest.get(src, 0.0):
            latest[src] = s
        if s >= window_start:
            window_counts[src] = window_counts.get(src, 0) + 1

    alerts: list[Alert] = []

    for src, profile in profiles.items():
        last = max(latest.get(src, 0.0), profile.last_seen)
        gap = now_s - last
        allowed = max(th.gap_multiplier * profile.p95_gap,
                      profile.max_gap, th.min_gap_seconds)
        if gap > allowed:
            alerts.append(Alert(
                source=src, kind="silent", severity=SEVERITY["silent"],
                detail=(f"no events for {_fmt_age(gap)} "
                        f"(baseline p95 gap {_fmt_age(profile.p95_gap)}, "
                        f"allowed {_fmt_age(allowed)})"),
                last_seen=last))
            continue  # silence outranks a volume complaint
        got = window_counts.get(src, 0)
        # Volume applies only to sources still talking inside the window;
        # a zero-count source is silence's question, not volume's.
        if profile.median_hourly >= th.min_hourly_for_volume and got > 0:
            expected = profile.median_hourly * (th.window_seconds / 3600.0)
            if expected > 0 and got < th.volume_ratio * expected:
                alerts.append(Alert(
                    source=src, kind="degraded",
                    severity=SEVERITY["degraded"],
                    detail=(f"{got} events in the last "
                            f"{_fmt_age(th.window_seconds)}, baseline "
                            f"~{expected:.0f} (ratio floor {th.volume_ratio})"),
                    last_seen=last))

    for src in sorted(set(latest) - set(profiles)):
        alerts.append(Alert(
            source=src, kind="new", severity=SEVERITY["new"],
            detail="source has no baseline (new feed, renamed host, or spoof)",
            last_seen=latest[src]))

    order = {"high": 0, "medium": 1, "info": 2}
    alerts.sort(key=lambda a: (order[a.severity], a.source))
    return alerts
