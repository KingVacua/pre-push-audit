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

    OK          a run happened within 2 expected gaps and the last 3 are not all failed
    STALE       no run within 2 expected gaps
    FAILING     the last 3 runs all failed
    NEVER RAN   no run exists for the workflow on main
    UNKNOWN     the API call failed or the response could not be read

A workflow with no `schedule:` trigger is excluded. A workflow whose cron or
YAML cannot be parsed prints one plain line and does not crash. The exit code
is 1 for STALE, FAILING, NEVER RAN, UNKNOWN, parse errors or API errors, 0
when all scheduled workflows are OK, and 2 for a usage or contract error.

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

import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

RULE = "P61"
CAUSE = "K-80"
REQUEST_TIMEOUT = 10
PER_PAGE = 5
RETRY_ATTEMPTS = 2
RETRY_DELAY = 0.5
MAX_RESPONSE_BYTES = 1024 * 1024
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
STATES = ("OK", "STALE", "FAILING", "NEVER RAN", "UNKNOWN")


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


# --- cron expected gap (uses schedule_map's one expansion) -----------------


def _cron_occurrences(cron, start, days):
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
            if moment >= floor:
                found.append(moment)
    return found


def expected_gap_minutes(cron, now=None):
    """Return the median gap in minutes between cron firings, using schedule_map."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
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
        if not schedules:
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
        last_error = None
        for attempt in range(self.retry_attempts):
            self.calls += 1
            request = urllib.request.Request(
                self.base + path, headers=headers, method="GET"
            )
            try:
                with self.opener(request, timeout=self.timeout) as response:
                    try:
                        raw = response.read(MAX_RESPONSE_BYTES + 1)
                    except TypeError:
                        raw = response.read()
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ApiError(
                        "response is larger than the %d-byte limit" % MAX_RESPONSE_BYTES
                    )
                try:
                    text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
                    payload = json.loads(text) if text else {}
                except Exception as error:  # noqa: BLE001 - bad JSON is one plain line
                    raise ApiError("invalid JSON response: %s" % short_reason(error)) from error
                runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
                if not isinstance(runs, list):
                    raise ApiError("response has no workflow_runs list")
                return runs[:PER_PAGE]
            except ApiError:
                raise
            except urllib.error.HTTPError as error:
                retryable = error.code in (429, 500, 502, 503, 504)
                last_error = ApiError(
                    "HTTP %d on GET %s" % (error.code, path)
                )
                if retryable and attempt + 1 < self.retry_attempts:
                    if self.retry_delay > 0:
                        time.sleep(self.retry_delay)
                    continue
                raise last_error from error
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                last_error = ApiError(
                    "network error: %s"
                    % short_reason(getattr(error, "reason", error))
                )
                if attempt + 1 < self.retry_attempts:
                    if self.retry_delay > 0:
                        time.sleep(self.retry_delay)
                    continue
                raise last_error from error
            except Exception as error:  # noqa: BLE001 - one call failure is plain
                raise ApiError(
                    "%s: %s" % (type(error).__name__, short_reason(error))
                ) from error
        raise last_error or ApiError("list-runs call failed")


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


def _base_record(entry):
    crons = entry["crons"]
    cron_text = "; ".join(item["cron"] for item in crons)
    gap = min(item["gap_minutes"] for item in crons) if crons else 0
    return {
        "repo": entry["repo"],
        "workflow": entry["workflow"],
        "line": int(entry.get("line", 1)),
        "cron": cron_text,
        "crons": [item["cron"] for item in crons],
        "expected_gap_minutes": int(gap),
        "expected_gap": format_duration(gap) if gap else "-",
        "last_run": None,
        "last_success": None,
        "state": "UNKNOWN",
        "reason": None,
        "runs_checked": 0,
        "runs": [],
    }


def classify_runs(entry, runs, now):
    """Return one P61 workflow record from its five newest main runs."""
    record = _base_record(entry)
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
        record["state"] = "NEVER RAN"
        record["reason"] = "no run exists on main"
        return record
    readable = _records_from_runs(entry, runs)
    if not readable:
        record["state"] = "UNKNOWN"
        record["reason"] = "run list has no readable timestamp"
        return record
    last_run = readable[0][0]
    successes = [when for when, conclusion in readable if conclusion == "success"]
    last_success = successes[0] if successes else None
    record["last_run"] = format_time(last_run)
    record["last_success"] = format_time(last_success)
    record["_last_run_dt"] = last_run
    record["_last_success_dt"] = last_success
    recent = readable[:3]
    if len(recent) >= 3 and all(
        conclusion in FAILED_CONCLUSIONS for _when, conclusion in recent
    ):
        record["state"] = "FAILING"
        record["reason"] = "last 3 runs all failed"
        return record
    gap = record["expected_gap_minutes"]
    if gap > 0:
        age_minutes = max(0.0, (now - last_run).total_seconds() / 60.0)
        if age_minutes > 2 * gap:
            record["state"] = "STALE"
            record["reason"] = "last run is %s old, older than 2 expected gaps (%s)" % (
                format_duration(age_minutes),
                format_duration(2 * gap),
            )
            return record
    record["state"] = "OK"
    return record


def _unknown_record(entry, reason):
    record = _base_record(entry)
    record["state"] = "UNKNOWN"
    record["reason"] = short_reason(reason)
    return record


def _scan_entries(entries, now, client):
    """Call list-runs once per scheduled workflow and classify each one."""
    records = []
    for entry in entries:
        try:
            runs = client.list_runs(entry["repo"], entry["workflow"])
        except Exception as error:  # noqa: BLE001 - one API failure is a plain line
            records.append(_unknown_record(entry, error))
            continue
        records.append(classify_runs(entry, runs, now))
    return records


def _repo_workflows(repo, root, now, client):
    """Discover local workflow schedules for one repo and read their runs."""
    entries, parse_errors = _parse_local_workflows(root, repo, now)
    records = _scan_entries(entries, now, client)
    api_errors = sum(1 for record in records if record["state"] == "UNKNOWN")
    return {
        "repo": repo,
        "error": None,
        "parse_errors": parse_errors,
        "workflows": records,
        "api_errors": api_errors,
    }


def scan_local(root, repo_name="", client=None, now=None):
    """Scan one local checkout's scheduled workflows and return a repo result."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    client = client or Client()
    return _repo_workflows(repo_name, os.path.abspath(root), now, client)


def scan_api_repo(repo, client, now=None):
    """Scan one repository through the API and never raise past this call."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    try:
        payload = client.get_tarball(repo)
        if not isinstance(payload, (bytes, bytearray)):
            raise ApiError("the archive response is not bytes")
        files = schedule_map.tarball_workflow_files(bytes(payload))
    except Exception as error:  # noqa: BLE001 - one repo failure is a plain line
        if not isinstance(error, (ApiError, schedule_map.ApiError)):
            error = ApiError("%s: %s" % (type(error).__name__, short_reason(error)))
        return {
            "repo": repo,
            "error": short_reason(error),
            "parse_errors": [],
            "workflows": [],
            "api_errors": 1,
        }
    entries, parse_errors = _workflow_entries(repo, files, [], now)
    records = _scan_entries(entries, now, client)
    api_errors = sum(1 for record in records if record["state"] == "UNKNOWN")
    return {
        "repo": repo,
        "error": None,
        "parse_errors": parse_errors,
        "workflows": records,
        "api_errors": api_errors,
    }


def build_report(results, now=None):
    """Return the full JSON-ready report for one or more repo results."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    workflows = [record for item in results for record in item["workflows"]]
    counts = {state: 0 for state in STATES}
    for record in workflows:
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
    }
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
        "summary": summary,
    }


def report_exit_code(report):
    """Return 1 when anything is not OK or an error exists, else 0."""
    summary = report["summary"]
    if summary["STALE"] or summary["FAILING"] or summary["NEVER RAN"]:
        return 1
    if summary["UNKNOWN"] or summary["parse_errors"] or summary["api_errors"]:
        return 1
    return 0


# --- plain and JSON output --------------------------------------------------


def workflow_line(record):
    """Return the one plain line for one scheduled workflow."""
    line = (
        "%s %s cron=%r expected_gap=%s last_run=%s last_success=%s state=%s"
        % (
            record["repo"],
            record["workflow"],
            record["cron"],
            record["expected_gap"],
            record["last_run"] or "-",
            record["last_success"] or "-",
            record["state"],
        )
    )
    if record.get("reason") and record["state"] != "OK":
        line += " reason=%r" % record["reason"]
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


def plain_lines(report):
    """Return every plain output line for the report."""
    lines = []
    for item in report["repos"]:
        if item.get("error"):
            lines.append("%s: %s API error: %s" % (item["repo"], RULE, item["error"]))
        for error in item["parse_errors"]:
            lines.append(parse_error_line(error))
        for record in item["workflows"]:
            lines.append(workflow_line(record))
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
    return lines


# --- checker integration ----------------------------------------------------


def check_findings(root, repo_name="", *, now=None, token=None, client=None):
    """Return P61 findings as tuples for scripts/check_all.py.

    Only non-OK states and parse/API errors are findings. Callers that want the
    one-line-per-workflow report use the CLI or `plain_lines()`.
    """
    if client is None:
        client = Client(token=token)
        if not client.token and not os.environ.get("GH_TOKEN") and not os.environ.get(
            "GITHUB_TOKEN"
        ):
            return []
    result = scan_local(root, repo_name, client=client, now=now)
    findings = []
    for error in result["parse_errors"]:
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
    for record in result["workflows"]:
        if record["state"] == "OK":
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
    unique, seen = [], set()
    for finding in findings:
        if finding not in seen:
            seen.add(finding)
            unique.append(finding)
    unique.sort(key=lambda item: (item[0], item[1], item[2]))
    return unique


def check_repo(root, repo_name="", *, now=None, token=None, client=None):
    """Alias for check_findings, matching other rule scripts."""
    return check_findings(root, repo_name, now=now, token=token, client=client)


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


def scan_contract(contract_path, client=None, only_repo=None, now=None):
    """Scan every contract repository or one named repository through the API."""
    if only_repo is not None and not REPO_RE.match(str(only_repo)):
        raise ScheduleHealthError("--repo must be owner/name, got %r" % only_repo)
    if only_repo is None:
        repos = contract_repos(contract_path)
    else:
        repos = [only_repo]
    client = client or Client()
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    results = [scan_api_repo(repo, client, now) for repo in repos]
    return build_report(results, now)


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
    args = parser.parse_args(argv)
    if args.root and args.repo_full:
        print("Error: give either a checkout path or --repo, not both", file=sys.stderr)
        return 2
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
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
        report = build_report([result], now)
        print_report(report, args.json)
        return report_exit_code(report)
    try:
        report = scan_contract(
            args.contract, client=client, only_repo=args.repo_full, now=now
        )
    except ScheduleHealthError as error:
        print("Error: %s" % short_reason(error), file=sys.stderr)
        return 2
    print_report(report, args.json)
    return report_exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
