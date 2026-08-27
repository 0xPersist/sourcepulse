from datetime import datetime, timedelta, timezone
from pathlib import Path

from sourcepulse.baseline import (build_profiles, load_baseline,
                                  save_baseline)
from sourcepulse.checker import Thresholds, check

NOW = datetime(2026, 8, 26, 12, 0, 0, tzinfo=timezone.utc)


def events_every(source, minutes, start, count):
    return [(start + timedelta(minutes=minutes * i), source)
            for i in range(count)]


def training_set():
    # History ends 6 hours before NOW so recency comes from recent events.
    start = NOW - timedelta(hours=30)
    ev = []
    ev += events_every("fw01.example.com", 1, start, 24 * 60)     # chatty
    ev += events_every("backup.example.com", 60, start, 24)       # hourly
    return ev


def test_profiles_stats():
    profiles = build_profiles(training_set())
    fw = profiles["fw01.example.com"]
    assert fw.events == 1440
    assert abs(fw.p95_gap - 60) < 1
    assert abs(fw.median_hourly - 60) < 1
    bk = profiles["backup.example.com"]
    assert abs(bk.p95_gap - 3600) < 1


def test_baseline_roundtrip(tmp_path):
    profiles = build_profiles(training_set())
    path = tmp_path / "b.json"
    save_baseline(path, profiles, NOW)
    loaded = load_baseline(path)
    assert loaded.keys() == profiles.keys()
    assert loaded["fw01.example.com"].events == 1440


def test_all_healthy():
    profiles = build_profiles(training_set())
    recent = events_every("fw01.example.com", 1, NOW - timedelta(hours=1), 60)
    recent += [(NOW - timedelta(minutes=30), "backup.example.com")]
    assert check(profiles, recent, NOW) == []


def test_silent_source_detected():
    profiles = build_profiles(training_set())
    # fw01 stops 4 hours ago; backup keeps its hourly cadence.
    recent = events_every("fw01.example.com", 1,
                          NOW - timedelta(hours=5), 60)
    recent += [(NOW - timedelta(minutes=20), "backup.example.com")]
    alerts = check(profiles, recent, NOW)
    assert [a.kind for a in alerts] == ["silent"]
    assert alerts[0].source == "fw01.example.com"
    assert alerts[0].severity == "high"


def test_hourly_source_not_flagged_within_its_cadence():
    profiles = build_profiles(training_set())
    # backup last spoke 90 minutes ago: within 3x its hourly p95 gap.
    recent = events_every("fw01.example.com", 1, NOW - timedelta(hours=1), 60)
    recent += [(NOW - timedelta(minutes=90), "backup.example.com")]
    assert check(profiles, recent, NOW) == []


def test_degraded_source_detected():
    profiles = build_profiles(training_set())
    # fw01 still talking (no silence) but at 5 events/hour vs baseline 60.
    recent = events_every("fw01.example.com", 12,
                          NOW - timedelta(hours=1), 5)
    recent += [(NOW - timedelta(minutes=30), "backup.example.com")]
    alerts = check(profiles, recent, NOW)
    assert [a.kind for a in alerts] == ["degraded"]
    assert alerts[0].severity == "medium"


def test_quiet_sources_skip_volume_check():
    profiles = build_profiles(training_set())
    # backup (1/h median) must never trip the volume check.
    recent = events_every("fw01.example.com", 1, NOW - timedelta(hours=1), 60)
    recent += [(NOW - timedelta(minutes=5), "backup.example.com")]
    th = Thresholds(volume_ratio=0.9)
    alerts = [a for a in check(profiles, recent, NOW, th)
              if a.source == "backup.example.com"]
    assert alerts == []


def test_new_source_informational():
    profiles = build_profiles(training_set())
    recent = events_every("fw01.example.com", 1, NOW - timedelta(hours=1), 60)
    recent += [(NOW - timedelta(minutes=30), "backup.example.com")]
    recent += [(NOW - timedelta(minutes=1), "mystery.example.com")]
    alerts = check(profiles, recent, NOW)
    assert [a.kind for a in alerts] == ["new"]
    assert alerts[0].severity == "info"


def test_min_gap_floor_suppresses_flapping():
    # A source with sub-second cadence pausing 5 minutes is not silent.
    start = NOW - timedelta(hours=2)
    fast = [(start + timedelta(seconds=i), "burst.example.com")
            for i in range(3600)]
    profiles = build_profiles(fast)
    recent = [(NOW - timedelta(minutes=5), "burst.example.com")]
    alerts = [a for a in check(profiles, recent, NOW) if a.kind == "silent"]
    assert alerts == []
