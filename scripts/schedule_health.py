#!/usr/bin/env python3
"""Check scheduled workflow run health across contract repositories (rule P61).

A scheduled workflow can stop running, or fail every time, while the Actions
page stays quiet. This script reads every workflow with an `on: schedule:` cron
in all 18 contract repositories through the GitHub API, read-only. It reuses
`schedule_map`'s cron expansion (`parse_cron` and `expand_field`) to validate
each cron and work out its expected gap between runs.

For each scheduled workflow it makes one bounded list-runs call on `main`:
`per_page=5`, a small timeout, a short retry and a plain line on failure. It
prints one plain line per scheduled workflow with the repository, workflow
file, cron, expected gap, last run time, last success time and a state:

    OK          a run happened within 2 expected gaps plus grace, and the last 3 are not all failed
    STALE       no run happened within 2 expected gaps plus grace
    FAILING     the last 3 runs all failed
    NEVER RAN   no run exists on main after at least one scheduled time passed since the file first landed
    UNKNOWN     the API call failed or the response could not be read

Grace is one hour, but never less than two hours for gaps of one hour or
under. When at least four recent runs exist, the effective gap is the larger
of the cron gap and the median of their three gaps, so a workflow whose
scheduler normally fires every few hours is not called STALE between normal
runs. A 15 minute job with a 15 minute history is STALE only after 2 hours
30 minutes of silence. A workflow with no `schedule:` trigger is excluded. A workflow whose cron or
YAML cannot be parsed prints one plain line and does not crash. Known and
explained quiet jobs listed in `contract/schedule-health-allow.json` are
hidden from the state counts and the exit code; an allow entry with no reason,
an unknown workflow, or a workflow that now reports a healthy state fails.
The exit code is 1 for STALE, FAILING, NEVER RAN, UNKNOWN, parse errors, API
errors or allow-list errors, 0 when all scheduled workflows are OK or hidden,
and 2 for a usage or contract error.

`--json` prints the same report as one machine-readable object for the ledger.
`--repo owner/name` scans one repository. A positional checkout path checks
one local checkout and still uses the API for run history. `scripts/check_all.py`
calls `check_findings()` for rule P61 on each checkout when a token is
available.

Usage:
    python3 scripts/schedule_health.py [--contract contract/contract.json] [--json]
    python3 scripts/schedule_health.py --repo KingVacua/Orca [--json]
    python3 scripts/schedule_health.py <repo-root> [--repo-name owner/name] [--json]

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
sys.path.insert(0, HERE)

import github_request  # noqa: E402
import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

RULE = "P61"
CAUSE = "K-80"
REQUEST_TIMEOUT = 10
PER_PAGE = 5
RETRY_ATTEMPTS = 2
RETRY_DELAY = 0.5
MAX_RESPONSE_BYTES = 1024 * 1024
GRACE_MINUTES = 60
SHORT_GAP_GRACE_MINUTES = 120
SHORT_GAP_LIMIT_MINUTES = 60
OBSERVED_GAP_RUNS = 4
# Tolerance rule (K-171): a run or first-commit timestamp may sit at most
# FUTURE_TOLERANCE_MINUTES after the one scan timestamp captured at the start
# of the run. A later timestamp is clock skew (UNKNOWN). The STALE comparison
# adds no tolerance: exactly at the threshold is OK, only older is STALE.
FUTURE_TOLERANCE_MINUTES = 1
ALLOWLIST_TOP_FIELDS = ("schema_version", "about", "entries")
ALLOWLIST_ENTRY_FIELDS = ("repo", "workflow", "state", "reason")
COMMIT_PAGE_LIMIT = 100
COMMIT_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
DEFAULT_ALLOWLIST = os.path.join(HERE, "..", "contract", "schedule-health-allow.json")
SELF_HEAL_WORKFLOWS = (
    ".github/workflows/heal-schedules.yml",
    ".github/workflows/self-check.yml",
)
API_REFUSAL_CODES = (403, 429)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
WORKFLOW_RE = re.compile(r"^\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml$")
STATE_LINE_RE = re.compile(r"^\s*#\s*State\s*:\s*(.*?)\s*$", re.IGNORECASE | re.MULTILINE)
GATE_LINE_RE = re.compile(r"^\s*#\s*Gate\s*:\s*\S", re.IGNORECASE | re.MULTILINE)
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
STATES = ("OK", "STALE", "FAILING", "NEVER RAN", "UNKNOWN")
ALLOWED_STATES = ("STALE", "FAILING", "NEVER RAN")


class ScheduleHealthError(RuntimeError):
    """Base error for a health scan that cannot run."""


class ApiError(ScheduleHealthError):
    """One GitHub API call failed or returned an unusable response."""


def short_reason(error, limit=240):
    """Collapse one error to a short plain line."""
    text = " ".join(str(error).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def _api_error(error):
    """Name an API refusal as an error, never as staleness or a clean result."""
    code = getattr(error, "code", None)
    if code is None:
        match = re.search(r"HTTP (\d{3})", str(error))
        if match:
            code = int(match.group(1))
    text = short_reason(error)
    if code in API_REFUSAL_CODES:
        return ApiError(
            "GitHub API refused the request (HTTP %d); not marked clean or stale: %s"
            % (code, text)
        )
    return ApiError(text)


def format_duration(minutes):
    """Return a short duration such as 15m, 6h or 30d."""
    total = int(round(float(minutes)))
    if total < 60:
        return "%dm" % total
    hours, mins = divmod(total, 60)
    if hours < 24:
        return "%dh %dm" % (hours, mins) if mins else "%dh" % hours
    days, hours = divmod(hours, 24)
    return "%dd %dh" % (days, hours) if hours else "%dd" % days


def parse_time(value):
    """Parse one UTC timestamp from a GitHub run, or return None."""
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


def format_time(moment):
    """Format one UTC timestamp in the GitHub API shape."""
    if moment is None:
        return "-"
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_now(now=None):
    """Return the one UTC scan timestamp used for every comparison in a run (K-171)."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc)


def beyond_future_tolerance(moment, now):
    """True when a timestamp is past the one-minute scan tolerance (K-171)."""
    return moment > now + dt.timedelta(minutes=FUTURE_TOLERANCE_MINUTES)


def is_stale_age(age_minutes, threshold_minutes):
    """True only when a run is strictly older than its threshold (K-171)."""
    return age_minutes > threshold_minutes


# --- cron expected gap (uses schedule_map's one expansion) -----------------


def _is_gated_workflow(text):
    """Return True when the workflow header marks it gated with a named gate."""
    states = [match.group(1).strip().lower() for match in STATE_LINE_RE.finditer(text)]
    return states == ["gated"] and bool(GATE_LINE_RE.search(text))


def _is_parked_workflow(text):
    """Return True when the workflow header marks it deliberately parked."""
    states = [match.group(1).strip().lower() for match in STATE_LINE_RE.finditer(text)]
    return states == ["parked"]


def _cron_occurrences(cron, start, days, until=None):
    """Return firing times for one cron in a window, using schedule_map's expansion."""
    fields = str(cron).strip().split()
    times = sorted(schedule_map.parse_cron(cron))
    if not times:
        return []
    day_of_month = schedule_map.expand_field(fields[2], 1, 31, "day of month")
    months = schedule_map.expand_field(fields[3], 1, 12, "month")
    days_of_week = {
        int(value) % 7
        for value in schedule_map.expand_field(fields[4], 0, 7, "day of week")
    }
    dom_restricted = fields[2].strip() != "*"
    dow_restricted = fields[4].strip() != "*"
    month_restricted = fields[3].strip() != "*"
    floor = start.replace(second=0, microsecond=0)
    found = []
    for offset in range(days + 1):
        day = (start + dt.timedelta(days=offset)).date()
        if month_restricted and day.month not in months:
            continue
        dom_ok = day.day in day_of_month if dom_restricted else True
        dow_ok = (day.isoweekday() % 7) in days_of_week if dow_restricted else True
        if dom_restricted and dow_restricted:
            day_ok = dom_ok or dow_ok
        elif dom_restricted:
            day_ok = dom_ok
        elif dow_restricted:
            day_ok = dow_ok
        else:
            day_ok = True
        if not day_ok:
            continue
        for hour, minute in times:
            moment = dt.datetime(
                day.year, day.month, day.day, hour, minute, tzinfo=start.tzinfo
            )
            if moment >= floor and (until is None or moment <= until):
                found.append(moment)
    return found


def stale_grace_minutes(gap):
    """Return the grace in minutes: one hour, or two hours for gaps of one hour or under."""
    if float(gap) <= SHORT_GAP_LIMIT_MINUTES:
        return SHORT_GAP_GRACE_MINUTES
    return GRACE_MINUTES


def stale_threshold_minutes(gap):
    """Return the silence needed before a workflow is STALE."""
    return 2 * gap + stale_grace_minutes(gap)


def last_scheduled_before(cron, now):
    """Return the last cron firing at or before now, using schedule_map's expansion."""
    now = resolve_now(now)
    for days in (2, 14, 140, 800):
        start = now - dt.timedelta(days=days)
        times = _cron_occurrences(cron, start, days, until=now)
        if times:
            return times[-1]
    raise schedule_map.CronError(
        "no scheduled time found in the window before now"
    )


def expected_gap_minutes(cron, now=None):
    """Return the median gap in minutes between cron firings, using schedule_map."""
    now = resolve_now(now)
    last_error = None
    for days in (14, 140, 800):
        try:
            start = now - dt.timedelta(days=days // 2)
            times = _cron_occurrences(cron, start, days)
        except schedule_map.CronError as error:
            raise error
        if len(times) < 2:
            continue
        gaps = sorted(
            (
                (later - earlier).total_seconds() / 60.0
                for earlier, later in zip(times, times[1:])
            )
        )
        return int(gaps[len(gaps) // 2])
    if last_error is not None:
        raise last_error
    raise schedule_map.CronError(
        "not enough firings in the window to work out an expected gap"
    )


# --- workflow discovery -----------------------------------------------------


def _workflow_entries(repo, files, read_errors, now):
    """Parse workflow files into scheduled workflow entries and plain parse errors."""
    parse_errors = list(read_errors or [])
    entries = []
    for rel in sorted(files):
        raw = files[rel]
        if len(raw) > schedule_map.MAX_WORKFLOW_BYTES:
            parse_errors.append(
                {
                    "repo": repo,
                    "file": rel,
                    "line": 1,
                    "message": "file is larger than the %d-byte limit"
                    % schedule_map.MAX_WORKFLOW_BYTES,
                }
            )
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            parse_errors.append(
                {
                    "repo": repo,
                    "file": rel,
                    "line": 1,
                    "message": "not valid UTF-8: %s" % short_reason(error),
                }
            )
            continue
        try:
            doc = workflow_text.load_yaml(text)
            schedules = schedule_map.schedules_from_doc(doc)
        except Exception as error:  # noqa: BLE001 - one bad workflow is a plain line
            parse_errors.append(
                {
                    "repo": repo,
                    "file": rel,
                    "line": 1,
                    "message": short_reason(error),
                }
            )
            continue
        triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
        schedule_trigger = isinstance(triggers, dict) and "schedule" in triggers
        if not schedules:
            if schedule_trigger:
                parse_errors.append(
                    {
                        "repo": repo,
                        "file": rel,
                        "line": int(doc.line(("on", "schedule"), 1)),
                        "message": "on.schedule has no cron lines",
                        "schedule": True,
                    }
                )
            continue
        crons = []
        bad = None
        for cron, line in schedules:
            try:
                schedule_map.parse_cron(cron)
                gap = expected_gap_minutes(cron, now)
            except Exception as error:  # noqa: BLE001 - unreadable cron is a plain line
                bad = {
                    "repo": repo,
                    "file": rel,
                    "line": int(line),
                    "message": short_reason(error),
                    "schedule": True,
                }
                break
            crons.append({"cron": cron, "line": int(line), "gap_minutes": int(gap)})
        if bad is not None:
            parse_errors.append(bad)
            continue
        entries.append(
            {
                "repo": repo,
                "workflow": rel,
                "line": int(crons[0]["line"]) if crons else 1,
                "crons": crons,
                "gated": _is_gated_workflow(text),
                "parked": _is_parked_workflow(text),
            }
        )
    return entries, parse_errors


def _parse_local_workflows(root, repo_name, now):
    files, errors = schedule_map.local_workflow_files(root)
    for error in errors:
        error["repo"] = repo_name
        error.setdefault("line", 1)
    return _workflow_entries(repo_name, files, errors, now)


# --- API client -------------------------------------------------------------


class Client:
    """Small read-only GitHub API client for schedule health."""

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
        self.opener = opener or urllib.request.urlopen
        self.retry_attempts = max(1, int(retry_attempts))
        self.retry_delay = float(retry_delay)
        self.calls = 0
        self.commit_cache = {}
        self.map_client = schedule_map.Client(
            token=self.token, base=self.base, timeout=30
        )

    def get_tarball(self, repo):
        """Fetch one repository tarball with schedule_map's bounded client."""
        return self.map_client.get_tarball(repo)

    def list_runs(self, repo, workflow_file):
        """Read up to 5 newest runs on main for one workflow, with a short retry."""
        query = urllib.parse.urlencode(
            {"branch": "main", "per_page": str(PER_PAGE)}
        )
        path = "/repos/%s/actions/workflows/%s/runs?%s" % (
            urllib.parse.quote(str(repo).strip("/"), safe="/"),
            urllib.parse.quote(str(workflow_file), safe=""),
            query,
        )
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "kingvacua-schedule-health",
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
            payload = json.loads(text) if text else {}
        except Exception as error:  # noqa: BLE001 - bad JSON is one plain line
            raise ApiError("invalid JSON response: %s" % short_reason(error)) from error
        runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
        if not isinstance(runs, list):
            raise ApiError("response has no workflow_runs list")
        return runs[:PER_PAGE]

    def dispatch_workflow(self, repo, workflow_file, ref="main"):
        """Dispatch one workflow on one repository with a single bounded POST."""
        path = "/repos/%s/actions/workflows/%s/dispatches" % (
            urllib.parse.quote(str(repo).strip("/"), safe="/"),
            urllib.parse.quote(str(workflow_file), safe=""),
        )
        headers = {
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "kingvacua-schedule-health",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token

        def count_call():
            self.calls += 1

        try:
            github_request.request_bytes(
                self.base + path,
                headers=headers,
                method="POST",
                data=json.dumps({"ref": ref}).encode("utf-8"),
                timeout=self.timeout,
                opener=self.opener,
                retry_attempts=1,
                base_delay=self.retry_delay,
                max_bytes=MAX_RESPONSE_BYTES,
                display_path=path,
                on_attempt=count_call,
            )
        except github_request.RequestFailed as error:
            raise _api_error(error) from error
        return True

    def first_commit_date(self, repo, workflow_file):
        """Read one bounded commits page for a workflow and cache its first date."""
        key = (str(repo), str(workflow_file))
        if key in self.commit_cache:
            cached = self.commit_cache[key]
            if isinstance(cached, Exception):
                raise cached
            return cached
        try:
            value = self._fetch_first_commit_date(repo, workflow_file)
        except Exception as error:
            self.commit_cache[key] = error
            raise
        self.commit_cache[key] = value
        return value

    def _fetch_first_commit_date(self, repo, workflow_file):
        """One bounded commits lookup; returns the oldest date on the returned page."""
        query = urllib.parse.urlencode(
            {
                "path": str(workflow_file),
                "sha": "main",
                "per_page": str(COMMIT_PAGE_LIMIT),
            }
        )
        path = "/repos/%s/commits?%s" % (
            urllib.parse.quote(str(repo).strip("/"), safe="/"),
            query,
        )
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "kingvacua-schedule-health",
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
                max_bytes=COMMIT_MAX_RESPONSE_BYTES,
                display_path=path,
                on_attempt=count_call,
            )
        except github_request.RequestFailed as error:
            raise _api_error(error) from error
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            payload = json.loads(text) if text else []
        except Exception as error:  # noqa: BLE001 - bad JSON is one plain line
            raise ApiError(
                "invalid commit JSON response: %s" % short_reason(error)
            ) from error
        commits = payload if isinstance(payload, list) else []
        commits = commits[:COMMIT_PAGE_LIMIT]
        if not commits:
            raise ApiError("commit response has no commits for %s" % workflow_file)
        moment = _commit_date(commits[-1])
        if moment is None:
            raise ApiError(
                "commit response has no readable date for %s" % workflow_file
            )
        return moment


def _commit_date(item):
    """Return the committer or author date from one GitHub commit object."""
    if not isinstance(item, dict):
        return None
    commit = item.get("commit")
    if not isinstance(commit, dict):
        return None
    for field in ("committer", "author"):
        holder = commit.get(field)
        if isinstance(holder, dict):
            moment = parse_time(holder.get("date"))
            if moment is not None:
                return moment
    return None


# --- state evaluation -------------------------------------------------------


def _records_from_runs(entry, runs):
    """Return readable (when, conclusion) pairs from the newest run list."""
    records = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        when = None
        for key in ("created_at", "run_started_at", "updated_at"):
            value = run.get(key)
            if value not in (None, ""):
                when = parse_time(value)
                if when is not None:
                    break
        if when is None:
            continue
        conclusion = str(run.get("conclusion") or "").strip().lower()
        records.append((when, conclusion))
    records.sort(key=lambda item: item[0], reverse=True)
    return records


def observed_gap_minutes(readable):
    """Return the median gap between the four newest runs, or 0 if too few."""
    if len(readable) < OBSERVED_GAP_RUNS:
        return 0
    whens = [when for when, _conclusion in readable[:OBSERVED_GAP_RUNS]]
    gaps = sorted(
        (newer - older).total_seconds() / 60.0
        for newer, older in zip(whens, whens[1:])
        if newer > older
    )
    if len(gaps) < OBSERVED_GAP_RUNS - 1:
        return 0
    return int(gaps[len(gaps) // 2])


def _base_record(entry):
    crons = entry["crons"]
    cron_text = "; ".join(item["cron"] for item in crons)
    gap = min(item["gap_minutes"] for item in crons) if crons else 0
    grace = stale_grace_minutes(gap) if gap else 0
    threshold = stale_threshold_minutes(gap) if gap else 0
    return {
        "repo": entry["repo"],
        "workflow": entry["workflow"],
        "line": int(entry.get("line", 1)),
        "cron": cron_text,
        "crons": [item["cron"] for item in crons],
        "expected_gap_minutes": int(gap),
        "expected_gap": format_duration(gap) if gap else "-",
        "observed_gap_minutes": 0,
        "observed_gap": "-",
        "grace_minutes": int(grace),
        "stale_after_minutes": int(threshold),
        "stale_after": format_duration(threshold) if threshold else "-",
        "last_run": None,
        "last_success": None,
        "first_commit": None,
        "last_scheduled": None,
        "state": "UNKNOWN",
        "reason": None,
        "gated": bool(entry.get("gated")),
        "runs_checked": 0,
        "runs": [],
        "allowlisted": False,
        "allowlist_reason": None,
        "self_heal_after_start": None,
    }


def _normalize_moment(value):
    """Return a UTC datetime from a datetime or timestamp string."""
    if isinstance(value, str):
        value = parse_time(value)
    if not isinstance(value, dt.datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def classify_runs(
    entry,
    runs,
    now,
    first_commit=None,
    first_commit_error=None,
):
    """Return one P61 workflow record from its five newest main runs."""
    record = _base_record(entry)
    now = _normalize_moment(now) if now is not None else resolve_now()
    if record["expected_gap_minutes"] <= 0:
        record["state"] = "UNKNOWN"
        record["reason"] = "expected gap is missing"
        return record
    if not isinstance(runs, list):
        record["state"] = "UNKNOWN"
        record["reason"] = "run response is not a list"
        return record
    record["runs_checked"] = len(runs)
    record["runs"] = [
        {
            "created_at": format_time(when),
            "conclusion": conclusion or None,
        }
        for when, conclusion in _records_from_runs(entry, runs)[:PER_PAGE]
    ]
    if not runs:
        if first_commit_error is not None:
            record["state"] = "UNKNOWN"
            record["reason"] = "cannot read first commit date on main: %s" % short_reason(
                first_commit_error
            )
            return record
        if first_commit is None:
            record["state"] = "UNKNOWN"
            record["reason"] = "cannot read first commit date on main: date is missing"
            return record
        commit_at = _normalize_moment(first_commit)
        if commit_at is None:
            record["state"] = "UNKNOWN"
            record["reason"] = "cannot read first commit date on main: invalid date"
            return record
        record["first_commit"] = format_time(commit_at)
        if beyond_future_tolerance(commit_at, now):
            record["state"] = "UNKNOWN"
            record["reason"] = (
                "first commit date on main is in the future (clock skew): %s"
                % format_time(commit_at)
            )
            return record
        try:
            last_scheduled = max(
                last_scheduled_before(item["cron"], now) for item in entry["crons"]
            )
        except Exception as error:  # noqa: BLE001 - one cron failure is a plain line
            record["state"] = "UNKNOWN"
            record["reason"] = "cannot work out last scheduled time: %s" % short_reason(
                error
            )
            return record
        record["last_scheduled"] = format_time(last_scheduled)
        if last_scheduled > commit_at:
            record["state"] = "NEVER RAN"
            record["reason"] = (
                "no run exists on main since the file first landed %s; "
                "last scheduled time was %s"
                % (format_time(commit_at), format_time(last_scheduled))
            )
        else:
            record["state"] = "OK"
            record["reason"] = (
                "first scheduled run has not passed yet; last scheduled time %s "
                "is not after first commit %s"
                % (format_time(last_scheduled), format_time(commit_at))
            )
        return record
    readable = _records_from_runs(entry, runs)
    if not readable:
        record["state"] = "UNKNOWN"
        record["reason"] = "run list has no readable timestamp"
        return record
    future = [
        when
        for when, _conclusion in readable
        if beyond_future_tolerance(when, now)
    ]
    if future:
        record["state"] = "UNKNOWN"
        record["reason"] = (
            "run list has a timestamp in the future (clock skew): %s"
            % format_time(max(future))
        )
        return record
    last_run = readable[0][0]
    successes = [when for when, conclusion in readable if conclusion == "success"]
    last_success = successes[0] if successes else None
    record["last_run"] = format_time(last_run)
    record["last_success"] = format_time(last_success)
    record["_last_run_dt"] = last_run
    record["_last_success_dt"] = last_success
    observed = observed_gap_minutes(readable)
    record["observed_gap_minutes"] = observed
    record["observed_gap"] = format_duration(observed) if observed else "-"
    recent = readable[:3]
    if len(recent) >= 3 and all(
        conclusion in FAILED_CONCLUSIONS for _when, conclusion in recent
    ):
        record["state"] = "FAILING"
        record["reason"] = "last 3 runs all failed"
        return record
    if entry.get("gated") and readable[0][1] == "skipped":
        record["state"] = "OK"
        record["reason"] = (
            "gated workflow; newest run was skipped while its gate is off"
        )
        return record
    gap = record["expected_gap_minutes"]
    effective_gap = max(gap, observed)
    grace = stale_grace_minutes(effective_gap)
    threshold = stale_threshold_minutes(effective_gap)
    record["grace_minutes"] = int(grace)
    record["stale_after_minutes"] = int(threshold)
    record["stale_after"] = format_duration(threshold)
    age_minutes = max(0.0, (now - last_run).total_seconds() / 60.0)
    # Tolerance rule (K-171): equal to the threshold is OK; no extra tolerance.
    if is_stale_age(age_minutes, threshold):
        record["state"] = "STALE"
        if observed > gap:
            record["reason"] = (
                "last run is %s old, older than 2 gaps (cron %s, observed normal gap %s) plus %s grace (%s)"
                % (
                    format_duration(age_minutes),
                    format_duration(gap),
                    format_duration(observed),
                    format_duration(grace),
                    format_duration(threshold),
                )
            )
        else:
            record["reason"] = (
                "last run is %s old, older than 2 expected gaps plus %s grace (%s)"
                % (
                    format_duration(age_minutes),
                    format_duration(grace),
                    format_duration(threshold),
                )
            )
        return record
    record["state"] = "OK"
    return record


def _self_heal_after(client, repo, files, since):
    """Return the first successful healer run at or after the check start."""
    for workflow in SELF_HEAL_WORKFLOWS:
        if workflow not in files:
            continue
        try:
            runs = client.list_runs(repo, workflow)
        except Exception:  # noqa: BLE001 - a healer read failure keeps staleness
            continue
        for when, conclusion in _records_from_runs({}, runs):
            if conclusion == "success" and when >= since:
                return {"workflow": workflow, "at": when}
    return None


def _forgive_after_self_heal(records, active, repo, files, client, now):
    """Recheck and forgive stale records when a healer ran after the check started."""
    stale = [record for record in records if record["state"] == "STALE"]
    if not stale:
        return
    healer = _self_heal_after(client, repo, files, now)
    if healer is None:
        return
    stamp = "%s at %s" % (healer["workflow"], format_time(healer["at"]))
    by_workflow = {entry["workflow"]: entry for entry in active}
    for record in stale:
        entry = by_workflow.get(record["workflow"])
        if entry is None:
            continue
        record["self_heal_after_start"] = stamp
        try:
            fresh_runs = client.list_runs(repo, record["workflow"])
        except Exception:  # noqa: BLE001 - keep the stale result when recheck fails
            continue
        fresh = classify_runs(entry, fresh_runs, now)
        if fresh["state"] == "OK":
            fresh["self_heal_after_start"] = stamp
            fresh["reason"] = (
                "self-heal ran after the check started (%s); recheck shows OK" % stamp
            )
            record.clear()
            record.update(fresh)
        else:
            record["state"] = "OK"
            record["reason"] = (
                "self-heal ran after the check started (%s); "
                "stale snapshot forgiven for this scan" % stamp
            )


def _unknown_record(entry, reason):
    record = _base_record(entry)
    record["state"] = "UNKNOWN"
    record["reason"] = short_reason(reason)
    return record


def _lookup_first_commit(client, repo, workflow_file):
    """Call the client's one-commit lookup method when it has one."""
    for name in ("first_commit_date", "workflow_first_commit", "first_commit"):
        method = getattr(client, name, None)
        if callable(method):
            return method(repo, workflow_file)
    return None


def _scan_entries(entries, now, client):
    """Call list-runs once per scheduled workflow and classify each one."""
    records = []
    for entry in entries:
        try:
            runs = client.list_runs(entry["repo"], entry["workflow"])
        except Exception as error:  # noqa: BLE001 - one API failure is a plain line
            records.append(_unknown_record(entry, error))
            continue
        if isinstance(runs, list) and not runs:
            first_commit = None
            first_error = None
            try:
                first_commit = _lookup_first_commit(
                    client, entry["repo"], entry["workflow"]
                )
            except Exception as error:  # noqa: BLE001 - commit failure is UNKNOWN
                first_error = error
            records.append(
                classify_runs(
                    entry,
                    runs,
                    now,
                    first_commit=first_commit,
                    first_commit_error=first_error,
                )
            )
            continue
        records.append(classify_runs(entry, runs, now))
    return records


def _skipped_parked(repo, entries):
    """Return plain skipped lines for workflows marked parked on purpose."""
    return [
        {
            "repo": repo,
            "workflow": entry["workflow"],
            "reason": "workflow is parked (State: parked); not checked for a missed schedule",
        }
        for entry in entries
        if entry.get("parked")
    ]


def _heal_workflow_for(files):
    """Return the repository's healer workflow when it holds one."""
    keys = set(files or ())
    for workflow in SELF_HEAL_WORKFLOWS:
        if workflow in keys:
            return workflow
    return None


def _local_heal_workflow(root):
    """Return the local checkout's healer workflow when it holds one."""
    for workflow in SELF_HEAL_WORKFLOWS:
        if os.path.isfile(os.path.join(root, workflow.replace("/", os.sep))):
            return workflow
    return None


def _attach_heal_targets(records, target):
    """Record the healer workflow each result can dispatch."""
    for record in records:
        record["_heal_workflow"] = target


def _repo_workflows(repo, root, now, client):
    """Discover local workflow schedules for one repo and read their runs."""
    entries, parse_errors = _parse_local_workflows(root, repo, now)
    skipped = _skipped_parked(repo, entries)
    active = [entry for entry in entries if not entry.get("parked")]
    records = _scan_entries(active, now, client)
    _attach_heal_targets(records, _local_heal_workflow(root))
    api_errors = sum(1 for record in records if record["state"] == "UNKNOWN")
    return {
        "repo": repo,
        "error": None,
        "parse_errors": parse_errors,
        "skipped": skipped,
        "workflows": records,
        "api_errors": api_errors,
    }


def scan_local(root, repo_name="", client=None, now=None):
    """Scan one local checkout's scheduled workflows and return a repo result."""
    now = resolve_now(now)
    client = client or Client()
    return _repo_workflows(repo_name, os.path.abspath(root), now, client)


def scan_api_repo(repo, client, now=None):
    """Scan one repository through the API and never raise past this call."""
    now = resolve_now(now)
    try:
        payload = client.get_tarball(repo)
        if not isinstance(payload, (bytes, bytearray)):
            raise ApiError("the archive response is not bytes")
        files = schedule_map.tarball_workflow_files(bytes(payload))
    except Exception as error:  # noqa: BLE001 - one repo failure is a plain line
        if isinstance(error, (ApiError, schedule_map.ApiError)):
            error = _api_error(error)
        else:
            error = ApiError("%s: %s" % (type(error).__name__, short_reason(error)))
        return {
            "repo": repo,
            "error": short_reason(error),
            "parse_errors": [],
            "workflows": [],
            "api_errors": 1,
        }
    entries, parse_errors = _workflow_entries(repo, files, [], now)
    skipped = _skipped_parked(repo, entries)
    active = [entry for entry in entries if not entry.get("parked")]
    records = _scan_entries(active, now, client)
    _forgive_after_self_heal(records, active, repo, files, client, now)
    _attach_heal_targets(records, _heal_workflow_for(files))
    api_errors = sum(1 for record in records if record["state"] == "UNKNOWN")
    return {
        "repo": repo,
        "error": None,
        "parse_errors": parse_errors,
        "skipped": skipped,
        "workflows": records,
        "api_errors": api_errors,
    }


def _display_path(path):
    """Return a short path relative to this repository when possible."""
    if not path:
        return ""
    root = os.path.abspath(os.path.join(HERE, ".."))
    absolute = os.path.abspath(path)
    try:
        rel = os.path.relpath(absolute, root)
    except ValueError:
        return path
    if rel.startswith(".."):
        return path
    return rel.replace(os.sep, "/")


def load_allowlist(path):
    """Read contract/schedule-health-allow.json and return (entries, errors)."""
    entries = []
    errors = []
    if not path:
        return entries, errors
    if not os.path.isfile(path):
        errors.append({"message": "allow-list file does not exist: %s" % path})
        return entries, errors
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        errors.append(
            {"message": "cannot read allow-list %s: %s" % (path, short_reason(error))}
        )
        return entries, errors
    if isinstance(data, dict):
        unknown_top = sorted(set(data) - set(ALLOWLIST_TOP_FIELDS))
        if unknown_top:
            errors.append(
                {"message": "allow-list has an unknown field %s" % short_reason(unknown_top[0])}
            )
            return entries, errors
        if "schema_version" in data and data["schema_version"] != 1:
            errors.append({"message": "allow-list schema_version must be 1"})
            return entries, errors
        raw_entries = data.get("entries")
        if raw_entries is None:
            errors.append({"message": "allow-list has no entries list"})
            return entries, errors
    else:
        raw_entries = data
    if not isinstance(raw_entries, list):
        errors.append({"message": "allow-list entries must be a list"})
        return entries, errors
    seen = set()
    for index, item in enumerate(raw_entries, 1):
        if not isinstance(item, dict):
            errors.append(
                {"message": "allow-list entry %d must be a JSON object" % index}
            )
            continue
        unknown = sorted(set(item) - set(ALLOWLIST_ENTRY_FIELDS))
        if unknown:
            errors.append(
                {
                    "repo": str(item.get("repo") or ""),
                    "workflow": str(item.get("workflow") or ""),
                    "state": str(item.get("state") or ""),
                    "message": "has an unknown field %s" % short_reason(unknown[0]),
                }
            )
            continue
        raw_fields = {key: item.get(key) for key in ALLOWLIST_ENTRY_FIELDS}
        missing_type = next(
            (key for key, value in raw_fields.items() if not isinstance(value, str)),
            None,
        )
        repo = str(raw_fields.get("repo") or "").strip()
        workflow = str(raw_fields.get("workflow") or "").strip()
        state = str(raw_fields.get("state") or "").strip()
        reason = str(raw_fields.get("reason") or "").strip()
        problem = None
        if missing_type is not None:
            problem = "%s must be a string" % missing_type
        elif not REPO_RE.match(repo):
            problem = "repo must be owner/name"
        elif not WORKFLOW_RE.match(workflow):
            problem = "workflow must be a path under .github/workflows/ ending in .yml or .yaml"
        elif state not in ALLOWED_STATES:
            problem = "state must be one of %s" % ", ".join(ALLOWED_STATES)
        elif not reason:
            problem = "one-line reason is missing"
        elif "\n" in reason or "\r" in reason:
            problem = "reason must be one line"
        elif (repo, workflow) in seen:
            problem = "duplicate repo and workflow entry"
        if problem:
            errors.append(
                {
                    "repo": repo,
                    "workflow": workflow,
                    "state": state,
                    "message": problem,
                }
            )
            continue
        seen.add((repo, workflow))
        entries.append(
            {"repo": repo, "workflow": workflow, "state": state, "reason": reason}
        )
    return entries, errors


def build_report(
    results,
    now=None,
    allow_entries=None,
    allow_errors=None,
    allow_path=None,
):
    """Return the full JSON-ready report for one or more repo results."""
    now = resolve_now(now)
    workflows = [record for item in results for record in item["workflows"]]
    for record in workflows:
        record["allowlisted"] = False
        record["allowlist_reason"] = None
    entries = list(allow_entries or [])
    allow_issues = list(allow_errors or [])
    allow_label = _display_path(allow_path or DEFAULT_ALLOWLIST)
    hidden = []
    by_repo = {item["repo"]: item for item in results}
    for entry in entries:
        repo = entry["repo"]
        workflow = entry["workflow"]
        if repo not in by_repo:
            continue
        matches = [
            record
            for record in workflows
            if record["repo"] == repo and record["workflow"] == workflow
        ]
        if not matches:
            repo_result = by_repo[repo]
            parse_files = {
                error.get("file") for error in repo_result.get("parse_errors", [])
            }
            if repo_result.get("error") or workflow in parse_files:
                continue
            allow_issues.append(
                {
                    "repo": repo,
                    "workflow": workflow,
                    "state": entry["state"],
                    "message": "matches no scheduled workflow; remove the stale entry",
                }
            )
            continue
        record = matches[0]
        if record["state"] == "OK":
            allow_issues.append(
                {
                    "repo": repo,
                    "workflow": workflow,
                    "state": entry["state"],
                    "message": "workflow now reports OK (healthy); remove the stale entry",
                }
            )
        elif record["state"] == "UNKNOWN":
            # An API failure must fail the run; do not hide it.
            continue
        elif record["state"] == entry["state"]:
            record["allowlisted"] = True
            record["allowlist_reason"] = entry["reason"]
            hidden.append(
                {
                    "repo": repo,
                    "workflow": workflow,
                    "state": entry["state"],
                    "reason": entry["reason"],
                }
            )
        else:
            allow_issues.append(
                {
                    "repo": repo,
                    "workflow": workflow,
                    "state": entry["state"],
                    "message": "expects %s but workflow reports %s"
                    % (entry["state"], record["state"]),
                }
            )
    for record in workflows:
        record["scan_time"] = format_time(now)
        last_run = parse_time(record.get("last_run"))
        age = max(0.0, (now - last_run).total_seconds() / 60.0) if last_run else None
        record["age_minutes"] = round(age, 1) if age is not None else None
        record["age"] = format_duration(age) if age is not None else "-"
        record["heal_target"] = record.get("_heal_workflow")
        record["heal_action"] = record.get("heal_action") or None
        record["heal_error"] = record.get("heal_error")
        record["heal_reason"] = record.get("heal_reason")
        record["healed_at"] = record.get("healed_at")
        record["next_action"] = next_action_for(record)
    counts = {state: 0 for state in STATES}
    for record in workflows:
        if record.get("allowlisted"):
            continue
        counts[record["state"]] = counts.get(record["state"], 0) + 1
    summary = {
        "repos": len(results),
        "scheduled_workflows": len(workflows),
        "OK": counts.get("OK", 0),
        "STALE": counts.get("STALE", 0),
        "FAILING": counts.get("FAILING", 0),
        "NEVER RAN": counts.get("NEVER RAN", 0),
        "UNKNOWN": counts.get("UNKNOWN", 0),
        "parse_errors": sum(len(item["parse_errors"]) for item in results),
        "api_errors": sum(item.get("api_errors", 0) for item in results)
        + sum(1 for item in results if item.get("error")),
        "hidden_by_allowlist": len(hidden),
        "allowlist_errors": len(allow_issues),
    }
    summary["heal_dispatched"] = 0
    summary["heal_failed"] = 0
    summary["heal_skipped"] = 0
    clean_results = []
    for item in results:
        clean = dict(item)
        clean["workflows"] = []
        for record in item["workflows"]:
            public = {key: value for key, value in record.items() if not key.startswith("_")}
            clean["workflows"].append(public)
        clean_results.append(clean)
    return {
        "schema_version": 1,
        "rule": RULE,
        "cause": CAUSE,
        "generated_at": format_time(now),
        "repos": clean_results,
        "allowlist": {
            "file": allow_label,
            "hidden": hidden,
            "errors": allow_issues,
        },
        "summary": summary,
    }


def report_exit_code(report):
    """Return 1 when anything is not OK or an error exists, else 0."""
    summary = report["summary"]
    if summary["STALE"] or summary["FAILING"] or summary["NEVER RAN"]:
        return 1
    if summary["UNKNOWN"] or summary["parse_errors"] or summary["api_errors"]:
        return 1
    if summary.get("allowlist_errors"):
        return 1
    return 0


# --- plain and JSON output --------------------------------------------------


def next_action_for(record):
    """Return the next action for a non-OK workflow, or None when OK."""
    state = record.get("state")
    repo = record.get("repo") or ""
    workflow = record.get("workflow") or ""
    target = record.get("heal_target") or record.get("_heal_workflow")
    url = "https://github.com/%s/actions/workflows/%s" % (
        repo,
        workflow.rsplit("/", 1)[-1],
    )
    if state == "OK":
        return None
    if state == "STALE":
        if target:
            return "dispatch %s on %s" % (target, repo)
        return "open %s and dispatch a run; check the schedule" % url
    if state == "FAILING":
        return "open %s and fix the failing run" % url
    if state == "NEVER RAN":
        if target:
            return "dispatch %s on %s once" % (target, repo)
        return "open %s and dispatch a run once" % url
    if state == "UNKNOWN":
        return "check the API error and rerun schedule health"
    return None


def workflow_line(record):
    """Return the one plain line for one scheduled workflow."""
    line = (
        "%s %s cron=%r expected_gap=%s last_run=%s last_success=%s state=%s "
        "scan_time=%s age=%s"
        % (
            record["repo"],
            record["workflow"],
            record["cron"],
            record["expected_gap"],
            record["last_run"] or "-",
            record["last_success"] or "-",
            record["state"],
            record.get("scan_time") or "-",
            record.get("age") or "-",
        )
    )
    heal_action = record.get("heal_action")
    if heal_action:
        line += " heal_action=%s" % heal_action
        if record.get("heal_target"):
            line += " heal_target=%s" % record["heal_target"]
        if record.get("heal_error"):
            line += " heal_error=%r" % record["heal_error"]
        if record.get("heal_reason"):
            line += " heal_reason=%r" % record["heal_reason"]
    if record.get("reason") and record["state"] != "OK":
        line += " reason=%r" % record["reason"]
    if record.get("next_action"):
        line += " next_action=%r" % record["next_action"]
    return line


def parse_error_line(error):
    """Return one plain line for an unreadable workflow or cron."""
    kind = "workflow schedule" if error.get("schedule") else "workflow"
    return "%s: %s %s cannot parse %s: %s" % (
        error.get("repo", ""),
        RULE,
        error["file"],
        kind,
        error["message"],
    )


def allowlist_summary_line(report):
    """Return the final plain line with how many workflows the allow-list hid and why."""
    allowlist = report.get("allowlist") or {}
    hidden = allowlist.get("hidden") or []
    if not hidden:
        return "Allow-list hid 0 workflows."
    parts = [
        "%s %s %s reason=%r"
        % (item["repo"], item["workflow"], item["state"], item["reason"])
        for item in hidden
    ]
    return "Allow-list hid %d workflow%s: %s" % (
        len(hidden),
        "" if len(hidden) == 1 else "s",
        "; ".join(parts),
    )


def plain_lines(report):
    """Return every plain output line for the report."""
    lines = []
    for item in report["repos"]:
        if item.get("error"):
            lines.append("%s: %s API error: %s" % (item["repo"], RULE, item["error"]))
        for skipped in item.get("skipped") or []:
            lines.append(
                "%s: %s skipped %s: %s"
                % (
                    item["repo"],
                    RULE,
                    skipped.get("workflow", ""),
                    skipped.get("reason", ""),
                )
            )
        for error in item["parse_errors"]:
            lines.append(parse_error_line(error))
        for record in item["workflows"]:
            lines.append(workflow_line(record))
    allowlist = report.get("allowlist") or {}
    allow_label = allowlist.get("file") or _display_path(DEFAULT_ALLOWLIST)
    for error in allowlist.get("errors") or []:
        if error.get("repo") or error.get("workflow"):
            lines.append(
                "%s: %s allow-list entry %s %s: %s"
                % (
                    allow_label,
                    RULE,
                    error.get("repo", ""),
                    error.get("workflow", ""),
                    error.get("message", "invalid entry"),
                )
            )
        else:
            lines.append(
                "%s: %s allow-list error: %s"
                % (allow_label, RULE, error.get("message", "invalid entry"))
            )
    summary = report["summary"]
    lines.append(
        "%d scheduled workflows across %d repositories: %d OK, %d STALE, "
        "%d FAILING, %d NEVER RAN, %d UNKNOWN, %d parse errors, %d API errors."
        % (
            summary["scheduled_workflows"],
            summary["repos"],
            summary["OK"],
            summary["STALE"],
            summary["FAILING"],
            summary["NEVER RAN"],
            summary["UNKNOWN"],
            summary["parse_errors"],
            summary["api_errors"],
        )
    )
    lines.append(allowlist_summary_line(report))
    return lines


# --- checker integration ----------------------------------------------------


def check_findings(
    root,
    repo_name="",
    *,
    now=None,
    token=None,
    client=None,
    allowlist_path=None,
):
    """Return P61 findings as tuples for scripts/check_all.py.

    Only non-OK states, allow-list errors and parse/API errors are findings.
    Callers that want the one-line-per-workflow report use the CLI or
    `plain_lines()`.
    """
    if client is None:
        client = Client(token=token)
        if not client.token and not os.environ.get("GH_TOKEN") and not os.environ.get(
            "GITHUB_TOKEN"
        ):
            return []
    now = resolve_now(now)
    result = scan_local(root, repo_name, client=client, now=now)
    allow_path = allowlist_path or DEFAULT_ALLOWLIST
    allow_entries, allow_errors = load_allowlist(allow_path)
    report = build_report(
        [result],
        now,
        allow_entries=allow_entries,
        allow_errors=allow_errors,
        allow_path=allow_path,
    )
    scanned = report["repos"][0]
    findings = []
    for error in scanned["parse_errors"]:
        label = (
            "%s/%s" % (repo_name, error["file"]) if repo_name else error["file"]
        )
        kind = "workflow schedule" if error.get("schedule") else "workflow"
        findings.append(
            (
                label,
                int(error.get("line", 1)),
                RULE,
                "cannot parse %s: %s" % (kind, error["message"]),
            )
        )
    for record in scanned["workflows"]:
        if record["state"] == "OK" or record.get("allowlisted"):
            continue
        label = (
            "%s/%s" % (repo_name, record["workflow"])
            if repo_name
            else record["workflow"]
        )
        findings.append(
            (
                label,
                int(record.get("line", 1)),
                RULE,
                "scheduled workflow is %s: %s (cron: %s, expected gap: %s)."
                % (
                    record["state"],
                    record.get("reason") or record["state"],
                    record["cron"],
                    record["expected_gap"],
                ),
            )
        )
    allow_label = _display_path(allow_path)
    for error in (report.get("allowlist") or {}).get("errors") or []:
        if error.get("repo") or error.get("workflow"):
            message = "allow-list entry %s %s: %s" % (
                error.get("repo", ""),
                error.get("workflow", ""),
                error.get("message", "invalid entry"),
            )
        else:
            message = "allow-list error: %s" % error.get("message", "invalid entry")
        findings.append((allow_label, 1, RULE, message))
    unique, seen = [], set()
    for finding in findings:
        if finding not in seen:
            seen.add(finding)
            unique.append(finding)
    unique.sort(key=lambda item: (item[0], item[1], item[2]))
    return unique


def check_repo(
    root, repo_name="", *, now=None, token=None, client=None, allowlist_path=None
):
    """Alias for check_findings, matching other rule scripts."""
    return check_findings(
        root,
        repo_name,
        now=now,
        token=token,
        client=client,
        allowlist_path=allowlist_path,
    )


# --- report scanning and CLI ------------------------------------------------


def contract_repos(contract_path):
    """Read the contract repos list."""
    try:
        with open(contract_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise ScheduleHealthError(
            "cannot read contract %s: %s" % (contract_path, short_reason(error))
        ) from error
    repos_obj = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos_obj, dict) or not repos_obj:
        raise ScheduleHealthError("contract %s has no repos object" % contract_path)
    return list(repos_obj)


def scan_contract(
    contract_path,
    client=None,
    only_repo=None,
    now=None,
    allowlist_path=None,
    allow_entries=None,
    allow_errors=None,
):
    """Scan every contract repository or one named repository through the API."""
    if only_repo is not None and not REPO_RE.match(str(only_repo)):
        raise ScheduleHealthError("--repo must be owner/name, got %r" % only_repo)
    if only_repo is None:
        repos = contract_repos(contract_path)
    else:
        repos = [only_repo]
    client = client or Client()
    now = resolve_now(now)
    allow_path = allowlist_path or DEFAULT_ALLOWLIST
    if allow_entries is None and allow_errors is None:
        allow_entries, allow_errors = load_allowlist(allow_path)
    results = [scan_api_repo(repo, client, now) for repo in repos]
    return build_report(
        results,
        now,
        allow_entries=allow_entries,
        allow_errors=allow_errors,
        allow_path=allow_path,
    )


def _blocked_token_reason(client):
    """Return a plain reason when the client has no token; else None."""
    if hasattr(client, "token"):
        token = getattr(client, "token", None)
        if not str(token or "").strip():
            return "no token with workflow dispatch permission; not dispatched"
    return None


def _latest_healer_run(client, repo, target):
    """Return the newest healer run time reported by the API, or None."""
    runs = client.list_runs(repo, target)
    latest = None
    for run in runs or []:
        if not isinstance(run, dict):
            continue
        when = parse_time(
            run.get("created_at")
            or run.get("run_started_at")
            or run.get("updated_at")
            or ""
        )
        if when is not None and (latest is None or when > latest):
            latest = when
    return latest


def auto_heal_report(report, client):
    """Dispatch each STALE workflow's healer at most once per scan and gap window."""
    now = parse_time(report.get("generated_at"))
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    dispatched = 0
    failed = 0
    skipped = 0
    seen_records = set()
    dispatched_targets = set()
    failed_targets = {}
    for item in report.get("repos") or []:
        repo = item.get("repo") or ""
        for record in item.get("workflows") or []:
            if record.get("state") != "STALE" or record.get("allowlisted"):
                continue
            record_key = (repo, record.get("workflow"))
            if record_key in seen_records:
                continue
            seen_records.add(record_key)
            target = record.get("heal_target") or record.get("_heal_workflow")
            record["healed_at"] = report.get("generated_at")
            record["heal_target"] = target
            record["heal_error"] = None
            record["heal_reason"] = None
            if not target:
                record["heal_action"] = "failed"
                record["heal_error"] = "no healer workflow found in repository"
                failed += 1
                continue
            blocked = _blocked_token_reason(client)
            if blocked:
                record["heal_action"] = "failed"
                record["heal_error"] = blocked
                record["next_action"] = "set a token with workflow dispatch permission; then rerun schedule health"
                failed += 1
                continue
            method = getattr(client, "dispatch_workflow", None)
            if not callable(method):
                record["heal_action"] = "failed"
                record["heal_error"] = "client cannot dispatch workflows"
                failed += 1
                continue
            target_key = (repo, target)
            if target_key in failed_targets:
                record["heal_action"] = "failed"
                record["heal_error"] = failed_targets[target_key]
                failed += 1
                continue
            if target_key in dispatched_targets:
                record["heal_action"] = "skipped"
                record["heal_reason"] = (
                    "healer %s was already dispatched in this scan; not dispatched twice"
                    % target
                )
                record["next_action"] = (
                    "wait for healer %s dispatched in this scan to land" % target
                )
                skipped += 1
                continue
            try:
                latest = _latest_healer_run(client, repo, target)
            except Exception as error:  # noqa: BLE001 - never guess and dispatch twice
                message = (
                    "cannot read healer run history: %s; not dispatched"
                    % short_reason(error)
                )
                record["heal_action"] = "failed"
                record["heal_error"] = message
                failed_targets[target_key] = message
                failed += 1
                continue
            if latest is not None:
                last_run = parse_time(record.get("last_run") or "")
                gap = int(record.get("expected_gap_minutes") or 0)
                age = max(0.0, (now - latest).total_seconds() / 60.0)
                fresh_after_success = last_run is not None and last_run > latest
                if not fresh_after_success and gap > 0 and age < gap:
                    record["heal_action"] = "skipped"
                    record["heal_reason"] = (
                        "healer %s ran at %s (%s ago), inside the %s expected gap window; "
                        "not dispatched twice"
                        % (
                            target,
                            format_time(latest),
                            format_duration(age),
                            format_duration(gap),
                        )
                    )
                    record["next_action"] = (
                        "wait for the healer run to land; a new dispatch is allowed after %s"
                        % format_duration(gap)
                    )
                    skipped += 1
                    continue
            try:
                method(repo, target)
            except Exception as error:  # noqa: BLE001 - report each dispatch failure plainly
                message = short_reason(error)
                record["heal_action"] = "failed"
                record["heal_error"] = message
                failed_targets[target_key] = message
                failed += 1
                continue
            dispatched_targets.add(target_key)
            record["heal_action"] = "dispatched"
            record["heal_error"] = None
            dispatched += 1
    summary = report.setdefault("summary", {})
    summary["heal_dispatched"] = dispatched
    summary["heal_failed"] = failed
    summary["heal_skipped"] = skipped
    return dispatched, failed


def print_report(report, as_json=False):
    """Print the report as JSON or plain lines."""
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for line in plain_lines(report):
            print(line)


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(
        description="Check scheduled workflow run health across repositories (P61)."
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=None,
        help="local repository checkout to scan for workflows, with API run history",
    )
    parser.add_argument(
        "--repo",
        dest="repo_full",
        default=None,
        help="one repository owner/name to scan through the API",
    )
    parser.add_argument(
        "--repo-name",
        default="",
        help="output prefix for a local checkout, for example owner/name",
    )
    parser.add_argument(
        "--contract",
        default=DEFAULT_CONTRACT,
        help="path to contract/contract.json (default: contract/contract.json)",
    )
    parser.add_argument(
        "--all-repos",
        action="store_true",
        help="scan all contract repositories (the default without a root or --repo)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print JSON instead of plain lines",
    )
    parser.add_argument(
        "--allow-list",
        dest="allow_list",
        default=None,
        help="path to contract/schedule-health-allow.json (default: contract/schedule-health-allow.json)",
    )
    parser.add_argument(
        "--auto-heal",
        action="store_true",
        help="dispatch the repository healer for each visible STALE workflow once",
    )
    args = parser.parse_args(argv)
    if args.root and args.repo_full:
        print("Error: give either a checkout path or --repo, not both", file=sys.stderr)
        return 2
    now = resolve_now(now)
    if args.auto_heal and client is None:
        client = Client()
    allow_path = args.allow_list or DEFAULT_ALLOWLIST
    allow_entries, allow_errors = load_allowlist(allow_path)
    if args.root:
        root = os.path.abspath(args.root)
        if not os.path.isdir(root):
            print(
                "Error: repository path is not a directory: %s" % args.root,
                file=sys.stderr,
            )
            return 2
        repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
        result = scan_local(root, repo_name, client=client, now=now)
        report = build_report(
            [result],
            now,
            allow_entries=allow_entries,
            allow_errors=allow_errors,
            allow_path=allow_path,
        )
        if args.auto_heal:
            auto_heal_report(report, client)
        print_report(report, args.json)
        return report_exit_code(report)
    try:
        report = scan_contract(
            args.contract,
            client=client,
            only_repo=args.repo_full,
            now=now,
            allowlist_path=allow_path,
            allow_entries=allow_entries,
            allow_errors=allow_errors,
        )
    except ScheduleHealthError as error:
        print("Error: %s" % short_reason(error), file=sys.stderr)
        return 2
    if args.auto_heal:
        auto_heal_report(report, client)
    print_report(report, args.json)
    return report_exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
