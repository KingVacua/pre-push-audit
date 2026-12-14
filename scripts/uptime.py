#!/usr/bin/env python3
"""Keep the KingVacua automation running: heartbeat, self-heal, keepalive.

Usage:
    python3 scripts/uptime.py health   --table T --out S --state H [--window 02:00-03:00] [--tz America/Chicago]
    python3 scripts/uptime.py maintain --table T [--window 02:00-03:00] [--tz America/Chicago] [--note DATE]
    python3 scripts/uptime.py table    --source-root DIR --out T

The maintenance window is a local clock time in one time zone. The tool works
out the UTC range for the day it runs, so 02:00-03:00 is 08:00-09:00 UTC in
winter and 07:00-08:00 UTC in summer.

`health` reads one page of runs per repo, writes the status file, and heals a
scheduled workflow that failed or went quiet (one re-run, never twice).
`maintain` makes one small keepalive commit per repo that has a schedule, and
refreshes the table from a shallow clone of every repo.
`table` builds `uptime/health-table.json` from local checkouts.

Exit codes:
    0  done, nothing wrong
    1  a secret is missing, or the run could not finish
    2  the API limit was reached; stop cleanly (the status file is written)

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

API = "https://api.github.com"
DEFAULT_WINDOW = "02:00-03:00"
DEFAULT_TZ = "America/Chicago"
KEEPALIVE_PATH = ".github/keepalive.md"
MAX_HEALS_PER_RUN = 6
MAX_STATE_ENTRIES = 400

# Secrets that some repos do not have yet. A workflow that needs one is never
# re-run, because the re-run would fail the same way. Keep this in step with the
# table file; `table` never rewrites the list it finds there.
KNOWN_MISSING = {
    "KingVacua/VacuaInterval": ["NOTION_TOKEN"],
    "KingVacua/pre-push-audit": ["GH_TOKEN"],
}


class LimitReached(RuntimeError):
    """The token reached its API limit."""


class Client:
    """Small GitHub API client. The token travels in a header, never in argv."""

    def __init__(self, token, base=API):
        self.token = token
        self.base = base

    def request(self, path, method="GET", data=None):
        body = None if data is None else json.dumps(data).encode()
        request = urllib.request.Request(
            self.base + path,
            data=body,
            method=method,
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "User-Agent": "kingvacua-uptime",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                if response.headers.get("X-RateLimit-Remaining") == "0":
                    raise LimitReached(path)
                raw = response.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as error:
            if error.code == 403 and error.headers.get("X-RateLimit-Remaining") == "0":
                raise LimitReached(path) from error
            if error.code == 404:
                return None
            raise RuntimeError("HTTP %d on %s %s" % (error.code, method, path)) from error

    def get(self, path):
        return self.request(path)

    def post(self, path, data=None):
        return self.request(path, "POST", data or {})

    def put(self, path, data):
        return self.request(path, "PUT", data)


# --- time helpers ---------------------------------------------------------


def parse_window(text):
    """Return (start, end) minutes of the day for 'HH:MM-HH:MM'."""
    match = re.fullmatch(r"(\d{2}):(\d{2})-(\d{2}):(\d{2})", text.strip())
    if not match:
        raise ValueError("window must look like 08:00-09:00, got %r" % text)
    start = int(match.group(1)) * 60 + int(match.group(2))
    end = int(match.group(3)) * 60 + int(match.group(4))
    return start, end


def local_day_range(now, window, tz):
    """The UTC start and end of the local window on the local day of `now`.

    `zoneinfo` reads the tz database, so a summer day gives a different UTC
    range than a winter day. No third-party package is needed: `zoneinfo` is
    in the standard library from Python 3.9, and the tz database comes from the
    system or from the `tzdata` package.
    """
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("unknown time zone %r (install tzdata if the system has no tz database)" % tz) from error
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
    # A window that crosses local midnight also covers the early hours of today.
    start, end = local_day_range(now - dt.timedelta(days=1), window, tz)
    return start <= now < end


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
    return int(statistics.median(
        (later - earlier).total_seconds() / 60 for earlier, later in zip(times, times[1:])
    ))


# --- table -----------------------------------------------------------------


CRON_LINE = re.compile(r"^\s*-\s*cron:\s*['\"]?([^'\"#\n]+?)['\"]?\s*(?:#.*)?$", re.MULTILINE)
NAME_LINE = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)
SECRET_REF = re.compile(r"secrets\.([A-Z0-9_]+)")


def read_workflow(path, now):
    """Return the scheduled entries of one workflow file."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    if "schedule:" not in text:
        return []
    name_match = NAME_LINE.search(text)
    name = name_match.group(1).strip().strip("'\"") if name_match else os.path.basename(path)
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
        full_name = owner + "/" + entry
        repos.append({
            "repo": full_name,
            "workflows": workflows,
            "missing_secrets": KNOWN_MISSING.get(full_name, []),
        })
    return {"schema_version": 1, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "repos": repos}


def keep_lists(old_table, new_table):
    """Keep a hand-edited `missing_secrets` list and the generated time honest."""
    old = {entry["repo"]: entry for entry in old_table.get("repos", [])}
    for entry in new_table["repos"]:
        previous = old.get(entry["repo"])
        if previous and "missing_secrets" in previous:
            entry["missing_secrets"] = previous["missing_secrets"]
    return new_table


# --- health ----------------------------------------------------------------


def newest_main_run(runs):
    """The first run of the page is the newest run on main."""
    return runs[0] if runs else None


def assess(entry, runs, now):
    """Compare one repo against its table entry. No API calls here."""
    newest = newest_main_run(runs)
    by_workflow = {}
    for run in runs:
        path = run.get("path") or ""
        if path.endswith(".yml") or path.endswith(".yaml"):
            by_workflow.setdefault(path, run)
    missing = set(entry.get("missing_secrets", []))
    late, failed, skipped = [], [], []
    for workflow in entry["workflows"]:
        needs = set(workflow.get("requires", []))
        blocked = sorted(needs & missing)
        run = by_workflow.get(workflow["path"])
        if blocked:
            skipped.append({"workflow": workflow["name"], "needs": blocked})
            continue
        if run is None:
            late.append({"workflow": workflow["name"], "last": None, "reason": "no run on main"})
            continue
        started = run.get("created_at") or run.get("run_started_at") or ""
        age = None
        if started:
            try:
                age = int((now - dt.datetime.fromisoformat(started.replace("Z", "+00:00"))).total_seconds() / 60)
            except ValueError:
                age = None
        if run.get("conclusion") in ("failure", "timed_out", "startup_failure"):
            failed.append({"workflow": workflow["name"], "run_id": run["id"], "conclusion": run["conclusion"]})
        elif age is not None and workflow["period_minutes"] and age > 2 * workflow["period_minutes"]:
            late.append({"workflow": workflow["name"], "last": started, "reason": "quiet for %d minutes" % age})
    return {
        "repo": entry["repo"],
        "newest": None if newest is None else {
            "workflow": newest.get("name"),
            "sha": (newest.get("head_sha") or "")[:7],
            "conclusion": newest.get("conclusion") or newest.get("status"),
            "started_at": newest.get("created_at"),
        },
        "late": late,
        "failed": failed,
        "healed": [],
        "skipped": skipped,
    }


def heal(client, report, state, now):
    """One re-run or one dispatch per problem. Never the same thing twice."""
    used = 0
    for item in report["failed"]:
        key = "%s|%s|%s" % (report["repo"], item["workflow"], item["run_id"])
        if used >= MAX_HEALS_PER_RUN or key in state["reruns"]:
            continue
        client.post("/repos/%s/actions/runs/%s/rerun" % (report["repo"], item["run_id"]))
        state["reruns"][key] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        report["healed"].append({"workflow": item["workflow"], "action": "rerun", "run_id": item["run_id"]})
        used += 1
    for item in report["late"]:
        key = "%s|%s|%s" % (report["repo"], item["workflow"], now.strftime("%Y-%m-%d"))
        if used >= MAX_HEALS_PER_RUN or key in state["dispatches"]:
            continue
        client.post(
            "/repos/%s/actions/workflows/%s/dispatches"
            % (report["repo"], re.sub(r"\.github/workflows/", "", item["workflow"])),
            {"ref": "main"},
        )
        state["dispatches"][key] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        report["healed"].append({"workflow": item["workflow"], "action": "dispatch"})
        used += 1
    return used


def write_status(path, payload):
    """Write the status file with one line per repo, and return True if it changed."""
    lines = [
        "{",
        '  "schema_version": 1,',
        '  "window_local": %s,' % json.dumps(payload["window_local"]),
        '  "window_tz": %s,' % json.dumps(payload["window_tz"]),
        '  "window_utc": %s,' % json.dumps(payload["window_utc"]),
        '  "maintenance": %s,' % json.dumps(payload["maintenance"]),
        '  "changed_at": %s,' % json.dumps(payload["changed_at"]),
        '  "repos": [',
    ]
    body = [json.dumps(report, sort_keys=False) for report in payload["repos"]]
    lines.append(",\n".join("    " + line for line in body))
    lines.extend(["  ]", "}"])
    text = "\n".join(lines) + "\n"
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            old = handle.read()
    if old is not None:
        try:
            previous = json.loads(old)
        except ValueError:
            previous = {}
        if previous.get("repos") == payload["repos"] and previous.get("maintenance") == payload["maintenance"]:
            text = old
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text != (old or "")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def trim_state(state):
    for key in ("reruns", "dispatches"):
        items = sorted(state[key].items(), key=lambda pair: pair[1])
        state[key] = dict(items[-MAX_STATE_ENTRIES:])
    return state


def run_health(client, table, now, window, tz, summary):
    """One call per repo. Returns the status payload and a limit flag."""
    reports, heal_count, limit = [], 0, False
    state = trim_state(load_json(summary["state"], {"reruns": {}, "dispatches": {}}))
    start, end = local_day_range(now, window, tz)
    inside = in_window(now, window, tz)
    for entry in table["repos"]:
        try:
            page = client.get(
                "/repos/%s/actions/runs?branch=main&per_page=30" % entry["repo"]
            ) or {}
        except LimitReached:
            limit = True
            break
        report = assess(entry, page.get("workflow_runs", []), now)
        if not inside and (report["failed"] or report["late"]):
            heal_count += heal(client, report, state, now)
        reports.append(report)
    payload = {
        "window_local": window,
        "window_tz": tz,
        "window_utc": window_label(start, end),
        "maintenance": inside,
        "changed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repos": reports,
    }
    write_status(summary["out"], payload)
    with open(summary["state"], "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.write("\n")
    late = sum(len(report["late"]) for report in reports)
    failed = sum(len(report["failed"]) for report in reports)
    skipped = sum(len(report["skipped"]) for report in reports)
    with open(summary["summary"], "a", encoding="utf-8") as handle:
        handle.write(
            "## Uptime heartbeat\n\n"
            "- Repos read: %d of %d\n"
            "- Maintenance window: %s %s = %s (%s)\n"
            "- Failed: %d, late: %d, skipped for a missing secret: %d\n"
            "- Heals this run: %d\n"
            % (
                len(reports), len(table["repos"]), window, tz, window_label(start, end),
                "inside, status file only" if inside else "outside",
                failed, late, skipped, heal_count,
            )
        )
    return payload, limit


# --- keepalive -------------------------------------------------------------


def keepalive_text(old, today):
    header = (
        "# Keepalive\n\n"
        "This file is touched once a month by `KingVacua/pre-push-audit`. GitHub\n"
        "switches a `schedule:` workflow off after 60 days without repository\n"
        "activity; this line is that activity.\n\n"
    )
    body = old if old and old.startswith("# Keepalive") else header
    line = "- %s monthly keepalive\n" % today
    if body.rstrip().endswith(line.strip()):
        return None
    if not body.endswith("\n"):
        body += "\n"
    return body + line


def run_maintain(client, table, now, window, tz, options):
    """One keepalive commit per repo with a schedule, then refresh the table."""
    start, end = local_day_range(now, window, tz)
    if in_window(now, window, tz):
        print(
            "Maintenance window %s %s (%s): no keepalive commit."
            % (window, tz, window_label(start, end))
        )
        return 0
    today = options["note"] or now.strftime("%Y-%m-%d")
    touched = 0
    for entry in table["repos"]:
        path = "/repos/%s/contents/%s" % (entry["repo"], KEEPALIVE_PATH)
        current = client.get(path)
        old = ""
        sha = None
        if current:
            sha = current.get("sha")
            old = base64.b64decode(current.get("content", "")).decode("utf-8", "replace")
        text = keepalive_text(old, today)
        if text is None:
            print("%s: already kept alive today" % entry["repo"])
            continue
        client.put(path, {
            "message": "keepalive: %s" % today,
            "content": base64.b64encode(text.encode()).decode(),
            **({"sha": sha} if sha else {}),
        })
        touched += 1
        print("%s: keepalive commit" % entry["repo"])
    print("Keepalive commits: %d" % touched)
    return touched


def shallow_clone(repo, destination, token):
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": "AUTHORIZATION: basic "
        + base64.b64encode(("x-access-token:" + token).encode()).decode(),
    })
    subprocess.run(
        ["git", "clone", "--depth", "1", "--quiet",
         "https://github.com/%s.git" % repo, destination],
        check=True, env=env, capture_output=True, text=True,
    )


def refresh_table(client, table, token, out_path):
    """Clone every repo, read its schedules, keep a hand-edited secret list."""
    with tempfile.TemporaryDirectory() as workdir:
        for entry in table["repos"]:
            target = os.path.join(workdir, entry["repo"].split("/", 1)[1])
            shallow_clone(entry["repo"], target, token)
        fresh = build_table(workdir)
    fresh = keep_lists(table, fresh)
    old = None
    if os.path.exists(out_path):
        with open(out_path, encoding="utf-8") as handle:
            old = handle.read()
    text = json.dumps(fresh, indent=2) + "\n"
    if text == old:
        print("Schedule table unchanged.")
        return False
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(text)
    print("Schedule table updated.")
    return True


# --- command line ----------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description="Uptime heartbeat and keepalive")
    sub = parser.add_subparsers(dest="command", required=True)

    health = sub.add_parser("health")
    health.add_argument("--table", required=True)
    health.add_argument("--out", required=True)
    health.add_argument("--state", required=True)
    health.add_argument("--window", default=DEFAULT_WINDOW)
    health.add_argument("--tz", default=DEFAULT_TZ)
    health.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", os.devnull))

    maintain = sub.add_parser("maintain")
    maintain.add_argument("--table", required=True)
    maintain.add_argument("--window", default=DEFAULT_WINDOW)
    maintain.add_argument("--tz", default=DEFAULT_TZ)
    maintain.add_argument("--note", default="")

    table = sub.add_parser("table")
    table.add_argument("--source-root", required=True)
    table.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)

    if args.command == "table":
        fresh = build_table(args.source_root)
        if os.path.exists(args.out):
            fresh = keep_lists(load_json(args.out, {}), fresh)
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(fresh, indent=2) + "\n")
        print("Wrote %s with %d repos." % (args.out, len(fresh["repos"])))
        return 0

    token = os.environ.get("UPTIME_TOKEN", "")
    if not token:
        print("::error::UPTIME_TOKEN is not set.", file=sys.stderr)
        return 1
    client = Client(token)

    if args.command == "health":
        data = load_json(args.table, None)
        if data is None:
            print("::error::%s is missing." % args.table, file=sys.stderr)
            return 1
        summary = {"out": args.out, "state": args.state, "summary": args.summary}
        payload, limit = run_health(client, data, now, args.window, args.tz, summary)
        if limit:
            print("API limit reached after %d repos; the status file is written." % len(payload["repos"]))
            return 2
        return 0

    data = load_json(args.table, None)
    if data is None:
        print("::error::%s is missing." % args.table, file=sys.stderr)
        return 1
    run_maintain(client, data, now, args.window, args.tz, {"note": args.note})
    refresh_table(client, data, token, args.table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
