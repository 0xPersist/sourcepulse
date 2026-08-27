# All hostnames and values in this file are synthetic test fixtures.
from datetime import datetime, timezone

from sourcepulse.parsers import LineParser, parse_timestamp

NOW = datetime(2026, 8, 26, 12, 0, 0, tzinfo=timezone.utc)


def parser(**kw):
    return LineParser(now=NOW, **kw)


# --- timestamps -----------------------------------------------------------

def test_iso8601():
    assert parse_timestamp("2026-08-26T10:00:00Z").hour == 10

def test_iso8601_offset_normalized_to_utc():
    ts = parse_timestamp("2026-08-26T06:00:00-04:00")
    assert ts.hour == 10 and ts.tzinfo == timezone.utc

def test_epoch_seconds_and_millis():
    assert parse_timestamp(1787000000).year == 2026
    assert parse_timestamp("1787000000").year == 2026
    assert parse_timestamp(1787000000000).year == 2026

def test_garbage_returns_none():
    assert parse_timestamp("not a time") is None
    assert parse_timestamp("") is None


# --- syslog ---------------------------------------------------------------

def test_rfc3164():
    ts, src = parser(fmt="syslog").parse_line(
        "Aug 26 11:55:00 fw01.example.com kernel: link up")
    assert src == "fw01.example.com" and ts.minute == 55 and ts.year == 2026

def test_rfc3164_year_rollover():
    p = LineParser(fmt="syslog",
                   now=datetime(2026, 1, 1, 0, 30, tzinfo=timezone.utc))
    ts, _ = p.parse_line("Dec 31 23:59:00 host1.example.com app: bye")
    assert ts.year == 2025

def test_rfc5424():
    ts, src = parser(fmt="syslog").parse_line(
        "<34>1 2026-08-26T11:59:03.000Z web01.example.com nginx 123 - - hi")
    assert src == "web01.example.com" and ts.second == 3

def test_rfc3164_with_pri():
    _, src = parser(fmt="syslog").parse_line(
        "<13>Aug 26 11:55:00 db01.example.com postgres: ready")
    assert src == "db01.example.com"


# --- json -----------------------------------------------------------------

def test_json_default_fields():
    ts, src = parser(fmt="json").parse_line(
        '{"@timestamp": "2026-08-26T11:58:00Z", "host": "app02.example.com"}')
    assert src == "app02.example.com" and ts.minute == 58

def test_json_nested_and_custom_fields():
    line = ('{"event_time": 1787000000, '
            '"agent": {"name": "sensor7.example.com"}}')
    ts, src = parser(fmt="json", source_field="agent.name",
                     time_field="event_time").parse_line(line)
    assert src == "sensor7.example.com" and ts is not None

def test_json_missing_source_skipped():
    p = parser(fmt="json")
    assert p.parse_line('{"@timestamp": "2026-08-26T11:58:00Z"}') is None
    assert p.skipped == 1


# --- csv and auto ---------------------------------------------------------

def test_csv():
    ts, src = parser(fmt="csv").parse_line(
        "2026-08-26T11:57:00Z,edge03.example.com,ok")
    assert src == "edge03.example.com" and ts.minute == 57

def test_auto_detects_by_shape():
    p = parser()
    assert p.parse_line('{"time": "2026-08-26T11:58:00Z", '
                        '"hostname": "a.example.com"}')[1] == "a.example.com"
    assert p.parse_line(
        "Aug 26 11:55:00 b.example.com app: x")[1] == "b.example.com"
    assert p.parse_line(
        "2026-08-26T11:57:00Z,c.example.com")[1] == "c.example.com"

def test_blank_and_garbage_lines():
    p = parser()
    assert p.parse_line("") is None
    assert p.parse_line("completely unstructured noise") is None
