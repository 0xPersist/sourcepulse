"""Command-line interface."""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .baseline import build_profiles, load_baseline, save_baseline
from .checker import Alert, Thresholds, check
from .parsers import LineParser, parse_timestamp

DEFAULT_BASELINE = "sourcepulse-baseline.json"
CONFIG_FILENAME = ".sourcepulse.toml"

_COLORS = {"high": "\033[31m", "medium": "\033[33m", "info": "\033[36m"}
_RESET = "\033[0m"


def _iter_lines(paths: list[str]):
    if not paths or paths == ["-"]:
        yield from sys.stdin
        return
    for p in paths:
        path = Path(p)
        files = sorted(q for q in path.rglob("*") if q.is_file()) \
            if path.is_dir() else [path]
        for f in files:
            try:
                with open(f, "r", encoding="utf-8", errors="replace") as fh:
                    yield from fh
            except OSError as exc:
                print(f"warning: cannot read {f}: {exc}", file=sys.stderr)


def _resolve_now(arg: str | None) -> datetime:
    if arg:
        ts = parse_timestamp(arg)
        if not ts:
            raise SystemExit(f"error: cannot parse --now value {arg!r}")
        return ts
    return datetime.now(timezone.utc)


def _load_thresholds(config_path: str | None) -> Thresholds:
    th = Thresholds()
    path = Path(config_path) if config_path else Path(CONFIG_FILENAME)
    if not path.is_file():
        return th
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    for key in ("gap_multiplier", "min_gap_seconds", "volume_ratio",
                "min_hourly_for_volume", "window_seconds"):
        if key in data:
            setattr(th, key, float(data[key]))
    return th


def _make_parser(args, now: datetime) -> LineParser:
    return LineParser(fmt=args.format, source_field=args.source_field,
                      time_field=args.time_field, now=now)


def cmd_baseline(args) -> int:
    now = _resolve_now(args.now)
    parser = _make_parser(args, now)
    profiles = build_profiles(parser.parse_lines(_iter_lines(args.logs)))
    if not profiles:
        print("error: no events parsed; check --format/--source-field",
              file=sys.stderr)
        return 2
    out = Path(args.out)
    save_baseline(out, profiles, now)
    total = sum(p.events for p in profiles.values())
    print(f"baseline written to {out}: {len(profiles)} sources, "
          f"{total} events ({parser.skipped} lines skipped)")
    for src, p in sorted(profiles.items()):
        print(f"  {src}: {p.events} events, ~{p.median_hourly:.0f}/h, "
              f"p95 gap {p.p95_gap:.0f}s")
    return 0


def cmd_check(args) -> int:
    now = _resolve_now(args.now)
    baseline_path = Path(args.baseline)
    if not baseline_path.is_file():
        print(f"error: baseline {baseline_path} not found; "
              "run 'sourcepulse baseline' first", file=sys.stderr)
        return 2
    profiles = load_baseline(baseline_path)
    th = _load_thresholds(args.config)
    if args.window:
        th.window_seconds = float(args.window)
    parser = _make_parser(args, now)
    alerts = check(profiles, parser.parse_lines(_iter_lines(args.logs)),
                   now, th)

    actionable = [a for a in alerts if a.kind in ("silent", "degraded")]
    if args.json:
        payload = {
            "version": __version__,
            "checked_at": now.isoformat(),
            "sources_baselined": len(profiles),
            "alerts": [vars(a) for a in alerts],
        }
        print(json.dumps(payload, indent=2))
    else:
        color = sys.stdout.isatty() and not args.no_color
        for a in alerts:
            sev = a.severity.upper()
            if color:
                sev = _COLORS[a.severity] + sev + _RESET
            print(f"[{sev}] {a.kind}: {a.source}  ({a.detail})")
        ok = len(profiles) - len(actionable)
        print(f"\n{len(profiles)} sources baselined: {ok} healthy, "
              f"{len(actionable)} alerting"
              + (f", {len(alerts) - len(actionable)} new" if
                 len(alerts) != len(actionable) else ""))
    return 1 if actionable else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sourcepulse",
        description="Detect silent or degraded log sources by learning "
                    "each source's own cadence and volume.")
    parser.add_argument("--version", action="version",
                        version=f"sourcepulse {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("logs", nargs="*",
                        help="log files or directories ('-' or empty: stdin)")
    common.add_argument("--format", default="auto",
                        choices=["auto", "syslog", "json", "csv"])
    common.add_argument("--source-field",
                        help="JSON field naming the source (dotted paths ok)")
    common.add_argument("--time-field",
                        help="JSON field carrying the event timestamp")
    common.add_argument("--now", help="override current time (ISO 8601 or "
                        "epoch); for tests and replays")

    p_base = sub.add_parser("baseline", parents=[common],
                            help="learn per-source profiles from history")
    p_base.add_argument("--out", default=DEFAULT_BASELINE)
    p_base.set_defaults(func=cmd_baseline)

    p_check = sub.add_parser("check", parents=[common],
                             help="compare current logs against the baseline")
    p_check.add_argument("--baseline", default=DEFAULT_BASELINE)
    p_check.add_argument("--config", help=f"path to {CONFIG_FILENAME}")
    p_check.add_argument("--window", type=float,
                         help="recent-activity window in seconds")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--no-color", action="store_true")
    p_check.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
