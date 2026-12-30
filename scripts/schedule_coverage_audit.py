#!/usr/bin/env python3
"""Audit schedule coverage across the contract repositories.

Read-only.  For every repository in contract/contract.json this script reads
each `.github/workflows/*.yml` and `*.yaml` file, keeps every workflow that has
an `on: schedule:` trigger, and records:

- repository, workflow file and workflow name;
- every cron string, a plain-English reading of it and its next fire time in
  America/Chicago;
- every job name and its timeout-minutes value;
- whether workflow_dispatch is also present;
- the newest run on main from the GitHub API when the API answers
  (id, conclusion, created_at).

A workflow is a gap when it has no workflow_dispatch, its cron cannot be
parsed, its cron fires less often than weekly, its newest run on main failed
or does not exist in the last 7 days, any job has no timeout-minutes or a
timeout above 60, or the snapshot records a schedule that is now removed.

Hard gaps (fail --check): unparsable cron, scheduled workflow with no newest
run on main in the last 7 days, a newest run for a different workflow, a
scheduled job with no timeout-minutes or a timeout above 60, or a scheduled
workflow removed since the snapshot.
Soft gaps (reported, do not fail --check): no workflow_dispatch, cron less
often than weekly, a newest run that failed, or a scheduled workflow added
since the snapshot.

The snapshot at data/schedule-coverage.json lists every scheduled workflow,
its repo, file and crons.  The audit compares the live scan with it and prints
added and removed workflows.  Only `--write-snapshot` changes the snapshot.
Every run also rewrites docs/schedule-gaps.md with one row per soft gap.

Report mode prints one summary line and one Markdown table and always exits 0.
`--check` runs the same scan and exits 1 only on a hard gap.  Usage or
contract errors exit 2.  The script never edits another repository, a
workflow, a run or an issue.

Usage:
    python3 scripts/schedule_coverage_audit.py [--contract contract/contract.json]
    python3 scripts/schedule_coverage_audit.py --check
    python3 scripts/schedule_coverage_audit.py --clones clones --check
    python3 scripts/schedule_coverage_audit.py --repo KingVacua/Orca
    python3 scripts/schedule_coverage_audit.py --write-snapshot

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
DEFAULT_SNAPSHOT = os.path.join(HERE, "..", "data", "schedule-coverage.json")
DEFAULT_REVIEW = os.path.join(HERE, "..", "docs", "schedule-gaps.md")
MAX_TIMEOUT_MINUTES = 60
sys.path.insert(0, HERE)

import github_request  # noqa: E402
import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

CHICAGO = ZoneInfo("America/Chicago")
REQUEST_TIMEOUT = 10
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
RETRY_ATTEMPTS = 2
RETRY_DELAY = 0.5
REPO_RUNS_PER_PAGE = 100
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
WEEK = dt.timedelta(days=7)
WEEKDAY_NAMES = (
    "Sundays",
    "Mondays",
    "Tuesdays",
    "Wednesdays",
    "Thursdays",
    "Fridays",
    "Saturdays",
)
MONTH_NAMES = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
SCHEDULE_LINE_RE = re.compile(r"(?m)^\s*['\"]?schedule['\"]?\s*:")


class AuditError(RuntimeError):
    """Base error for a scan that cannot run."""


class ApiError(AuditError):
    """One GitHub API call failed or returned an unusable response."""


class CronError(ValueError):
    """A cron line is not valid five-field cron syntax."""


def short_reason(error, limit=240):
    """Collapse one error to a short plain line."""
    text = " ".join(str(error).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def resolve_now(value=None):
    """Return one UTC scan timestamp."""
    if value is None:
        value = dt.datetime.now(dt.timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        value = dt.datetime.fromisoformat(text)
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def parse_time(value):
    """Parse one ISO timestamp into a UTC datetime, or return None."""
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
    return moment.astimezone(dt.timezone.utc)


# --- cron parsing and plain reading ----------------------------------------


def parse_schedule(cron):
    """Parse one five-field cron into expanded sets, reusing schedule_map."""
    text = str(cron).strip()
    fields = text.split()
    if len(fields) != 5:
        raise CronError("cron must have 5 fields, got %d: %r" % (len(fields), text))
    schedule_map.parse_cron(text)
    minutes = sorted(schedule_map.expand_field(fields[0], 0, 59, "minute"))
    hours = sorted(schedule_map.expand_field(fields[1], 0, 23, "hour"))
    doms = sorted(schedule_map.expand_field(fields[2], 1, 31, "day of month"))
    months = sorted(schedule_map.expand_field(fields[3], 1, 12, "month"))
    dows = sorted(
        {int(value) % 7 for value in schedule_map.expand_field(fields[4], 0, 7, "day of week")}
    )
    return {
        "raw": text,
        "fields": fields,
        "minutes": minutes,
        "hours": hours,
        "doms": doms,
        "months": months,
        "dows": dows,
        "dom_restricted": fields[2].strip() != "*",
        "month_restricted": fields[3].strip() != "*",
        "dow_restricted": fields[4].strip() != "*",
    }


def _day_matches(day, parsed):
    if parsed["month_restricted"] and day.month not in parsed["months"]:
        return False
    dom_ok = day.day in parsed["doms"] if parsed["dom_restricted"] else True
    dow_ok = (day.isoweekday() % 7) in parsed["dows"] if parsed["dow_restricted"] else True
    if parsed["dom_restricted"] and parsed["dow_restricted"]:
        return dom_ok or dow_ok
    if parsed["dom_restricted"]:
        return dom_ok
    if parsed["dow_restricted"]:
        return dow_ok
    return True


def next_fire_utc(parsed, after):
    """Return the first UTC firing time strictly after `after`."""
    after = resolve_now(after)
    start = after.date()
    for offset in range(0, 366 * 8 + 1):
        day = start + dt.timedelta(days=offset)
        if not _day_matches(day, parsed):
            continue
        for hour in parsed["hours"]:
            for minute in parsed["minutes"]:
                moment = dt.datetime(
                    day.year, day.month, day.day, hour, minute, tzinfo=dt.timezone.utc
                )
                if moment > after:
                    return moment
    raise CronError("no firing time found in the next 8 years")


def _next_fires(cron, after, count=2):
    parsed = parse_schedule(cron)
    fires = []
    cursor = resolve_now(after)
    for _index in range(count):
        cursor = next_fire_utc(parsed, cursor)
        fires.append(cursor)
    return parsed, fires


def _join_words(items):
    items = [str(item) for item in items]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return "%s and %s" % (items[0], items[1])
    return "%s and %s" % (", ".join(items[:-1]), items[-1])


def _local_hhmm(moment):
    return moment.astimezone(CHICAGO).strftime("%H:%M")


def _chicago_for_utc(day, hour, minute):
    moment = dt.datetime(
        day.year, day.month, day.day, hour, minute, tzinfo=dt.timezone.utc
    )
    return moment.astimezone(CHICAGO)


def _day_phrase(parsed):
    month = ""
    if parsed["month_restricted"]:
        month = _join_words(MONTH_NAMES[value] for value in parsed["months"]) + " "
    if not parsed["dom_restricted"] and not parsed["dow_restricted"]:
        return month + "every day"
    if parsed["dow_restricted"] and not parsed["dom_restricted"]:
        dows = set(parsed["dows"])
        if dows == {1, 2, 3, 4, 5}:
            return month + "weekdays"
        if dows == {0, 6}:
            return month + "weekends"
        return month + _join_words(WEEKDAY_NAMES[value] for value in parsed["dows"])
    if parsed["dom_restricted"] and not parsed["dow_restricted"]:
        if len(parsed["doms"]) == 1:
            return month + "day %d of each month" % parsed["doms"][0]
        return month + "days %s of each month" % _join_words(parsed["doms"])
    return month + "days matching day %s or weekday %s" % (
        _join_words(parsed["doms"]),
        _join_words(WEEKDAY_NAMES[value] for value in parsed["dows"]),
    )


def _time_phrase(parsed, next_fire, next_local):
    minute_field = parsed["fields"][0].strip()
    hour_field = parsed["fields"][1].strip()
    minutes = parsed["minutes"]
    hours = parsed["hours"]

    if minute_field == "*" and hour_field == "*":
        return "every minute"
    if hour_field == "*":
        step = re.fullmatch(r"\*/(\d+)", minute_field) or re.fullmatch(
            r"0-59/(\d+)", minute_field
        )
        if step:
            amount = int(step.group(1))
            return "every minute" if amount == 1 else "every %d minutes" % amount
        if len(minutes) == 1:
            return "every hour at :%02d" % minutes[0]
        return "every hour at minutes %s" % _join_words("%02d" % value for value in minutes)
    if minute_field == "*":
        start = _chicago_for_utc(next_fire.date(), hours[0], 0)
        end = _chicago_for_utc(next_fire.date(), hours[-1], 0)
        return "every minute during hours %s to %s CT" % (
            _local_hhmm(start),
            _local_hhmm(end),
        )

    day = next_fire.date()
    if len(minutes) == 1 and len(hours) == 1:
        return "%s CT" % next_local.strftime("%H:%M")
    if len(minutes) == 1:
        local_times = sorted(
            {
                _chicago_for_utc(day, hour, minutes[0]).strftime("%H:%M")
                for hour in hours
            }
        )
        if len(local_times) <= 6:
            return "%s CT" % _join_words(local_times)
        return "%s to %s CT" % (local_times[0], local_times[-1])
    if len(hours) == 1:
        local_hour = _chicago_for_utc(day, hours[0], minutes[0]).strftime("%H:%M")
        return "at minutes %s of the %s CT hour" % (
            _join_words("%02d" % value for value in minutes),
            local_hour[:2],
        )
    contiguous = hours == list(range(hours[0], hours[-1] + 1))
    minute_words = _join_words("%02d" % value for value in minutes)
    if contiguous:
        start = _chicago_for_utc(day, hours[0], minutes[0])
        end = _chicago_for_utc(day, hours[-1], minutes[-1])
        return "at minutes %s, %s to %s CT" % (
            minute_words,
            _local_hhmm(start),
            _local_hhmm(end),
        )
    local_hours = sorted(
        {
            _chicago_for_utc(day, hour, minutes[0]).strftime("%H:%M")
            for hour in hours
        }
    )
    if len(local_hours) <= 6:
        return "at minutes %s, hours %s CT" % (
            minute_words,
            _join_words(local_hours),
        )
    return "at minutes %s, %s to %s CT" % (
        minute_words,
        local_hours[0],
        local_hours[-1],
    )


def describe_cron(cron, now=None):
    """Return plain words and the next fire time in America/Chicago."""
    now = resolve_now(now)
    parsed, fires = _next_fires(cron, now, count=2)
    next_fire = fires[0]
    next_local = next_fire.astimezone(CHICAGO)
    time_phrase = _time_phrase(parsed, next_fire, next_local)
    if time_phrase.startswith("every "):
        plain = time_phrase
    elif re.fullmatch(r"\d\d:\d\d CT", time_phrase):
        plain = "%s %s" % (_day_phrase(parsed), time_phrase)
    elif time_phrase.startswith("at "):
        plain = "%s %s" % (_day_phrase(parsed), time_phrase)
    else:
        plain = "%s at %s" % (_day_phrase(parsed), time_phrase)
    plain = " ".join(plain.split())
    return {
        "cron": parsed["raw"],
        "plain": plain,
        "next_fire_ct": next_local.strftime("%Y-%m-%d %H:%M CT"),
        "next_fire_utc": next_fire.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "interval": fires[1] - fires[0],
    }


# --- GitHub API client ------------------------------------------------------


def _api_error(error):
    code = getattr(error, "code", None)
    if code is None:
        match = re.search(r"HTTP (\d{3})", str(error))
        if match:
            code = int(match.group(1))
    if code in (403, 429):
        return ApiError(
            "GitHub API refused the request (HTTP %d); newest run unknown: %s"
            % (code, short_reason(error))
        )
    return ApiError(short_reason(error))


class Client:
    """Small read-only GitHub API client."""

    def __init__(
        self,
        token=None,
        base="https://api.github.com",
        timeout=REQUEST_TIMEOUT,
        opener=None,
        retry_attempts=RETRY_ATTEMPTS,
        retry_delay=RETRY_DELAY,
    ):
        self.token = (
            token
            or os.environ.get("GH_TOKEN")
            or os.environ.get("GITHUB_TOKEN")
            or ""
        ).strip()
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.opener = opener
        self.retry_attempts = max(1, int(retry_attempts))
        self.retry_delay = float(retry_delay)
        self.calls = 0
        self._repo_runs = {}
        self.map_client = schedule_map.Client(
            token=self.token, base=self.base, timeout=30
        )

    def get_tarball(self, repo):
        return self.map_client.get_tarball(repo)

    def _get_json(self, path):
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "kingvacua-schedule-coverage",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token

        def count_call():
            self.calls += 1

        try:
            raw = github_request.request_bytes(
                self.base + path,
                headers=headers,
                timeout=self.timeout,
                opener=self.opener,
                retry_attempts=self.retry_attempts,
                base_delay=self.retry_delay,
                max_bytes=MAX_RESPONSE_BYTES,
                display_path=path,
                on_attempt=count_call,
            )
        except github_request.RequestFailed as error:
            raise _api_error(error) from error
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            return json.loads(text) if text else {}
        except Exception as error:  # noqa: BLE001 - bad JSON is one plain line
            raise ApiError("invalid JSON response: %s" % short_reason(error)) from error

    def _load_repo_runs(self, repo):
        if repo in self._repo_runs:
            return self._repo_runs[repo]
        query = urllib.parse.urlencode(
            {"branch": "main", "per_page": str(REPO_RUNS_PER_PAGE)}
        )
        path = "/repos/%s/actions/runs?%s" % (
            urllib.parse.quote(str(repo).strip("/"), safe="/"),
            query,
        )
        payload = self._get_json(path)
        runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
        if not isinstance(runs, list):
            raise ApiError("response has no workflow_runs list")
        by_path = {}
        for run in runs:
            if not isinstance(run, dict):
                continue
            run_path = str(run.get("path") or "").replace("\\", "/")
            if run_path and run_path not in by_path:
                by_path[run_path] = run
        self._repo_runs[repo] = by_path
        return by_path

    def newest_run(self, repo, workflow_file):
        """Return the newest run on main for one workflow, or None."""
        runs = self._load_repo_runs(repo)
        run = runs.get(workflow_file)
        if run is None:
            query = urllib.parse.urlencode({"branch": "main", "per_page": "1"})
            path = "/repos/%s/actions/workflows/%s/runs?%s" % (
                urllib.parse.quote(str(repo).strip("/"), safe="/"),
                urllib.parse.quote(str(workflow_file), safe=""),
                query,
            )
            payload = self._get_json(path)
            items = payload.get("workflow_runs") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                raise ApiError("response has no workflow_runs list")
            run = items[0] if items else None
        if run is None:
            return None
        return {
            "id": run.get("id"),
            "conclusion": run.get("conclusion"),
            "created_at": run.get("created_at"),
            "workflow": run.get("path"),
            "name": run.get("name"),
        }


# --- workflow scan ----------------------------------------------------------


def _triggers_present(doc):
    triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
    if isinstance(triggers, dict):
        return "schedule" in triggers, "workflow_dispatch" in triggers
    if isinstance(triggers, list):
        names = {str(item) for item in triggers}
        return "schedule" in names, "workflow_dispatch" in names
    if isinstance(triggers, str):
        return triggers == "schedule", triggers == "workflow_dispatch"
    return False, False


def _timeout_value(job):
    if not isinstance(job, dict) or "timeout-minutes" not in job:
        return None
    value = job.get("timeout-minutes")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _record_shell(repo, workflow_file, name):
    return {
        "repo": repo,
        "workflow": workflow_file,
        "name": name,
        "crons": [],
        "jobs": [],
        "workflow_dispatch": False,
        "newest_run": None,
        "api_error": None,
        "hard_gaps": [],
        "soft_gaps": [],
    }


def _read_workflow_text(repo, workflow_file, text, client, now):
    name = os.path.splitext(os.path.basename(workflow_file))[0]
    try:
        doc = workflow_text.load_yaml(text)
    except Exception as error:  # noqa: BLE001 - one unreadable file is one gap
        if not SCHEDULE_LINE_RE.search(text):
            return None
        record = _record_shell(repo, workflow_file, name)
        record["hard_gaps"].append("cannot parse workflow YAML: %s" % short_reason(error))
        return _attach_newest_run(record, client, now)
    has_schedule, has_dispatch = _triggers_present(doc)
    if not has_schedule:
        return None
    workflow_name = doc.data.get("name") if isinstance(doc.data, dict) else None
    if not isinstance(workflow_name, str) or not workflow_name.strip():
        workflow_name = name
    record = _record_shell(repo, workflow_file, workflow_name.strip())
    record["workflow_dispatch"] = bool(has_dispatch)
    if not has_dispatch:
        record["soft_gaps"].append("no workflow_dispatch trigger")

    try:
        schedules = schedule_map.schedules_from_doc(doc)
    except Exception as error:  # noqa: BLE001 - one bad schedule is one gap
        record["hard_gaps"].append("unparsable cron: %s" % short_reason(error))
        schedules = []
    if not schedules:
        if not any(gap.startswith("unparsable cron") for gap in record["hard_gaps"]):
            record["hard_gaps"].append("schedule trigger has no cron lines")
    valid_intervals = []
    for cron, _line in schedules:
        try:
            described = describe_cron(cron, now)
        except Exception as error:  # noqa: BLE001 - unparsable cron is one hard gap
            record["crons"].append(
                {
                    "cron": str(cron),
                    "plain": None,
                    "next_fire_ct": None,
                    "next_fire_utc": None,
                }
            )
            record["hard_gaps"].append(
                "unparsable cron %r: %s" % (str(cron), short_reason(error))
            )
            continue
        record["crons"].append(
            {
                "cron": described["cron"],
                "plain": described["plain"],
                "next_fire_ct": described["next_fire_ct"],
                "next_fire_utc": described["next_fire_utc"],
            }
        )
        valid_intervals.append(described["interval"])
    if valid_intervals and min(valid_intervals) > WEEK + dt.timedelta(minutes=1):
        shortest = min(valid_intervals)
        days = shortest.total_seconds() / 86400.0
        record["soft_gaps"].append(
            "cron fires less often than weekly (about %.0f days)" % days
        )

    jobs_node = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    if isinstance(jobs_node, dict):
        for job_name, job in jobs_node.items():
            timeout = _timeout_value(job)
            record["jobs"].append(
                {"name": str(job_name), "timeout_minutes": timeout}
            )
            if timeout is None:
                record["hard_gaps"].append(
                    "job %r has no timeout-minutes" % str(job_name)
                )
            elif timeout > MAX_TIMEOUT_MINUTES:
                record["hard_gaps"].append(
                    "job %r has timeout-minutes %d (above %d)"
                    % (str(job_name), timeout, MAX_TIMEOUT_MINUTES)
                )
            elif timeout < 1:
                record["hard_gaps"].append(
                    "job %r has timeout-minutes %d (below 1)"
                    % (str(job_name), timeout)
                )
    return _attach_newest_run(record, client, now)


def _attach_newest_run(record, client, now):
    try:
        run = client.newest_run(record["repo"], record["workflow"])
    except Exception as error:  # noqa: BLE001 - API error is shown in the table
        record["api_error"] = short_reason(error)
        return record
    if run is None:
        record["hard_gaps"].append("no newest run on main in the last 7 days (no run found)")
        return record
    run_workflow = str(run.get("workflow") or "").replace("\\", "/")
    if run_workflow and run_workflow != record["workflow"]:
        record["newest_run"] = {
            "id": run.get("id"),
            "conclusion": run.get("conclusion"),
            "created_at": run.get("created_at"),
        }
        record["hard_gaps"].append(
            "newest run on main is for another workflow (path=%s)" % run_workflow
        )
        return record
    record["newest_run"] = {
        "id": run.get("id"),
        "conclusion": run.get("conclusion"),
        "created_at": run.get("created_at"),
    }
    created = parse_time(run.get("created_at"))
    if created is None:
        record["api_error"] = "newest run has no readable created_at"
        return record
    if created < now - WEEK:
        record["hard_gaps"].append(
            "no newest run on main in the last 7 days (newest %s)"
            % created.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
    conclusion = str(run.get("conclusion") or "").strip().lower()
    if conclusion in FAILED_CONCLUSIONS:
        record["soft_gaps"].append(
            "newest run on main failed (conclusion=%s)" % conclusion
        )
    return record


def audit_files(repo, files, client, now):
    """Return scheduled workflow records for one repository from path -> bytes."""
    records = []
    parse_errors = []
    for rel in sorted(files):
        raw = files[rel]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            parse_errors.append("%s: not valid UTF-8: %s" % (rel, short_reason(error)))
            continue
        try:
            record = _read_workflow_text(repo, rel, text, client, now)
        except Exception as error:  # noqa: BLE001 - one file error is one gap
            record = _record_shell(
                repo, rel, os.path.splitext(os.path.basename(rel))[0]
            )
            record["hard_gaps"].append("cannot read workflow: %s" % short_reason(error))
            record = _attach_newest_run(record, client, now)
        if record is not None:
            records.append(record)
    if parse_errors:
        record = _record_shell(repo, "-", "(unreadable workflow files)")
        for problem in parse_errors:
            record["hard_gaps"].append(problem)
        records.append(record)
    return records


def _find_clone(clones, repo):
    short = repo.split("/", 1)[-1]
    direct = os.path.join(clones, short)
    if os.path.isdir(direct):
        return direct
    flat = repo.replace("/", "-")
    candidate = os.path.join(clones, flat)
    if os.path.isdir(candidate):
        return candidate
    candidate = os.path.join(clones, repo)
    if os.path.isdir(candidate):
        return candidate
    return None


def scan_local(repo, root, client, now):
    files, errors = schedule_map.local_workflow_files(root)
    records = audit_files(repo, files, client, now)
    if errors:
        record = _record_shell(repo, "-", "(unreadable workflow files)")
        for error in errors:
            record["hard_gaps"].append(
                "%s: %s" % (error.get("file", "-"), error.get("message", "unreadable"))
            )
        records.append(record)
    return records


def scan_api(repo, client, now):
    try:
        payload = client.get_tarball(repo)
        files = schedule_map.tarball_workflow_files(bytes(payload))
    except Exception as error:  # noqa: BLE001 - one repo error is one hard gap
        record = _record_shell(repo, "-", "(repository scan failed)")
        record["hard_gaps"].append("cannot read repository workflows: %s" % short_reason(error))
        return [record]
    return audit_files(repo, files, client, now)


# --- snapshot drift and soft gap review ------------------------------------


def _crons_of(record):
    return [str(item["cron"]) for item in record.get("crons") or [] if item.get("cron")]


def snapshot_entries(records):
    """Return the small sorted snapshot list of repo, file and crons."""
    entries = []
    for record in records:
        if record.get("snapshot_removed"):
            continue
        entries.append(
            {
                "repo": record["repo"],
                "workflow": record["workflow"],
                "crons": _crons_of(record),
            }
        )
    entries.sort(key=lambda item: (item["repo"], item["workflow"]))
    return entries


def load_snapshot(path):
    """Return (entries, found).  A missing file is empty drift, not a crash."""
    if not path or not os.path.exists(path):
        return [], False
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise AuditError("cannot read snapshot %s: %s" % (path, short_reason(error)))
    workflows = data.get("workflows") if isinstance(data, dict) else None
    if not isinstance(workflows, list):
        raise AuditError("snapshot %s has no workflows list" % path)
    entries = []
    for item in workflows:
        if not isinstance(item, dict):
            raise AuditError("snapshot %s has a bad workflow entry" % path)
        repo = item.get("repo")
        workflow = item.get("workflow")
        crons = item.get("crons")
        if not isinstance(repo, str) or not isinstance(workflow, str):
            raise AuditError("snapshot %s has an entry without repo or workflow" % path)
        if not isinstance(crons, list) or not all(isinstance(cron, str) for cron in crons):
            raise AuditError("snapshot %s has an entry with a bad crons list" % path)
        entries.append({"repo": repo, "workflow": workflow, "crons": list(crons)})
    return entries, True


def write_snapshot_file(path, records):
    """Write the snapshot.  This is the only writer of data/schedule-coverage.json."""
    payload = {"schema_version": 1, "workflows": snapshot_entries(records)}
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


def apply_snapshot_diff(records, entries, repo_scope):
    """Compare the live scan with the snapshot and add drift gaps."""
    failed = {
        record["repo"]
        for record in records
        if record["workflow"] == "-"
    }
    current = {
        (record["repo"], record["workflow"]): record
        for record in records
        if not record.get("snapshot_removed")
    }
    snap_map = {
        (entry["repo"], entry["workflow"]): entry
        for entry in entries
        if entry["repo"] in repo_scope and entry["repo"] not in failed
    }
    added = 0
    removed = 0
    for key, record in current.items():
        repo = record["repo"]
        if repo not in repo_scope or repo in failed:
            continue
        old = snap_map.get(key)
        if old is None:
            record["soft_gaps"].append("added scheduled workflow (not in snapshot)")
            added += 1
            continue
        old_crons = sorted(old["crons"])
        new_crons = sorted(_crons_of(record))
        gone = [cron for cron in old_crons if cron not in new_crons]
        fresh = [cron for cron in new_crons if cron not in old_crons]
        if gone:
            record["hard_gaps"].append(
                "snapshot schedule removed: cron %s is no longer present"
                % ", ".join(repr(cron) for cron in gone)
            )
            removed += 1
        if fresh:
            record["soft_gaps"].append(
                "added schedule cron: %s (not in snapshot)"
                % ", ".join(repr(cron) for cron in fresh)
            )
            added += 1
    for key, old in snap_map.items():
        if key in current:
            continue
        repo, workflow = key
        record = _record_shell(
            repo, workflow, os.path.splitext(os.path.basename(workflow))[0]
        )
        record["snapshot_removed"] = True
        old_crons = ", ".join(repr(cron) for cron in old["crons"]) or "(none)"
        record["hard_gaps"].append(
            "removed scheduled workflow: snapshot cron %s is no longer scheduled"
            % old_crons
        )
        records.append(record)
        removed += 1
    return records, added, removed


def soft_gap_kind_and_fix(text):
    """Return (gap kind, what fixing it means) for one soft gap line."""
    if text.startswith("no workflow_dispatch"):
        return (
            "no workflow_dispatch",
            "Add `workflow_dispatch:` under `on:` so a person or the self-check can start the workflow.",
        )
    if text.startswith("cron fires less often than weekly"):
        return (
            "less often than weekly",
            "Keep the monthly schedule if intended, or add a weekly trigger or a manual check.",
        )
    if text.startswith("newest run on main failed"):
        return (
            "newest run failed",
            "Open the run, read the failed job log, fix the cause, and rerun the workflow.",
        )
    if text.startswith("added scheduled workflow"):
        return (
            "added scheduled workflow",
            "Run the audit with `--write-snapshot` and commit `data/schedule-coverage.json`.",
        )
    if text.startswith("added schedule cron"):
        return (
            "added schedule cron",
            "Check the new cron, then run the audit with `--write-snapshot` and commit the snapshot.",
        )
    return text, "Review the gap and fix the workflow or the snapshot."


def review_lines(records, now, summary):
    """Return Markdown lines for docs/schedule-gaps.md."""
    lines = [
        "# Schedule gaps",
        "",
        "Generated by `scripts/schedule_coverage_audit.py` on %s. Do not edit by hand; "
        "each audit run rewrites this file." % now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "",
        summary,
        "",
        "| Repo | Workflow file | Gap kind | What fixing it means |",
        "| --- | --- | --- | --- |",
    ]
    rows = []
    for record in sorted(records, key=lambda item: (item["repo"], item["workflow"])):
        for gap in record["soft_gaps"]:
            kind, fix = soft_gap_kind_and_fix(gap)
            rows.append(
                "| %s | %s | %s | %s |"
                % (
                    _cell(record["repo"]),
                    _cell(record["workflow"]),
                    _cell(kind),
                    _cell(fix),
                )
            )
    lines.extend(rows or ["| - | - | - | No soft gaps in this scan. |"])
    return lines


def write_review_file(path, records, now, summary):
    """Rewrite docs/schedule-gaps.md so it never goes stale."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(review_lines(records, now, summary)) + "\n")


# --- report -----------------------------------------------------------------


def _count_gaps(records):
    hard = sum(len(record["hard_gaps"]) for record in records)
    soft = sum(len(record["soft_gaps"]) for record in records)
    api_errors = sum(1 for record in records if record.get("api_error"))
    return hard, soft, api_errors


def summary_line(records, repos, added=0, removed=0):
    hard, soft, api_errors = _count_gaps(records)
    scheduled = sum(1 for record in records if not record.get("snapshot_removed"))
    line = (
        "Schedule coverage: %d scheduled workflows across %d repos; "
        "%d hard gaps, %d soft gaps; snapshot: %d added, %d removed."
        % (scheduled, repos, hard, soft, added, removed)
    )
    if api_errors:
        line += " %d API errors." % api_errors
    return line


def _cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def _gap_text(record):
    parts = ["H: " + gap for gap in record["hard_gaps"]]
    parts += ["S: " + gap for gap in record["soft_gaps"]]
    return "; ".join(parts) if parts else "-"


def _cron_cell(record):
    if not record["crons"]:
        return "-"
    parts = []
    for item in record["crons"]:
        if item.get("plain"):
            parts.append(
                "`%s` = %s; next %s"
                % (item["cron"], item["plain"], item["next_fire_ct"])
            )
        else:
            parts.append("`%s` = unparsable" % item["cron"])
    return "<br>".join(parts)


def _job_cell(record):
    if not record["jobs"]:
        return "-"
    parts = []
    for job in record["jobs"]:
        timeout = job.get("timeout_minutes")
        parts.append(
            "%s=%s" % (job["name"], "%s" % timeout if timeout is not None else "(none)")
        )
    return ", ".join(parts)


def _run_cell(record):
    if record.get("api_error"):
        return "API error: %s" % record["api_error"]
    run = record.get("newest_run")
    if not run:
        return "none"
    return "id=%s conclusion=%s created_at=%s" % (
        run.get("id"),
        run.get("conclusion"),
        run.get("created_at"),
    )


def table_lines(records):
    ordered = sorted(
        records,
        key=lambda item: (
            0 if item["hard_gaps"] else 1,
            0 if (item["hard_gaps"] or item["soft_gaps"]) else 1,
            item["repo"],
            item["workflow"],
        ),
    )
    lines = [
        "| Repo | Workflow | Name | Cron (plain; next fire CT) | Jobs (timeout-minutes) | Dispatch | Newest run on main | Gaps |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in ordered:
        lines.append(
            "| %s | %s | %s | %s | %s | %s | %s | %s |"
            % (
                _cell(record["repo"]),
                _cell(record["workflow"]),
                _cell(record["name"]),
                _cell(_cron_cell(record)),
                _cell(_job_cell(record)),
                "yes" if record["workflow_dispatch"] else "no",
                _cell(_run_cell(record)),
                _cell(_gap_text(record)),
            )
        )
    return lines


def build_report(records, now, added=0, removed=0):
    hard, soft, api_errors = _count_gaps(records)
    repos = sorted({record["repo"] for record in records if not record.get("snapshot_removed")})
    scheduled = sum(1 for record in records if not record.get("snapshot_removed"))
    return {
        "schema_version": 1,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "repos": len(repos),
            "scheduled_workflows": scheduled,
            "hard_gaps": hard,
            "soft_gaps": soft,
            "api_errors": api_errors,
            "snapshot_added": added,
            "snapshot_removed": removed,
        },
        "summary_line": summary_line(records, len(repos), added, removed),
        "workflows": records,
    }


def load_contract(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise AuditError("cannot read contract %s: %s" % (path, short_reason(error)))
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise AuditError("contract %s has no repos object" % path)
    return sorted(str(name) for name in repos)


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(
        description="Audit scheduled workflow coverage across contract repositories."
    )
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--clones", default=None, help="directory of local repo checkouts")
    parser.add_argument("--repo", default=None, help="one repository owner/name")
    parser.add_argument("--check", action="store_true", help="exit 1 on hard gaps")
    parser.add_argument("--json", action="store_true", help="print JSON instead of the table")
    parser.add_argument("--now", default=None, help="scan timestamp in ISO format")
    parser.add_argument("--snapshot", default=DEFAULT_SNAPSHOT, help="snapshot JSON path")
    parser.add_argument("--review", default=DEFAULT_REVIEW, help="soft gap Markdown path")
    parser.add_argument(
        "--write-snapshot",
        action="store_true",
        help="update the snapshot file with the scheduled workflows found",
    )
    args = parser.parse_args(argv)
    try:
        now_moment = resolve_now(now or args.now)
    except ValueError as error:
        print("Error: bad --now value: %s" % short_reason(error), file=sys.stderr)
        return 2
    try:
        repos = load_contract(args.contract)
    except AuditError as error:
        print("Error: %s" % short_reason(error), file=sys.stderr)
        return 2
    try:
        snapshot, snapshot_found = load_snapshot(args.snapshot)
    except AuditError as error:
        print("Error: %s" % short_reason(error), file=sys.stderr)
        return 2
    if args.repo:
        if args.repo not in repos:
            print("Error: %s is not in the contract" % args.repo, file=sys.stderr)
            return 2
        repos = [args.repo]
    client = client or Client()
    records = []
    for repo in repos:
        if args.clones:
            root = _find_clone(os.path.abspath(args.clones), repo)
            if root is None:
                record = _record_shell(repo, "-", "(clone missing)")
                record["hard_gaps"].append("no local clone found in %s" % args.clones)
                records.append(record)
                continue
            records.extend(scan_local(repo, root, client, now_moment))
        else:
            records.extend(scan_api(repo, client, now_moment))
    records, added, removed = apply_snapshot_diff(records, snapshot, set(repos))
    report = build_report(records, now_moment, added, removed)
    try:
        write_review_file(args.review, records, now_moment, report["summary_line"])
        if args.write_snapshot:
            write_snapshot_file(args.snapshot, records)
    except OSError as error:
        print("Error: cannot write output: %s" % short_reason(error), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(report["summary_line"])
        for line in table_lines(records):
            print(line)
        if not snapshot_found:
            print("Snapshot missing at %s. Run with --write-snapshot to create it." % args.snapshot)
        if added:
            if args.write_snapshot:
                print("%d added scheduled workflow(s) recorded in %s." % (added, args.snapshot))
            else:
                print(
                    "%d added scheduled workflow(s) not in snapshot. "
                    "Run with --write-snapshot to update %s." % (added, args.snapshot)
                )
        if removed:
            if args.write_snapshot:
                print("%d removed scheduled workflow(s) recorded in %s." % (removed, args.snapshot))
            else:
                print(
                    "%d removed scheduled workflow(s) since snapshot. "
                    "Restore the schedule, or run with --write-snapshot to accept it." % removed
                )
        if args.write_snapshot:
            print(
                "Snapshot written: %d scheduled workflows to %s."
                % (len(snapshot_entries(records)), args.snapshot)
            )
    if args.check and report["summary"]["hard_gaps"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
