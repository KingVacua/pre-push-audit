#!/usr/bin/env python3
"""Read every repository's own status file and write one combined report.

Each repository with a `schedule:` workflow now heals itself: its own
`.github/workflows/self-check.yml` runs with its own `GITHUB_TOKEN`, re-runs or
re-enables its own workflows, and writes its own `status/health.json` on the
unprotected `status` branch. This script does the one part that needs no token:
it reads those files from the public raw URL of the `status` branch and writes
one report.

    python3 scripts/uptime.py report --contract contract/contract.json --out status/health-report.json
    python3 scripts/uptime.py table --source-root clones --out uptime/health-table.json

A repository whose status file is missing or unreadable is named in the report.
It is not an error: a repository that has not run its self-check yet has no
file, and the report says so.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from workflow_text import (
    PlainArgumentParser,
    WorkflowParseError,
    WorkflowReadError,
    flow_root_state,
    load_yaml,
    read_workflow_file,
    short_text,
    workflow_scan,
)

RAW = "https://raw.githubusercontent.com"
DEFAULT_WINDOW = "02:00-03:00"
DEFAULT_TZ = "America/Chicago"
STATUS_PATH = "status/health.json"
STATUS_BRANCH = "status"
MAX_INPUT_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
MIN_TIME = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


# --- time helpers ----------------------------------------------------------


def parse_window(text):
    """Return (start, end) minutes of the day for 'HH:MM-HH:MM'."""
    if not isinstance(text, str):
        raise ValueError("window must look like 02:00-03:00, got %r" % text)
    match = re.fullmatch(r"(\d{2}):(\d{2})-(\d{2}):(\d{2})", text.strip())
    if not match:
        raise ValueError("window must look like 02:00-03:00, got %r" % text)
    values = [int(match.group(index)) for index in range(1, 5)]
    if values[0] > 23 or values[2] > 23 or values[1] > 59 or values[3] > 59:
        raise ValueError("window time is out of range %r" % text)
    start = values[0] * 60 + values[1]
    end = values[2] * 60 + values[3]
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
    text = str(field).strip()
    if not text:
        raise ValueError("empty cron field")
    for part in text.split(","):
        step = 1
        if "/" in part:
            part, step_text = part.split("/", 1)
            if not step_text.isdigit() or int(step_text) <= 0:
                raise ValueError("bad cron step %r" % step_text)
            step = int(step_text)
        if part == "*":
            first, last = low, high
        elif "-" in part:
            bits = part.split("-", 1)
            if not all(bit.isdigit() for bit in bits):
                raise ValueError("bad cron range %r" % part)
            first, last = int(bits[0]), int(bits[1])
        else:
            if not part.isdigit():
                raise ValueError("bad cron value %r" % part)
            first = last = int(part)
        if first < low or last > high or first > last:
            raise ValueError("cron value out of range %r" % part)
        out.update(range(first, last + 1, step))
    if not out:
        raise ValueError("cron field is empty")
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
    try:
        times = occurrences(cron, now - dt.timedelta(days=70), days=140)
    except (TypeError, ValueError, OverflowError):
        return 0
    if len(times) < 2:
        return 0
    gaps = sorted((later - earlier).total_seconds() / 60 for earlier, later in zip(times, times[1:]))
    return int(gaps[len(gaps) // 2])


CRON_LINE = re.compile(r"^\s*-\s*cron:\s*['\"]?([^'\"#\n]+?)['\"]?\s*(?:#.*)?$", re.MULTILINE)
NAME_LINE = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)
SECRET_REF = re.compile(r"secrets\.([A-Z0-9_]+)")


def read_workflow(path, now):
    """Return the scheduled entries of one workflow file."""
    try:
        text = read_workflow_file(path)
    except WorkflowReadError as error:
        raise ValueError("%s: %s" % (path, short_text(error, 160)))
    filename = os.path.basename(path)
    if not text.strip():
        raise ValueError("%s: workflow file is empty" % path)
    if "\x00" in text:
        raise ValueError("%s: workflow contains a NUL byte" % path)
    is_flow, flow_problem = flow_root_state(text)
    if is_flow:
        raise ValueError("%s: %s" % (path, flow_problem or "flow-style workflow is not supported"))
    try:
        doc = load_yaml(text, strict=True)
    except (WorkflowParseError, ValueError) as error:
        raise ValueError("%s: %s" % (path, short_text(error, 160)))
    data = doc.data if isinstance(doc.data, dict) else {}
    triggers = data.get("on")
    if not isinstance(triggers, dict) or "schedule" not in triggers:
        return []
    node = triggers.get("schedule")
    crons = []
    if isinstance(node, list):
        for entry in node:
            if not isinstance(entry, dict) or "cron" not in entry:
                raise ValueError("%s: schedule entry is not an object with cron" % path)
            cron = entry.get("cron")
            if not isinstance(cron, str) or not cron.strip():
                raise ValueError("%s: schedule cron is not text" % path)
            cron = cron.strip().strip("'\"")
            if cron in crons:
                raise ValueError("%s: duplicate cron line %s" % (path, short_text(cron, 60)))
            crons.append(cron)
    elif isinstance(node, dict):
        cron = node.get("cron")
        if not isinstance(cron, str) or not cron.strip():
            raise ValueError("%s: schedule cron is not text" % path)
        crons.append(cron.strip().strip("'\""))
    elif node is not None:
        raise ValueError("%s: schedule trigger has an unreadable shape" % path)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        name = filename
    name = short_text(name.strip().strip("'\""), 160) or filename
    requires = sorted(set(SECRET_REF.findall(text)))
    entries = []
    for cron in crons:
        period = period_minutes(cron, now)
        if period <= 0:
            raise ValueError("%s: cron line cannot be read: %s" % (path, short_text(cron, 80)))
        entries.append({
            "name": name,
            "path": ".github/workflows/" + filename,
            "cron": cron,
            "period_minutes": period,
            "requires": requires,
        })
    return entries


def build_table(source_root, owner="KingVacua", now=None):
    """Build the table from local checkouts, one directory per repo."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(owner, str) or not REPO_RE.fullmatch(owner + "/x"):
        raise ValueError("owner must be a plain name")
    if not os.path.isdir(source_root):
        raise ValueError("%s: source root is not a directory" % source_root)
    try:
        entries = sorted(os.listdir(source_root))
    except OSError as error:
        raise ValueError("%s: source root cannot be read (%s)" % (source_root, error.strerror or error))
    repos = []
    for entry in entries:
        repo_root = os.path.join(source_root, entry)
        if os.path.islink(repo_root) or not os.path.isdir(repo_root):
            if os.path.islink(repo_root):
                raise ValueError("%s: repository is a symlink" % repo_root)
            continue
        paths, problems = workflow_scan(repo_root)
        if problems:
            rel, problem = problems[0]
            raise ValueError("%s: %s" % (os.path.join(repo_root, rel), problem))
        workflows = []
        for path in sorted(paths):
            workflows.extend(read_workflow(path, now))
        if not workflows:
            continue
        repos.append({"repo": owner + "/" + entry, "workflows": workflows})
    if not repos:
        raise ValueError("%s: no repositories with scheduled workflows found" % source_root)
    return {"schema_version": 1, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "repos": repos}


def keep_plans(old_table, new_table):
    """Keep the hand-edited `self_check` plan of every repo."""
    if not isinstance(old_table, dict) or not isinstance(old_table.get("repos"), list):
        raise ValueError("old table has no repos list")
    if not isinstance(new_table, dict) or not isinstance(new_table.get("repos"), list):
        raise ValueError("new table has no repos list")
    old = {}
    for entry in old_table["repos"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("repo"), str):
            raise ValueError("old table has a repo entry that is not an object with a repo name")
        if entry["repo"] in old:
            raise ValueError("old table has a duplicate repo entry for %s" % short_text(entry["repo"], 80))
        old[entry["repo"]] = entry
    for entry in new_table["repos"]:
        previous = old.get(entry["repo"])
        if previous and "self_check" in previous:
            if not isinstance(previous["self_check"], dict):
                raise ValueError("old table self_check for %s is not an object" % short_text(entry["repo"], 80))
            entry["self_check"] = previous["self_check"]
    return new_table


# --- the report ------------------------------------------------------------


def _parse_time(value, now=None):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    moment = moment.astimezone(dt.timezone.utc)
    if moment < MIN_TIME:
        return None
    if now is not None and moment > now + dt.timedelta(minutes=1):
        return None
    return moment


def fetch_status(repo, opener=urllib.request.urlopen, branch=STATUS_BRANCH, now=None):
    """Read one repository's status file from the public raw URL. No token."""
    if not isinstance(repo, str) or not REPO_RE.fullmatch(repo.strip("/")):
        return {"repo": short_text(repo, 80), "state": "unreadable", "reason": "repository name is not owner/name"}
    repo = repo.strip("/")
    url = "%s/%s/%s/%s" % (RAW, repo, branch, STATUS_PATH)
    request = urllib.request.Request(url, headers={"User-Agent": "kingvacua-uptime-report"})
    try:
        with opener(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {"repo": repo, "state": "missing", "reason": "no %s on %s branch" % (STATUS_PATH, branch)}
        return {"repo": repo, "state": "unreadable", "reason": "HTTP %d" % error.code}
    except Exception as error:  # a network error is a report line, not a failure
        return {"repo": repo, "state": "unreadable", "reason": short_text(error, 200)}
    if not isinstance(raw, (bytes, bytearray)):
        return {"repo": repo, "state": "unreadable", "reason": "the file is not bytes"}
    if len(raw) > MAX_RESPONSE_BYTES:
        return {"repo": repo, "state": "unreadable", "reason": "the file is larger than the size limit"}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"repo": repo, "state": "unreadable", "reason": "the file is not valid UTF-8"}
    if not text.strip():
        return {"repo": repo, "state": "unreadable", "reason": "the file is empty"}
    try:
        data = json.loads(text)
    except ValueError:
        return {"repo": repo, "state": "unreadable", "reason": "the file is not JSON"}
    if not isinstance(data, dict):
        return {"repo": repo, "state": "unreadable", "reason": "the file is not a JSON object"}
    repos = data.get("repos")
    if not isinstance(repos, list) or not repos:
        return {"repo": repo, "state": "unreadable", "reason": "the file has no repos list"}
    own = repos[0]
    if not isinstance(own, dict):
        return {"repo": repo, "state": "unreadable", "reason": "the first repo entry is not an object"}
    if own.get("repo") != repo:
        return {"repo": repo, "state": "unreadable", "reason": "the status file is for a different repository"}
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    checked = _parse_time(own.get("checked_at"), now)
    if checked is None:
        return {"repo": repo, "state": "unreadable", "reason": "checked_at is missing, unreadable, or in the future"}
    maintenance = own.get("maintenance")
    if not isinstance(maintenance, bool):
        return {"repo": repo, "state": "unreadable", "reason": "maintenance is not true or false"}
    newest = own.get("newest")
    if newest is not None:
        if not isinstance(newest, dict):
            return {"repo": repo, "state": "unreadable", "reason": "newest is not an object"}
        for key in ("workflow", "sha", "conclusion", "started_at"):
            value = newest.get(key)
            if value is not None and not isinstance(value, str):
                return {"repo": repo, "state": "unreadable", "reason": "newest.%s is not text" % key}
    lists = {}
    for key in ("failed", "late", "healed", "skipped"):
        value = own.get(key)
        if not isinstance(value, list):
            return {"repo": repo, "state": "unreadable", "reason": "%s is not a list" % key}
        for item in value:
            if not isinstance(item, dict):
                return {"repo": repo, "state": "unreadable", "reason": "%s has an entry that is not an object" % key}
        lists[key] = value
    return {
        "repo": repo,
        "state": "ok",
        "checked_at": checked.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "maintenance": maintenance,
        "newest": newest,
        "failed": lists["failed"],
        "late": lists["late"],
        "healed": lists["healed"],
        "skipped": lists["skipped"],
    }


def build_report(contract, now, window, tz, opener=urllib.request.urlopen):
    """One line per repository in the contract."""
    if not isinstance(contract, dict) or not isinstance(contract.get("repos"), dict) or not contract.get("repos"):
        raise ValueError("contract has no repos object with at least one repository")
    start, end = local_day_range(now, window, tz)
    rows = []
    for repo in sorted(contract["repos"]):
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
            raise ValueError("contract has a repository name that is not owner/name: %s" % short_text(repo, 80))
        rows.append(fetch_status(repo, opener=opener, now=now))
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
    path = os.path.abspath(path)
    text = json.dumps(payload, indent=2) + "\n"
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise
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


def load_json(path, default=None, missing_ok=True):
    if not os.path.lexists(path):
        if missing_ok:
            return default
        raise ValueError("%s: is missing" % path)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ValueError("%s: cannot be read (%s)" % (path, error.strerror or error))
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("%s: is larger than the %d-byte size limit" % (path, MAX_INPUT_BYTES))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("%s: is not valid UTF-8 text" % path)
    if not text.strip():
        raise ValueError("%s: is empty" % path)
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("%s: is not valid JSON" % path)
    if not isinstance(data, dict):
        raise ValueError("%s: must be a JSON object" % path)
    return data


def main(argv=None):
    parser = PlainArgumentParser(description="Read every repo's own status file.")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=PlainArgumentParser)

    report = sub.add_parser("report")
    report.add_argument("--contract", required=True)
    report.add_argument("--out", required=True)
    report.add_argument("--window", default=DEFAULT_WINDOW)
    report.add_argument("--tz", default=DEFAULT_TZ)
    report.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))

    table = sub.add_parser("table")
    table.add_argument("--source-root", required=True)
    table.add_argument("--out", required=True)

    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % short_text(error, 240), file=sys.stderr)
        return 1
    now = dt.datetime.now(dt.timezone.utc)

    try:
        if args.command == "table":
            fresh = build_table(args.source_root, now=now)
            if os.path.lexists(args.out):
                fresh = keep_plans(load_json(args.out, missing_ok=False), fresh)
            text = json.dumps(fresh, indent=2) + "\n"
            out_path = os.path.abspath(args.out)
            folder = os.path.dirname(out_path)
            os.makedirs(folder, exist_ok=True)
            fd, temp_path = tempfile.mkstemp(prefix=".tmp-", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(text)
                os.replace(temp_path, out_path)
            except Exception:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
                raise
            print("Wrote %s with %d repos." % (args.out, len(fresh["repos"])))
            return 0

        contract = load_json(args.contract, missing_ok=False)
        repos = contract.get("repos")
        if not isinstance(repos, dict) or not repos:
            raise ValueError("%s: has no repos object with at least one repository" % args.contract)
        try:
            payload = build_report(contract, now, args.window, args.tz)
        except ValueError as error:
            raise ValueError("%s: %s" % (args.contract, error))
        write_report(args.out, payload)
        text = summary_text(payload)
        print(text)
        if args.summary:
            with open(args.summary, "a", encoding="utf-8") as handle:
                handle.write(text)
        return 0
    except (ValueError, OSError) as error:
        print("Error: %s" % short_text(error, 400), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
