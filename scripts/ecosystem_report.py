#!/usr/bin/env python3
"""Write one weekly report about every repository in the contract.

For each repository the report reads:

- the newest run on main;
- failed runs on main in the last 7 days and the workflow names, with GitHub API
  quota failures counted separately;
- P24 and P25 findings from the existing checkers on the fetched workflow files;
- the number of open Dependabot pull requests;
- scheduled workflows whose newest scheduled run is older than twice the cron
  period, or "not measured" when that data cannot be read;
- the flake ledger summary for the last 30 days: how many flakes, how many
  repeats and the worst test.

A repository that cannot be read is written as "not read" with the reason.
The command exits 0 when it writes both report files. It exits 1 only when the
contract or a report file cannot be read or written.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import collections
import datetime as dt
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import check_action_pin_agreement
import check_workflow_state
import customer_status
import quota_failure
import report_safety as safety
import schedule_reliability
import uptime

API = "https://api.github.com"
MAX_INPUT_BYTES = safety.MAX_INPUT_BYTES
MAX_RESPONSE_BYTES = 4 * MAX_INPUT_BYTES
BRANCH = "main"
EXEMPTIONS_PATH = ".github/workflow-state-exemptions.txt"
FAILED_WINDOW_DAYS = 7
NOT_MEASURED = "not measured"
DEFAULT_FLAKES = os.path.join("plans", "knowledge", "flakes.json")
NAME_LINE = re.compile(r"^\s*name:\s*(.+?)\s*$", re.MULTILINE)


class ApiError(RuntimeError):
    """The GitHub API could not be read."""


class NotFound(ApiError):
    """The GitHub API returned 404."""


def _query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def parse_time(value):
    """Read an ISO 8601 UTC time, or return None."""
    if not value or not isinstance(value, str):
        return None
    try:
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


def format_time(value):
    """Plain UTC time for a person to read."""
    moment = parse_time(value)
    if moment is None:
        return "unknown time"
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def reason_text(error):
    """One short line that says why a repository was not read."""
    return safety.reason_text(error, limit=300)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let the caller follow a log redirect without sending the token again."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    """Small GitHub API client. The token travels in a header, never in argv."""

    def __init__(self, token, base=API):
        self.token = (token or "").strip()
        self.base = base

    def get(self, path):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-ecosystem-report",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ApiError(
                    "the response for GET %s is larger than the %d-byte size limit"
                    % (path, MAX_RESPONSE_BYTES)
                )
            try:
                return json.loads(raw) if raw else {}
            except ValueError as error:
                raise ApiError("invalid JSON response on GET %s" % path) from error
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise NotFound("HTTP 404 on GET %s" % path) from error
            raise ApiError("HTTP %d on GET %s" % (error.code, path)) from error
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - a network error is a report line
            raise ApiError("%s: %s" % (type(error).__name__, reason_text(error))) from error

    def download(self, path):
        """Download a job log and return its bytes, following one redirect."""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-ecosystem-report",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        url = self.base + path
        request = urllib.request.Request(url, headers=headers, method="GET")
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=30) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ApiError(
                    "job log on GET %s is larger than the %d-byte size limit"
                    % (path, MAX_RESPONSE_BYTES)
                )
            return body
        except urllib.error.HTTPError as error:
            location = (error.headers or {}).get("Location")
            if error.code in (301, 302, 303, 307, 308) and location:
                target = urllib.parse.urljoin(url, location)
                try:
                    redirect = urllib.request.Request(
                        target, headers={"User-Agent": "kingvacua-ecosystem-report"}
                    )
                    with urllib.request.urlopen(redirect, timeout=60) as response:
                        body = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ApiError(
                            "job log on GET %s is larger than the %d-byte size limit"
                            % (path, MAX_RESPONSE_BYTES)
                        )
                    return body
                except Exception as redirect_error:  # noqa: BLE001
                    raise ApiError(
                        "job log download failed: %s" % reason_text(redirect_error)
                    ) from redirect_error
            if error.code == 404:
                raise NotFound("HTTP 404 on GET %s" % path) from error
            raise ApiError("HTTP %d on GET %s" % (error.code, path)) from error
        except Exception as error:  # noqa: BLE001 - a network error is a report line
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error


def decode_content(item, label):
    """Decode one GitHub contents API file."""
    if not isinstance(item, dict):
        raise ApiError("%s is not a file" % label)
    content = item.get("content")
    if content is None:
        raise ApiError("%s has no content" % label)
    if not isinstance(content, str):
        raise ApiError("%s content is not text" % label)
    encoding = item.get("encoding") or "base64"
    if not isinstance(encoding, str):
        raise ApiError("%s encoding is not text" % label)
    if encoding == "base64":
        if len(content) > 2 * MAX_INPUT_BYTES:
            raise ApiError("%s is larger than the %d-byte size limit" % (label, MAX_INPUT_BYTES))
        try:
            raw = base64.b64decode("".join(content.split()), validate=True)
        except (TypeError, ValueError) as error:
            raise ApiError("%s is not valid base64 (%s)" % (label, error)) from error
        if len(raw) > MAX_INPUT_BYTES:
            raise ApiError("%s is larger than the %d-byte size limit" % (label, MAX_INPUT_BYTES))
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ApiError("%s is not readable UTF-8 text" % label) from error
    if len(content.encode("utf-8", "replace")) > MAX_INPUT_BYTES:
        raise ApiError("%s is larger than the %d-byte size limit" % (label, MAX_INPUT_BYTES))
    return content


def newest_main_run(client, repo):
    """The newest completed workflow run on main, as a small dictionary."""
    data = client.get(
        "/repos/%s/actions/runs?%s"
        % (repo, _query({"branch": BRANCH, "per_page": 1, "status": "completed"}))
    )
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(runs, list):
        raise ApiError("the runs response for %s has no workflow_runs list" % repo)
    if not runs:
        return None
    if not isinstance(runs[0], dict):
        raise ApiError("the newest run response for %s is not an object" % repo)
    run = runs[0]
    raw_time = run.get("created_at") or run.get("run_started_at") or ""
    if parse_time(raw_time) is None:
        raise ApiError("the newest run date/time for %s is missing or invalid" % repo)
    return {
        "workflow": safety.safe_text(run.get("name") or run.get("path") or "unknown", 120),
        "conclusion": safety.safe_text(run.get("conclusion") or run.get("status") or "unknown", 60),
        "commit": safety.safe_text(str(run.get("head_sha") or "")[:7] or "unknown", 20),
        "time": raw_time,
    }


def failed_runs(client, repo, now):
    """Return every failed workflow run on main in the last 7 days."""
    since = (now - dt.timedelta(days=FAILED_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = []
    page = 1
    while page <= 50:
        data = client.get(
            "/repos/%s/actions/runs?%s"
            % (
                repo,
                _query(
                    {
                        "branch": BRANCH,
                        "created": ">=" + since,
                        "page": page,
                        "per_page": 100,
                        "status": "failure",
                    }
                ),
            )
        )
        if not isinstance(data, dict):
            raise ApiError("the failed-runs response for %s is not an object" % repo)
        batch = data.get("workflow_runs") or []
        if not isinstance(batch, list):
            raise ApiError("the failed-runs response for %s has no workflow_runs list" % repo)
        for run in batch:
            if not isinstance(run, dict):
                raise ApiError("the failed-runs response for %s has a run that is not an object" % repo)
            runs.append(run)
        total = data.get("total_count")
        if not batch or len(batch) < 100:
            break
        if isinstance(total, int) and len(runs) >= total:
            break
        page += 1
    return runs


def summarize_failed_runs(client, repo, runs):
    """Split failed runs into real failures and API quota failures."""
    real = []
    quota = []
    for run in runs:
        is_quota, _line = quota_failure.classify_run(client, repo, run)
        if is_quota:
            quota.append(run)
        else:
            real.append(run)
    return _failed_counts(real), _failed_counts(quota)


def _failed_counts(runs):
    counts = collections.Counter(
        safety.safe_text(run.get("name") or run.get("path") or "unknown", 120)
        for run in runs
    )
    return {
        "count": len(runs),
        "workflows": {str(name): counts[name] for name in sorted(counts)},
    }


def failed_runs_last_7_days(client, repo, now):
    """Count real failed runs on main in the last 7 days by workflow."""
    runs = failed_runs(client, repo, now)
    failed, _quota = summarize_failed_runs(client, repo, runs)
    return failed


def open_dependabot_prs(client, repo):
    """Count open pull requests opened by Dependabot."""
    count = 0
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/pulls?%s"
            % (repo, _query({"page": page, "per_page": 100, "state": "open"}))
        )
        if not isinstance(data, list):
            raise ApiError("the pull request response for %s is not a list" % repo)
        for pull in data:
            if not isinstance(pull, dict):
                raise ApiError("the pull request response for %s has an item that is not an object" % repo)
            login = str(((pull.get("user") or {}).get("login")) or "").lower()
            head_ref = str(((pull.get("head") or {}).get("ref")) or "").lower()
            if login.startswith("dependabot") or head_ref.startswith("dependabot/"):
                count += 1
        if len(data) < 100:
            break
        page += 1
    return count


def fetch_workflows(client, repo):
    """Return {file name: text} for every workflow file on main."""
    listing = client.get(
        "/repos/%s/contents/.github/workflows?%s" % (repo, _query({"ref": BRANCH}))
    )
    if not isinstance(listing, list):
        raise ApiError("the workflow list for %s is not a list" % repo)
    files = {}
    for item in listing:
        if not isinstance(item, dict):
            raise ApiError("the workflow list for %s has an item that is not an object" % repo)
        if item.get("type") not in (None, "file"):
            continue
        path = str(item.get("path") or "")
        name = os.path.basename(path or str(item.get("name") or ""))
        if not name.endswith((".yml", ".yaml")):
            continue
        target = path or (".github/workflows/" + name)
        data = client.get(
            "/repos/%s/contents/%s?%s"
            % (repo, urllib.parse.quote(target, safe="/"), _query({"ref": BRANCH}))
        )
        files[name] = decode_content(data, "%s/%s" % (repo, target))
    return files


def fetch_exemptions(client, repo):
    """Return the P25 exemption file text, or None when the file is absent."""
    try:
        data = client.get(
            "/repos/%s/contents/%s?%s"
            % (repo, urllib.parse.quote(EXEMPTIONS_PATH, safe="/"), _query({"ref": BRANCH}))
        )
    except NotFound:
        return None
    return decode_content(data, "%s/%s" % (repo, EXEMPTIONS_PATH))


def local_findings(repo, workflows, exemptions):
    """Run the existing P24 and P25 checkers on the fetched workflow files."""
    with tempfile.TemporaryDirectory() as tmp:
        workflows_dir = os.path.join(tmp, ".github", "workflows")
        os.makedirs(workflows_dir)
        for filename in sorted(workflows):
            safe_name = os.path.basename(filename)
            with open(os.path.join(workflows_dir, safe_name), "w", encoding="utf-8") as handle:
                handle.write(workflows[filename])
        if exemptions is not None:
            exemption_file = os.path.join(tmp, EXEMPTIONS_PATH)
            os.makedirs(os.path.dirname(exemption_file), exist_ok=True)
            with open(exemption_file, "w", encoding="utf-8") as handle:
                handle.write(exemptions)
        try:
            p24 = check_action_pin_agreement.check(tmp, repo)
        except Exception as error:  # noqa: BLE001 - a checker crash is not a clean run
            raise ApiError("P24 check failed: %s" % error) from error
        try:
            p25 = check_workflow_state.check(tmp, repo)
        except Exception as error:  # noqa: BLE001 - a checker crash is not a clean run
            raise ApiError("P25 check failed: %s" % error) from error
    return len(p24), len(p25)


def flake_summary(path, now):
    """Read the flake ledger summary for the last 30 days."""
    if not path or not os.path.exists(path):
        return {"flakes": 0, "repeats": 0, "worst_test": None}
    try:
        import flake_ledger

        ledger = flake_ledger.load_ledger(path)
        return flake_ledger.summarize(ledger["flakes"], now)
    except Exception as error:  # noqa: BLE001 - a bad ledger is one report line
        return {
            "flakes": None,
            "repeats": None,
            "worst_test": None,
            "reason": reason_text(error),
        }


def workflow_name(text, filename):
    """The display name of one workflow file."""
    match = NAME_LINE.search(text)
    return match.group(1).strip().strip("'\"") if match else filename


def measure_late_scheduled(client, repo, workflows, now):
    """List scheduled workflows whose newest scheduled run is older than twice the period."""
    late = []
    for filename in sorted(workflows):
        text = workflows[filename]
        crons = [cron.strip() for cron in uptime.CRON_LINE.findall(text)]
        if not crons:
            continue
        periods = [uptime.period_minutes(cron, now) for cron in crons]
        periods = [period for period in periods if period > 0]
        if not periods:
            continue
        period = min(periods)
        name = workflow_name(text, filename)
        data = client.get(
            "/repos/%s/actions/workflows/%s/runs?%s"
            % (
                repo,
                urllib.parse.quote(filename),
                _query({"branch": BRANCH, "event": "schedule", "per_page": 1}),
            )
        )
        runs = data.get("workflow_runs") if isinstance(data, dict) else None
        if not isinstance(runs, list):
            raise ApiError("the scheduled-runs response for %s/%s is not a list" % (repo, filename))
        if not runs:
            # A schedule with no run yet has no age to compare with its period.
            continue
        run = runs[0] if isinstance(runs[0], dict) else {}
        last_raw = run.get("created_at") or run.get("run_started_at") or ""
        last = parse_time(last_raw)
        if last is None:
            raise ApiError("the scheduled run time for %s/%s is missing" % (repo, filename))
        age_minutes = (now - last).total_seconds() / 60.0
        if age_minutes > 2 * period:
            late.append(
                {
                    "workflow": name,
                    "file": filename,
                    "last_run": last_raw,
                    "period_minutes": period,
                    "reason": "the newest scheduled run is older than twice its period",
                }
            )
    return late


class ReliabilityCollector:
    """Collect schedule reliability across repos without failing the report."""

    def __init__(self, now, days=schedule_reliability.DEFAULT_DAYS):
        self.now = now
        self.days = days
        self.records = []
        self.missing = []
        self.rate_limited = None

    def add(self, client, repo, workflows):
        if self.rate_limited:
            for workflow in schedule_reliability.scheduled_workflows_from_texts(workflows):
                self.missing.append(
                    {
                        "repo": repo,
                        "workflow": workflow.get("workflow") or workflow["file"],
                        "file": workflow["file"],
                        "reason": self.rate_limited,
                    }
                )
            return
        try:
            records, missing, limit = schedule_reliability.measure_workflows(
                client, repo, workflows, self.now, self.days
            )
        except Exception as error:  # noqa: BLE001 - a reliability read is not a report failure
            self.missing.append(
                {
                    "repo": repo,
                    "workflow": "(not read)",
                    "file": "",
                    "reason": "%s: %s" % (type(error).__name__, error),
                }
            )
            return
        self.records.extend(records)
        self.missing.extend(missing)
        if limit:
            self.rate_limited = limit

    def payload(self):
        return schedule_reliability.build_payload(
            self.records, self.missing, self.now, self.days, self.rate_limited
        )


def collect_repo(client, repo, now, reliability=None):
    """Collect every fact for one repository. A read failure becomes a row."""
    try:
        newest = newest_main_run(client, repo)
        failed_list = failed_runs(client, repo, now)
        failed, quota = summarize_failed_runs(client, repo, failed_list)
        workflows = fetch_workflows(client, repo)
        if reliability is not None:
            reliability.add(client, repo, workflows)
        exemptions = fetch_exemptions(client, repo)
        p24, p25 = local_findings(repo, workflows, exemptions)
        dependabot = open_dependabot_prs(client, repo)
    except Exception as error:  # noqa: BLE001 - one bad repo must not stop the report
        return {"repo": repo, "status": "not read", "reason": reason_text(error)}
    try:
        late = measure_late_scheduled(client, repo, workflows, now)
    except Exception:  # noqa: BLE001 - unmeasured is an answer, never a guess
        late = NOT_MEASURED
    return {
        "repo": repo,
        "status": "read",
        "newest_run": newest,
        "failed_runs_last_7_days": failed,
        "quota_failures_last_7_days": quota,
        "p24_findings": p24,
        "p25_findings": p25,
        "open_dependabot_prs": dependabot,
        "late_scheduled_workflows": late,
    }


def sort_key(row):
    """Newest read repositories first; repositories not read go last."""
    if row.get("status") != "read":
        return (1, 0.0, row.get("repo", ""))
    newest = row.get("newest_run") or {}
    moment = parse_time(newest.get("time") or "")
    return (0, -(moment.timestamp() if moment else 0.0), row.get("repo", ""))


def build_report(
    contract,
    client,
    now,
    customers_dir="customers",
    flakes_path=DEFAULT_FLAKES,
):
    """Build the JSON payload for every repository in the contract."""
    if not isinstance(now, dt.datetime):
        raise ValueError("now must be a datetime")
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    if not isinstance(contract, dict):
        raise ValueError("the contract must be a JSON object")
    repos = contract.get("repos")
    if not isinstance(repos, dict) or not repos:
        raise ValueError("the contract has no repos object with at least one repository")
    clean_repos = {}
    for repo in sorted(repos):
        try:
            clean = safety.validate_repo_name(repo)
        except ValueError as error:
            raise ValueError(str(error)) from error
        if not isinstance(repos[repo], dict):
            raise ValueError("repo %s must be an object" % repo)
        clean_repos[clean] = repos[repo]
    reliability = ReliabilityCollector(now)
    rows = [
        collect_repo(client, repo, now, reliability=reliability)
        for repo in sorted(clean_repos)
    ]
    rows.sort(key=sort_key)
    today = now.date()
    records, errors = customer_status.load_customers(customers_dir)
    customers = []
    report_month = today.strftime("%Y-%m")
    for record in records:
        if customer_status.is_example_folder(record["folder"]):
            continue
        missing_current_month = customer_status.missing_current_month(record, today)
        customers.append(
            {
                "folder": safety.safe_text(record["folder"], 120),
                "repository": safety.safe_text(record["repository"], 140),
                "start_date": record["start_date"].isoformat(),
                "fixes": record["fixes"],
                "last_report": record["last_report"].isoformat() if record["last_report"] else None,
                "report_month": report_month,
                "missing_current_month": missing_current_month,
                "overdue": customer_status.is_overdue(record, today) or missing_current_month,
                "line": safety.safe_text(customer_status.format_line(record, today), 400),
            }
        )
    return {
        "schema_version": 1,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": BRANCH,
        "flakes": flake_summary(flakes_path, now),
        "repos": rows,
        "schedules": reliability.payload(),
        "customers": customers,
        "customer_errors": [
            {
                "folder": safety.safe_text(error["folder"], 120),
                "field": safety.safe_text(error["field"], 80),
                "message": safety.safe_text(error["message"], 400),
            }
            for error in errors
            if not customer_status.is_example_folder(error["folder"])
        ],
    }


def render_markdown(payload):
    """One short section per repository, one line per fact, plain words."""
    rows = payload.get("repos") or []
    read = sum(1 for row in rows if row.get("status") == "read")
    lines = [
        "# Ecosystem report",
        "",
        "Generated: %s" % format_time(payload.get("generated_at")),
        "Repositories: %d (read: %d, not read: %d)" % (len(rows), read, len(rows) - read),
    ]
    flakes = payload.get("flakes") or {}
    if flakes.get("flakes") is None:
        lines.append(
            "- Flakes in the last 30 days: not read (%s)."
            % safety.safe_text(flakes.get("reason") or "unknown reason", 300)
        )
    else:
        worst = flakes.get("worst_test")
        if isinstance(worst, dict):
            worst_text = "%s %s (%d)" % (
                safety.safe_text(worst.get("repo") or "unknown", 140),
                safety.safe_text(worst.get("test") or "unknown", 200),
                int(worst.get("count") or 0),
            )
        else:
            worst_text = "none"
        lines.append(
            "- Flakes in the last 30 days: %d; repeats: %d; worst test: %s."
            % (
                int(flakes.get("flakes") or 0),
                int(flakes.get("repeats") or 0),
                worst_text,
            )
        )
    lines.append("")
    for row in rows:
        lines.append("## %s" % safety.safe_text(row.get("repo", "unknown"), 140))
        if row.get("status") != "read":
            lines.append("- Not read: %s" % safety.safe_text(row.get("reason", "unknown reason"), 300))
            lines.append("")
            continue
        newest = row.get("newest_run")
        if newest:
            lines.append(
                "- Newest main run: %s; commit %s; %s; workflow %s."
                % (
                    safety.safe_text(newest.get("conclusion") or "unknown", 60),
                    safety.safe_text(newest.get("commit") or "unknown", 20),
                    format_time(newest.get("time")),
                    safety.safe_text(newest.get("workflow") or "unknown", 120),
                )
            )
        else:
            lines.append("- Newest main run: none.")
        failed = row.get("failed_runs_last_7_days") or {}
        count = failed.get("count") or 0
        names = failed.get("workflows") or {}
        if count:
            detail = ", ".join(
                "%s (%d)" % (safety.safe_text(name, 120), names[name])
                for name in sorted(names)
            )
            lines.append("- Failed runs on main in the last 7 days: %d (%s)." % (count, detail))
        else:
            lines.append("- Failed runs on main in the last 7 days: 0.")
        quota = row.get("quota_failures_last_7_days") or {}
        quota_count = quota.get("count") or 0
        quota_names = quota.get("workflows") or {}
        if quota_count:
            quota_detail = ", ".join(
                "%s (%d)" % (safety.safe_text(name, 120), quota_names[name])
                for name in sorted(quota_names)
            )
            lines.append(
                "- API quota failures skipped on main in the last 7 days: %d (%s)."
                % (quota_count, quota_detail)
            )
        else:
            lines.append(
                "- API quota failures skipped on main in the last 7 days: 0."
            )
        lines.append("- P24 findings: %d." % (row.get("p24_findings") or 0))
        lines.append("- P25 findings: %d." % (row.get("p25_findings") or 0))
        lines.append("- Open Dependabot pull requests: %d." % (row.get("open_dependabot_prs") or 0))
        late = row.get("late_scheduled_workflows")
        if late == NOT_MEASURED:
            lines.append("- Scheduled workflows running late: not measured.")
        elif not late:
            lines.append("- Scheduled workflows running late: none.")
        else:
            parts = []
            for item in late:
                name = safety.safe_text(item.get("workflow") or item.get("file") or "unknown", 120)
                last = format_time(item.get("last_run")) if item.get("last_run") else "no scheduled run"
                parts.append("%s (%s)" % (name, last))
            lines.append("- Scheduled workflows running late: %s." % ", ".join(parts))
        lines.append("")
    lines.append(schedule_reliability.render_section(payload.get("schedules") or {}, limit=10).rstrip())
    lines.append("")
    lines.append("## Customers")
    customers = payload.get("customers") or []
    if not customers:
        lines.append("- No customer folders.")
    else:
        for row in customers:
            lines.append("- %s" % (row.get("line") or row.get("folder") or "unknown"))
    for error in payload.get("customer_errors") or []:
        lines.append(
            "- %s: %s"
            % (
                safety.safe_text(error.get("folder") or "unknown", 120),
                safety.safe_text(error.get("message") or "invalid folder", 400),
            )
        )
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load_contract(path):
    """Read the repository names from the contract."""
    data = safety.read_json(path)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no repos object with at least one repository." % path)
    for repo in sorted(repos):
        try:
            safety.validate_repo_name(repo)
        except ValueError as error:
            raise ValueError("%s: %s" % (path, error)) from error
        if not isinstance(repos[repo], dict):
            raise ValueError("%s: repo %s must be an object" % (path, repo))
    return data


def write_text(path, text):
    """Write one report file and raise OSError when it cannot be written."""
    safety.write_text_atomic(path, text)


def main(argv=None, client=None, now=None):
    parser = safety.PlainArgumentParser(description="Write a weekly report on every repository.")
    parser.add_argument("--contract", default="contract/contract.json")
    parser.add_argument("--out-md", default="status/ecosystem-report.md")
    parser.add_argument("--out-json", default="status/ecosystem-report.json")
    parser.add_argument("--customers-dir", default="customers")
    parser.add_argument("--flakes", default=DEFAULT_FLAKES)
    parser.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1
    try:
        safety.ensure_distinct(
            [
                ("contract", args.contract),
                ("out-md", args.out_md),
                ("out-json", args.out_json),
                ("flakes", args.flakes),
                ("summary", args.summary),
            ],
            label="report output",
        )
        customers_real = os.path.realpath(os.path.abspath(args.customers_dir))
        for role, path in (
            ("--out-md", args.out_md),
            ("--out-json", args.out_json),
            ("--summary", args.summary),
        ):
            if not path:
                continue
            target_real = os.path.realpath(os.path.abspath(path))
            try:
                inside = os.path.commonpath([customers_real, target_real]) == customers_real
            except ValueError:
                inside = False
            if inside:
                raise ValueError(
                    "%s must not overwrite customer input under %s"
                    % (role, args.customers_dir)
                )
    except ValueError as error:
        print("Error: Report not written: %s" % safety.one_line(error), file=sys.stderr)
        return 1

    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        contract = load_contract(args.contract)
    except (OSError, ValueError) as error:
        print("Error: Report not written: %s" % safety.one_line(error, 300), file=sys.stderr)
        return 1

    if client is None:
        token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get("GITHUB_TOKEN", "").strip()
        client = Client(token)

    try:
        payload = build_report(
            contract,
            client,
            now,
            customers_dir=args.customers_dir,
            flakes_path=args.flakes,
        )
        markdown = render_markdown(payload)
        write_text(args.out_md, markdown)
        write_text(args.out_json, json.dumps(payload, indent=2) + "\n")
        if args.summary:
            safety.append_text_atomic(args.summary, markdown)
    except (OSError, ValueError) as error:
        print("Error: Report not written: %s" % safety.one_line(error, 300), file=sys.stderr)
        return 1

    print(markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
