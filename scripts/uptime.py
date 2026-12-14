#!/usr/bin/env python3
"""Read every repository's own status file and write one combined report.

Each repository with a `schedule:` workflow now heals itself: its own
`.github/workflows/self-check.yml` runs with its own `GITHUB_TOKEN`, re-runs or
re-enables its own workflows, and writes its own `status/health.json`. This
script does the one part that needs no token: it reads those files from the
public raw URL and writes one report.

    python3 scripts/uptime.py report --contract contract/contract.json --out status/health-report.json
    python3 scripts/uptime.py table --source-root clones --out uptime/health-table.json

A repository whose status file is missing or unreadable is named in the report.
It is not an error: a repository that has not run its self-check yet has no
file, and the report says so.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import statistics
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

RAW = "https://raw.githubusercontent.com"
DEFAULT_WINDOW = "02:00-03:00"
DEFAULT_TZ = "America/Chicago"
STATUS_PATH = "status/health.json"


# --- time helpers ----------------------------------------------------------


def parse_window(text):
    """Return (start, end) minutes of the day for 'HH:MM-HH:MM'."""
    match = re.fullmatch(r"(\d{2}):(\d{2})-(\d{2}):(\d{2})", text.strip())
    if not match:
        raise ValueError("window must look like 02:00-03:00, got %r" % text)
    start = int(match.group(1)) * 60 + int(match.group(2))
    end = int(match.group(3)) * 60 + int(match.group(4))
    return start, end


def local_day_range(now, window, tz):
    """The UTC start and end of the local window on the local day of `now`."""
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("unknown time zone %r" % tz) from error
    local = now.astimezone(zone)
    start_minute, end_minute = parse_window(window)
    midnight = dt.datetime.combine(local.date(), dt.time(0, 0), tzinfo=zone)
    start = midnight + dt.timedelta(minutes=start_minute)
    if end_minute > start_minute:
        end = midnight + dt.timedelta(minutes=end_minute)
    else:
        end = midnight + dt.timedelta(minutes=end_minute + 24 * 60)
    return start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc)


def window_label(start, end):
    return "%s-%s UTC" % (start.strftime("%H:%M"), end.strftime("%H:%M"))


def in_window(now, window, tz=DEFAULT_TZ):
    """True when the UTC clock is inside the local maintenance window."""
    start, end = local_day_range(now, window, tz)
    if start <= now < end:
        return True
    start, end = local_day_range(now - dt.timedelta(days=1), window, tz)
    return start <= now < end


# --- the schedule table ----------------------------------------------------


def expand(field, low, high):
    out = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, step_text = part.split("/", 1)
            step = int(step_text)
        if part == "*":
            first, last = low, high
        elif "-" in part:
            first, last = (int(value) for value in part.split("-", 1))
        else:
            first = last = int(part)
        out.update(range(first, last + 1, step))
    return out


def occurrences(cron, start, days=70):
    """Every firing time of a 5-field cron inside a window, in UTC."""
    fields = cron.split()
    if len(fields) != 5:
        raise ValueError("cron must have 5 fields, got %r" % cron)
    minutes = sorted(expand(fields[0], 0, 59))
    hours = sorted(expand(fields[1], 0, 23))
    days_of_month = expand(fields[2], 1, 31)
    months = expand(fields[3], 1, 12)
    days_of_week = {value % 7 for value in expand(fields[4], 0, 6)}
    floor = start.replace(second=0, microsecond=0)
    found = []
    for offset in range(days + 1):
        day = (start + dt.timedelta(days=offset)).date()
        if day.month not in months:
            continue
        day_ok = fields[2] == "*" or day.day in days_of_month
        week_ok = fields[4] == "*" or day.isoweekday() % 7 in days_of_week
        if fields[2] == "*" and fields[4] != "*":
            day_ok = week_ok
        elif fields[2] != "*" and fields[4] != "*":
            day_ok = day_ok or week_ok
        if not day_ok:
            continue
        for hour in hours:
            for minute in minutes:
                moment = dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=start.tzinfo)
                if moment >= floor:
                    found.append(moment)
    return found


def period_minutes(cron, now):
    """Median gap between two runs, in minutes."""
    times = occurrences(cron, now - dt.timedelta(days=70), days=140)
    if len(times) < 2:
        return 0
    gaps = sorted((later - earlier).total_seconds() / 60 for earlier, later in zip(times, times[1:]))
    return int(gaps[len(gaps) // 2])


CRON_LINE = re.compile(r"^\s*-\s*cron:\s*['\"]?([^'\"#\n]+?)['\"]?\s*(?:#.*)?$", re.MULTILINE)
NAME_LINE = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)
SECRET_REF = re.compile(r"secrets\.([A-Z0-9_]+)")


def read_workflow(path, now):
    """Return the scheduled entries of one workflow file."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    if "schedule:" not in text:
        return []
    match = NAME_LINE.search(text)
    name = match.group(1).strip().strip("'\"") if match else os.path.basename(path)
    requires = sorted(set(SECRET_REF.findall(text)))
    entries = []
    for cron in CRON_LINE.findall(text):
        cron = cron.strip()
        entries.append({
            "name": name,
            "path": ".github/workflows/" + os.path.basename(path),
            "cron": cron,
            "period_minutes": period_minutes(cron, now),
            "requires": requires,
        })
    return entries


def build_table(source_root, owner="KingVacua", now=None):
    """Build the table from local checkouts, one directory per repo."""
    now = now or dt.datetime.now(dt.timezone.utc)
    repos = []
    for entry in sorted(os.listdir(source_root)):
        workflows_dir = os.path.join(source_root, entry, ".github", "workflows")
        if not os.path.isdir(workflows_dir):
            continue
        workflows = []
        for filename in sorted(os.listdir(workflows_dir)):
            if not filename.endswith((".yml", ".yaml")):
                continue
            workflows.extend(read_workflow(os.path.join(workflows_dir, filename), now))
        if not workflows:
            continue
        repos.append({"repo": owner + "/" + entry, "workflows": workflows})
    return {"schema_version": 1, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "repos": repos}


def keep_plans(old_table, new_table):
    """Keep the hand-edited `self_check` plan of every repo."""
    old = {entry["repo"]: entry for entry in old_table.get("repos", [])}
    for entry in new_table["repos"]:
        previous = old.get(entry["repo"])
        if previous and "self_check" in previous:
            entry["self_check"] = previous["self_check"]
    return new_table


# --- the report ------------------------------------------------------------


def fetch_status(repo, opener=urllib.request.urlopen, branch="main"):
    """Read one repository's status file from the public raw URL. No token."""
    url = "%s/%s/%s/%s" % (RAW, repo, branch, STATUS_PATH)
    request = urllib.request.Request(url, headers={"User-Agent": "kingvacua-uptime-report"})
    try:
        with opener(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {"repo": repo, "state": "missing", "reason": "no %s on main" % STATUS_PATH}
        return {"repo": repo, "state": "unreadable", "reason": "HTTP %d" % error.code}
    except Exception as error:  # a network error is a report line, not a failure
        return {"repo": repo, "state": "unreadable", "reason": str(error)}
    try:
        data = json.loads(raw)
    except ValueError:
        return {"repo": repo, "state": "unreadable", "reason": "the file is not JSON"}
    repos = data.get("repos")
    if not isinstance(repos, list) or not repos:
        return {"repo": repo, "state": "unreadable", "reason": "the file has no repos list"}
    own = repos[0]
    return {
        "repo": repo,
        "state": "ok",
        "checked_at": own.get("checked_at"),
        "maintenance": bool(own.get("maintenance")),
        "newest": own.get("newest"),
        "failed": own.get("failed") or [],
        "late": own.get("late") or [],
        "healed": own.get("healed") or [],
        "skipped": own.get("skipped") or [],
    }


def build_report(contract, now, window, tz, opener=urllib.request.urlopen):
    """One line per repository in the contract."""
    start, end = local_day_range(now, window, tz)
    rows = [fetch_status(repo, opener=opener) for repo in sorted(contract.get("repos") or {})]
    return {
        "schema_version": 1,
        "changed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_local": window,
        "window_tz": tz,
        "window_utc": window_label(start, end),
        "maintenance": in_window(now, window, tz),
        "repos": rows,
    }


def write_report(path, payload):
    text = json.dumps(payload, indent=2) + "\n"
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def summary_text(payload):
    ok = [row for row in payload["repos"] if row["state"] == "ok"]
    missing = [row for row in payload["repos"] if row["state"] == "missing"]
    unreadable = [row for row in payload["repos"] if row["state"] == "unreadable"]
    failed = sum(len(row.get("failed") or []) for row in ok)
    late = sum(len(row.get("late") or []) for row in ok)
    healed = sum(len(row.get("healed") or []) for row in ok)
    lines = [
        "## Uptime report",
        "",
        "- Repositories in the contract: %d" % len(payload["repos"]),
        "- Status file read: %d, missing: %d, unreadable: %d" % (len(ok), len(missing), len(unreadable)),
        "- Maintenance window: %s %s = %s (%s)"
        % (
            payload["window_local"],
            payload["window_tz"],
            payload["window_utc"],
            "inside, each repo writes status only" if payload["maintenance"] else "outside",
        ),
        "- Failed: %d, late: %d, healed by the repos themselves: %d" % (failed, late, healed),
    ]
    for row in missing:
        lines.append("- no status file: %s" % row["repo"])
    for row in unreadable:
        lines.append("- unreadable status file: %s (%s)" % (row["repo"], row["reason"]))
    return "\n".join(lines) + "\n"


# --- command line ----------------------------------------------------------


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read every repo's own status file.")
    sub = parser.add_subparsers(dest="command", required=True)

    report = sub.add_parser("report")
    report.add_argument("--contract", required=True)
    report.add_argument("--out", required=True)
    report.add_argument("--window", default=DEFAULT_WINDOW)
    report.add_argument("--tz", default=DEFAULT_TZ)
    report.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))

    table = sub.add_parser("table")
    table.add_argument("--source-root", required=True)
    table.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)

    if args.command == "table":
        fresh = build_table(args.source_root)
        if os.path.exists(args.out):
            fresh = keep_plans(load_json(args.out, {}), fresh)
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(fresh, indent=2) + "\n")
        print("Wrote %s with %d repos." % (args.out, len(fresh["repos"])))
        return 0

    contract = load_json(args.contract, None)
    if contract is None:
        print("::error::%s is missing." % args.contract, file=sys.stderr)
        return 1
    payload = build_report(contract, now, args.window, args.tz)
    write_report(args.out, payload)
    text = summary_text(payload)
    print(text)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as handle:
            handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
