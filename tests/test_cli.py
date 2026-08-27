import json
from datetime import datetime, timedelta, timezone

import pytest

from sourcepulse.cli import main

NOW = datetime(2026, 8, 26, 12, 0, 0, tzinfo=timezone.utc)
NOW_ARG = NOW.isoformat()


def syslog_line(ts, host):
    return f"{ts.strftime('%b %d %H:%M:%S')} {host} app[1]: event\n"


@pytest.fixture
def logs(tmp_path):
    """24h of history (ending 6h ago) plus current logs where fw01 went dark 4h ago."""
    hist = tmp_path / "history.log"
    start = NOW - timedelta(hours=30)
    lines = []
    for i in range(24 * 60):
        lines.append(syslog_line(start + timedelta(minutes=i),
                                 "fw01.example.com"))
    for i in range(24):
        lines.append(syslog_line(start + timedelta(hours=i),
                                 "backup.example.com"))
    hist.write_text("".join(lines))

    recent = tmp_path / "recent.log"
    lines = []
    for i in range(60):
        lines.append(syslog_line(NOW - timedelta(hours=5)
                                 + timedelta(minutes=i), "fw01.example.com"))
    lines.append(syslog_line(NOW - timedelta(minutes=20),
                             "backup.example.com"))
    recent.write_text("".join(lines))
    return tmp_path


def test_baseline_then_check(logs, capsys):
    baseline = logs / "sourcepulse-baseline.json"
    rc = main(["baseline", str(logs / "history.log"),
               "--out", str(baseline), "--now", NOW_ARG])
    assert rc == 0
    assert "2 sources" in capsys.readouterr().out

    rc = main(["check", str(logs / "recent.log"),
               "--baseline", str(baseline), "--now", NOW_ARG, "--no-color"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "silent: fw01.example.com" in out
    assert "backup.example.com" not in out


def test_check_json_output(logs, capsys):
    baseline = logs / "b.json"
    main(["baseline", str(logs / "history.log"),
          "--out", str(baseline), "--now", NOW_ARG])
    capsys.readouterr()
    rc = main(["check", str(logs / "recent.log"), "--baseline", str(baseline),
               "--now", NOW_ARG, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert payload["sources_baselined"] == 2
    assert [a["kind"] for a in payload["alerts"]] == ["silent"]


def test_check_exit_zero_when_healthy(logs, capsys):
    baseline = logs / "b.json"
    main(["baseline", str(logs / "history.log"),
          "--out", str(baseline), "--now", NOW_ARG])
    healthy = logs / "healthy.log"
    lines = [syslog_line(NOW - timedelta(minutes=i), "fw01.example.com")
             for i in range(60)]
    lines.append(syslog_line(NOW - timedelta(minutes=10),
                             "backup.example.com"))
    healthy.write_text("".join(lines))
    rc = main(["check", str(healthy), "--baseline", str(baseline),
               "--now", NOW_ARG])
    assert rc == 0


def test_missing_baseline_is_error(tmp_path, capsys):
    rc = main(["check", str(tmp_path), "--baseline",
               str(tmp_path / "nope.json"), "--now", NOW_ARG])
    assert rc == 2


def test_empty_input_is_error(tmp_path, capsys):
    empty = tmp_path / "empty.log"
    empty.write_text("\n")
    rc = main(["baseline", str(empty), "--now", NOW_ARG,
               "--out", str(tmp_path / "b.json")])
    assert rc == 2


def test_config_thresholds(logs, capsys):
    baseline = logs / "b.json"
    main(["baseline", str(logs / "history.log"),
          "--out", str(baseline), "--now", NOW_ARG])
    cfg = logs / ".sourcepulse.toml"
    # Absurdly permissive gap: 4h silence becomes acceptable.
    cfg.write_text("gap_multiplier = 1000.0\n")
    rc = main(["check", str(logs / "recent.log"), "--baseline", str(baseline),
               "--now", NOW_ARG, "--config", str(cfg)])
    assert rc == 0
