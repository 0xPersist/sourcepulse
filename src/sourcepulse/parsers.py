"""Event extraction: one log line in, one (timestamp, source) out.

Zero-dependency parsing for the formats a SOC actually has lying
around: syslog (RFC 3164 and RFC 5424), JSON lines, and CSV. Every
parser is best-effort per line; lines that yield no timestamp or no
source are counted but never fatal.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Iterator

# Fields tried, in order, to identify the source of a JSON event.
DEFAULT_SOURCE_FIELDS = (
    "host", "hostname", "host.name", "agent.name", "observer.name",
    "source", "logsource", "computer_name", "device",
)
DEFAULT_TIME_FIELDS = (
    "@timestamp", "timestamp", "time", "ts", "eventTime", "event_time",
    "date", "_time",
)

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}

# RFC 3164: "Aug 26 01:02:03 hostname tag: message" (optional <PRI>)
_RE_RFC3164 = re.compile(
    r"^(?:<\d{1,3}>)?"
    r"(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
    r"(?P<day>\d{1,2})\s(?P<h>\d{2}):(?P<m>\d{2}):(?P<s>\d{2})\s+"
    r"(?P<host>\S+)\s")

# RFC 5424: "<PRI>1 2026-08-26T01:02:03.000Z hostname app ..."
_RE_RFC5424 = re.compile(
    r"^(?:<\d{1,3}>)?1\s+(?P<ts>\S+)\s+(?P<host>\S+)\s")


def parse_timestamp(value) -> datetime | None:
    """Parse an ISO 8601 string or epoch seconds/millis into aware UTC."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            if value > 1e12:  # epoch milliseconds
                value = value / 1000.0
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{10}(\.\d+)?", text) or re.fullmatch(r"\d{13}", text):
        return parse_timestamp(float(text))
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _rfc3164_timestamp(mon: str, day: int, h: int, m: int, s: int,
                       now: datetime) -> datetime:
    """RFC 3164 has no year; borrow it from `now`, handling rollover."""
    dt = datetime(now.year, _MONTHS[mon], day, h, m, s, tzinfo=timezone.utc)
    if dt > now + timedelta(days=2):  # log from "Dec 31" read on Jan 1
        dt = dt.replace(year=now.year - 1)
    return dt


def _get_nested(obj: dict, dotted: str):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


class LineParser:
    """Parses lines into (timestamp, source) events."""

    def __init__(self, fmt: str = "auto",
                 source_field: str | None = None,
                 time_field: str | None = None,
                 now: datetime | None = None):
        self.fmt = fmt
        self.source_field = source_field
        self.time_field = time_field
        self.now = now or datetime.now(timezone.utc)
        self.skipped = 0

    # -- per-format parsers ---------------------------------------------
    def _parse_syslog(self, line: str):
        m = _RE_RFC5424.match(line)
        if m:
            ts = parse_timestamp(m.group("ts"))
            if ts:
                return ts, m.group("host")
        m = _RE_RFC3164.match(line)
        if m:
            try:
                ts = _rfc3164_timestamp(
                    m.group("mon"), int(m.group("day")), int(m.group("h")),
                    int(m.group("m")), int(m.group("s")), self.now)
            except ValueError:
                return None
            return ts, m.group("host")
        return None

    def _parse_json(self, line: str):
        try:
            obj = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        if not isinstance(obj, dict):
            return None
        time_fields = (self.time_field,) if self.time_field else DEFAULT_TIME_FIELDS
        ts = None
        for f in time_fields:
            ts = parse_timestamp(_get_nested(obj, f))
            if ts:
                break
        source_fields = ((self.source_field,) if self.source_field
                         else DEFAULT_SOURCE_FIELDS)
        src = None
        for f in source_fields:
            val = _get_nested(obj, f)
            if isinstance(val, str) and val:
                src = val
                break
        if ts and src:
            return ts, src
        return None

    def _parse_csv(self, line: str):
        # Expect "timestamp,source[,...]" (a header line is skipped upstream).
        try:
            row = next(csv.reader(io.StringIO(line)))
        except (csv.Error, StopIteration):
            return None
        if len(row) < 2:
            return None
        ts = parse_timestamp(row[0])
        if ts and row[1]:
            return ts, row[1]
        return None

    # -- dispatch -------------------------------------------------------
    def parse_line(self, line: str):
        line = line.rstrip("\n")
        if not line.strip():
            return None
        if self.fmt == "syslog":
            result = self._parse_syslog(line)
        elif self.fmt == "json":
            result = self._parse_json(line)
        elif self.fmt == "csv":
            result = self._parse_csv(line)
        else:  # auto
            if line.lstrip().startswith("{"):
                result = self._parse_json(line)
            else:
                result = self._parse_syslog(line) or self._parse_csv(line)
        if result is None:
            self.skipped += 1
        return result

    def parse_lines(self, lines) -> Iterator[tuple[datetime, str]]:
        for line in lines:
            event = self.parse_line(line)
            if event:
                yield event
