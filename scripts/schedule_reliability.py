#!/usr/bin/env python3
"""Measure how often GitHub's scheduler runs each scheduled workflow.

For every scheduled workflow on `main` in the repository contract, this script
works out the expected runs in the last 30 days from the cron lines, counts the
real `schedule` runs in that window, and reports:

    expected, actual, percent, longest gap in minutes, newest gap in minutes

Each workflow gets one verdict:

    reliable   90 percent or better
    late       50 percent to less than 90 percent
    dropped    below 50 percent
    no data    no runs in the window, or fewer than 3 expected runs

A workflow with fewer than 3 expected runs is never marked `dropped`: one
missed tick is not enough evidence.

The script reads one page of runs per workflow (`per_page=100`). The API's
`total_count` gives the exact count for the window; the page gives the recent
gaps. When the rate limit is hit, it prints one clear line, names the missing
workflows, and exits 0 with the partial table.

Usage:
    python3 scripts/schedule_reliability.py --contract contract/contract.json
    python3 scripts/schedule_reliability.py --summary "$GITHUB_STEP_SUMMARY"

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import check_schedule_freshness
from workflow_text import PlainArgumentParser, WorkflowParseError, flow_root_state, load_yaml, short_text

API = "https://api.github.com"
MAX_INPUT_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MIN_TIME = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
BRANCH = "main"
DEFAULT_DAYS = 30
DEFAULT_CONTRACT = os.path.join("contract", "contract.json")
TOKEN_ENV = "GH_TOKEN"
USER_AGENT = "kingvacua-schedule-reliability"
VERDICTS = ("reliable", "late", "dropped", "no data")
RANK = {"dropped": 0, "late": 1, "no data": 2, "reliable": 3}


class LimitReached(RuntimeError):
    """The GitHub API rate limit was reached."""


class ApiError(RuntimeError):
    """The GitHub API call failed or returned an unusable response."""


def _utc(now):
    """Return a timezone-aware UTC time."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc)


def _is_rate_limit(error):
    """True when an exception looks like a GitHub API rate limit."""
    if isinstance(error, LimitReached):
        return True
    if "rate limit" in str(error).lower():
        return True
    code = getattr(error, "code", None)
    return code == 429


def parse_time(value, now=None):
    """Read an ISO 8601 UTC time, or return None."""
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


def _query(params):
    return urllib.parse.urlencode(sorted(params.items()))


class Client:
    """Small GitHub API client. The token travels in a header, never in argv."""

    def __init__(self, token="", base=API, opener=None):
        self.token = (token or "").strip()
        self.base = base.rstrip("/")
        self.opener = opener or urllib.request.urlopen

    def get(self, path):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            with self.opener(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            headers = error.headers or {}
            body = ""
            try:
                body = error.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001 - the body is only for the message
                body = ""
            remaining = str(headers.get("X-RateLimit-Remaining", "")).strip()
            retry = headers.get("Retry-After")
            rate_hit = error.code == 429 or (
                error.code == 403
                and (remaining == "0" or retry is not None or "rate limit" in body.lower())
            )
            if rate_hit:
                detail = "HTTP %d" % error.code
                if remaining:
                    detail += ", remaining %s" % remaining
                if retry:
                    detail += ", retry after %s" % retry
                raise LimitReached("GitHub API rate limit reached (%s)" % detail)
            raise ApiError("HTTP %d on GET %s" % (error.code, path))
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ApiError("network error: %s" % getattr(error, "reason", error))
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ApiError("response is larger than the size limit")
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            if not isinstance(text, str):
                raise ValueError("response is not text")
            return json.loads(text) if text else {}
        except Exception as error:  # noqa: BLE001 - a bad response is an API error
            raise ApiError("invalid JSON response: %s" % short_text(error, 120))


def decode_content(item, label):
    """Decode one GitHub contents API file."""
    if not isinstance(item, dict):
        raise ApiError("%s is not a file" % label)
    content = item.get("content")
    if content is None:
        raise ApiError("%s has no content" % label)
    if not isinstance(content, str):
        raise ApiError("%s content is not text" % label)
    encoding = item.get("encoding")
    if encoding not in (None, "", "base64"):
        raise ApiError("%s has an unsupported encoding %s" % (label, short_text(encoding, 40)))
    try:
        compact = "".join(content.split())
        raw = base64.b64decode(compact, validate=True)
    except Exception as error:  # noqa: BLE001 - a bad encoding is a plain error
        raise ApiError("%s is not readable base64 text (%s)" % (label, short_text(error, 80)))
    if len(raw) > MAX_INPUT_BYTES:
        raise ApiError("%s is larger than the %d-byte size limit" % (label, MAX_INPUT_BYTES))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError("%s is not valid UTF-8 text" % label)


def fetch_workflows(client, repo):
    """Return {file name: text} for every workflow file on main."""
    if not isinstance(repo, str) or not REPO_RE.fullmatch(repo.strip("/")):
        raise ApiError("repository name is not owner/name")
    repo = repo.strip("/")
    listing = client.get(
        "/repos/%s/contents/.github/workflows?%s"
        % (urllib.parse.quote(repo, safe="/"), _query({"ref": BRANCH}))
    )
    if not isinstance(listing, list):
        raise ApiError("the workflow list for %s is not a list" % repo)
    entries = []
    seen_names = set()
    for item in listing:
        if not isinstance(item, dict):
            raise ApiError("the workflow list for %s has an entry that is not an object" % repo)
        if item.get("type") not in (None, "file"):
            continue
        raw_path = item.get("path")
        raw_name = item.get("name")
        if raw_path is not None and not isinstance(raw_path, str):
            raise ApiError("the workflow list for %s has an unreadable path" % repo)
        path = (raw_path or "").strip()
        name = os.path.basename(path or (raw_name if isinstance(raw_name, str) else ""))
        if not name.endswith((".yml", ".yaml")):
            continue
        target = path or (".github/workflows/" + name)
        if (
            not target.startswith(".github/workflows/")
            or target != ".github/workflows/" + name
            or "/" in name
            or "\\" in name
            or name in (".", "..")
            or len(name) > 200
        ):
            raise ApiError("workflow list for %s has an unsafe path %s" % (repo, short_text(target, 80)))
        if name in seen_names:
            raise ApiError("workflow list for %s has a duplicate entry for %s" % (repo, name))
        seen_names.add(name)
        entries.append((name, target))
    files = {}
    for name, target in entries:
        data = client.get(
            "/repos/%s/contents/%s?%s"
            % (
                urllib.parse.quote(repo, safe="/"),
                urllib.parse.quote(target, safe="/"),
                _query({"ref": BRANCH}),
            )
        )
        files[name] = decode_content(data, "%s/%s" % (repo, target))
    return files


def scheduled_workflows_from_texts(workflows, problems=None):
    """Return one entry per scheduled workflow file, with its name and crons."""
    found = []
    if workflows is None:
        return found
    if not isinstance(workflows, dict):
        if problems is not None:
            problems.append({"file": "-", "reason": "workflow texts are not an object"})
        return found
    for filename in sorted(workflows):
        label = filename if isinstance(filename, str) else short_text(filename, 80)
        if not isinstance(filename, str) or not filename.endswith((".yml", ".yaml")):
            if problems is not None:
                problems.append({"file": label, "reason": "workflow file name is not a .yml or .yaml name"})
            continue
        text = workflows[filename]
        if not isinstance(text, str):
            if problems is not None:
                problems.append({"file": filename, "reason": "workflow text is not a string"})
            continue
        if not text.strip():
            if problems is not None:
                problems.append({"file": filename, "reason": "workflow file is empty"})
            continue
        if len(text.encode("utf-8", "replace")) > MAX_INPUT_BYTES:
            if problems is not None:
                problems.append({"file": filename, "reason": "workflow text is larger than the size limit"})
            continue
        if "\x00" in text:
            if problems is not None:
                problems.append({"file": filename, "reason": "workflow contains a NUL byte"})
            continue
        is_flow, flow_problem = flow_root_state(text)
        if is_flow and flow_problem:
            if problems is not None:
                problems.append({"file": filename, "reason": flow_problem})
            continue
        try:
            doc = load_yaml(text, strict=True)
        except (WorkflowParseError, ValueError) as error:
            if problems is not None:
                problems.append({"file": filename, "reason": short_text(error, 160)})
            continue
        data = doc.data if isinstance(doc.data, dict) else {}
        if not data:
            if problems is not None:
                problems.append({"file": filename, "reason": "workflow is empty or has no jobs mapping"})
            continue
        triggers = data.get("on")
        if not isinstance(triggers, dict) or "schedule" not in triggers:
            continue
        node = triggers.get("schedule")
        raw_crons = []
        if isinstance(node, list):
            for entry in node:
                if isinstance(entry, dict) and entry.get("cron") is not None:
                    cron = entry.get("cron")
                    if not isinstance(cron, str):
                        if problems is not None:
                            problems.append({"file": filename, "reason": "schedule cron is not text"})
                        continue
                    raw_crons.append(cron.strip().strip("'\""))
        elif isinstance(node, dict) and node.get("cron") is not None:
            cron = node.get("cron")
            if not isinstance(cron, str):
                if problems is not None:
                    problems.append({"file": filename, "reason": "schedule cron is not text"})
            else:
                raw_crons.append(cron.strip().strip("'\""))
        elif node is not None:
            if problems is not None:
                problems.append({"file": filename, "reason": "schedule trigger has an unreadable shape"})
            continue
        crons = []
        for cron in raw_crons:
            if not cron:
                if problems is not None:
                    problems.append({"file": filename, "reason": "schedule has an empty cron line"})
                continue
            if cron in crons:
                if problems is not None:
                    problems.append({"file": filename, "reason": "schedule has a duplicate cron line"})
                continue
            crons.append(cron)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            name = filename
        name = short_text(name.strip().strip("'\""), 160) or filename
        found.append(
            {
                "file": filename,
                "workflow": name,
                "crons": crons,
            }
        )
    return found


def expected_runs(crons, start, now):
    """Count cron firings in [start, now] for every cron line."""
    total = 0
    days = max(1, int((now - start).total_seconds() // 86400) + 1)
    if not isinstance(crons, list):
        raise ValueError("cron list is not a list")
    for cron in crons:
        if not isinstance(cron, str) or not cron.strip():
            raise ValueError("cron line is empty or not text")
        try:
            times = check_schedule_freshness._occurrences(cron, start, days=days)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("cron %s cannot be read (%s)" % (short_text(cron, 40), short_text(error, 80)))
        total += sum(1 for moment in times if start <= moment <= now)
    return total


def fetch_runs(client, repo, filename, start, now, warnings=None):
    """Read one page of schedule runs for one workflow in the window."""
    if not isinstance(repo, str) or not REPO_RE.fullmatch(repo.strip("/")):
        raise ApiError("repository name is not owner/name")
    repo = repo.strip("/")
    since = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    path = "/repos/%s/actions/workflows/%s/runs?%s" % (
        urllib.parse.quote(repo, safe="/"),
        urllib.parse.quote(filename, safe=""),
        _query(
            {
                "branch": BRANCH,
                "created": ">=" + since,
                "event": "schedule",
                "per_page": "100",
            }
        ),
    )
    data = client.get(path)
    if not isinstance(data, dict) or not isinstance(data.get("workflow_runs"), list):
        raise ApiError("the scheduled-runs response for %s/%s is not a list" % (repo, filename))
    times = []
    seen = set()
    for run in data["workflow_runs"]:
        def warn(reason):
            if warnings is not None:
                warnings.append({"repo": repo, "file": filename, "reason": reason})

        if not isinstance(run, dict):
            warn("skipped a run that is not an object")
            continue
        event = run.get("event")
        if event is not None and not isinstance(event, str):
            warn("skipped a run with an unreadable event")
            continue
        if event and event != "schedule":
            continue
        run_id = run.get("id")
        if run_id is not None:
            if isinstance(run_id, bool) or not isinstance(run_id, (int, str)) or not str(run_id).strip():
                warn("skipped a run with an unreadable id")
                continue
            key = str(run_id).strip()
            if key in seen:
                warn("skipped duplicate run id %s" % short_text(key, 40))
                continue
            seen.add(key)
        raw_when = run.get("created_at")
        if raw_when in (None, ""):
            raw_when = run.get("run_started_at")
        if raw_when in (None, ""):
            raw_when = run.get("updated_at")
        when = parse_time(raw_when, now)
        if when is None:
            warn("skipped a run with an unreadable or out-of-range timestamp")
            continue
        if start <= when <= now:
            times.append(when)
        else:
            warn("skipped a run outside the report window")
    times.sort()
    raw_runs = data["workflow_runs"]
    total = data.get("total_count")
    if (
        isinstance(total, bool)
        or not isinstance(total, int)
        or total < len(times)
        or total <= len(raw_runs)
    ):
        total = len(times)
    return times, total


def gap_stats(times):
    """Return (longest gap, newest gap) in whole minutes, or (None, None)."""
    if len(times) < 2:
        return None, None
    gaps = [
        int(round((later - earlier).total_seconds() / 60.0))
        for earlier, later in zip(times, times[1:])
    ]
    return max(gaps), gaps[-1]


def verdict_for(expected, actual):
    """Return the plain verdict for one workflow."""
    if expected < 3 or actual == 0:
        return "no data"
    if actual * 100 >= 90 * expected:
        return "reliable"
    if actual * 100 >= 50 * expected:
        return "late"
    return "dropped"


def measure_workflow(client, repo, workflow, now, days=DEFAULT_DAYS, warnings=None):
    """Measure one scheduled workflow."""
    now = _utc(now)
    if not isinstance(workflow, dict) or not isinstance(workflow.get("file"), str):
        raise ApiError("workflow entry is not an object with a file name")
    start = now - dt.timedelta(days=days)
    expected = expected_runs(workflow.get("crons") or [], start, now)
    times, actual = fetch_runs(client, repo, workflow["file"], start, now, warnings)
    longest, newest = gap_stats(times)
    percent = int(round(actual * 100.0 / expected)) if expected else 0
    return {
        "repo": repo,
        "workflow": workflow.get("workflow") or workflow["file"],
        "file": workflow["file"],
        "expected": expected,
        "actual": actual,
        "percent": percent,
        "longest_gap_minutes": longest,
        "newest_gap_minutes": newest,
        "verdict": verdict_for(expected, actual),
    }


def measure_workflows(client, repo, workflows, now, days=DEFAULT_DAYS, warnings=None):
    """Measure every scheduled workflow in one repo's workflow texts.

    Returns (records, missing, rate_limit_line). One API page is read per
    workflow. On a rate limit, the current and remaining workflows are named
    in `missing` and the rate-limit line is returned.
    """
    now = _utc(now)
    problems = []
    scheduled = scheduled_workflows_from_texts(workflows, problems)
    records = []
    missing = []
    for problem in problems:
        missing.append({
            "repo": repo,
            "workflow": problem["file"],
            "file": problem["file"],
            "reason": problem["reason"],
        })
    rate_limited = None
    for index, workflow in enumerate(scheduled):
        try:
            records.append(measure_workflow(client, repo, workflow, now, days, warnings))
        except Exception as error:  # noqa: BLE001 - one bad workflow is a missing row
            if _is_rate_limit(error):
                rate_limited = str(error)
                for rest in scheduled[index:]:
                    missing.append(
                        {
                            "repo": repo,
                            "workflow": rest.get("workflow") or rest["file"],
                            "file": rest["file"],
                            "reason": rate_limited,
                        }
                    )
                break
            missing.append(
                {
                    "repo": repo,
                    "workflow": workflow.get("workflow") or workflow["file"],
                    "file": workflow["file"],
                    "reason": "%s: %s" % (type(error).__name__, short_text(error, 160)),
                }
            )
    return records, missing, rate_limited


def total_of(records):
    """Return the total row for a list of measured workflows."""
    expected = sum(int(row.get("expected") or 0) for row in records)
    actual = sum(int(row.get("actual") or 0) for row in records)
    percent = int(round(actual * 100.0 / expected)) if expected else 0
    return {
        "workflows": len(records),
        "expected": expected,
        "actual": actual,
        "percent": percent,
    }


def build_payload(records, missing, now, days=DEFAULT_DAYS, rate_limited=None, warnings=None):
    """Build the JSON payload for the reliability report."""
    now = _utc(now)
    return {
        "schema_version": 1,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": days,
        "workflows": list(records),
        "missing": list(missing),
        "warnings": list(warnings or []),
        "rate_limited": bool(rate_limited),
        "rate_limit_line": rate_limited,
        "total": total_of(records),
    }


def measure_contract(contract, client, now, days=DEFAULT_DAYS):
    """Measure every scheduled workflow in every repo of the contract."""
    now = _utc(now)
    if not isinstance(contract, dict) or not isinstance(contract.get("repos"), dict) or not contract.get("repos"):
        raise ValueError("contract has no repos object with at least one repository")
    if isinstance(days, bool) or not isinstance(days, int) or days < 1 or days > 366:
        raise ValueError("days must be a whole number from 1 to 366")
    repos = sorted(contract["repos"].keys())
    records = []
    missing = []
    warnings = []
    rate_limited = None
    for repo in repos:
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
            missing.append({
                "repo": short_text(repo, 80),
                "workflow": "(not read)",
                "file": "",
                "reason": "repository name is not owner/name",
            })
            continue
        if rate_limited:
            missing.append(
                {
                    "repo": repo,
                    "workflow": "(not read)",
                    "file": "",
                    "reason": rate_limited,
                }
            )
            continue
        try:
            workflows = fetch_workflows(client, repo)
        except Exception as error:  # noqa: BLE001 - one bad repo is a missing row
            if _is_rate_limit(error):
                rate_limited = str(error)
                missing.append(
                    {
                        "repo": repo,
                        "workflow": "(not read)",
                        "file": "",
                        "reason": rate_limited,
                    }
                )
                continue
            missing.append(
                {
                    "repo": repo,
                    "workflow": "(not read)",
                    "file": "",
                    "reason": "%s: %s" % (type(error).__name__, short_text(error, 160)),
                }
            )
            continue
        repo_records, repo_missing, limit = measure_workflows(
            client, repo, workflows, now, days, warnings
        )
        records.extend(repo_records)
        missing.extend(repo_missing)
        if limit:
            rate_limited = limit
    return build_payload(records, missing, now, days, rate_limited, warnings)


def worst_workflows(records, limit=10):
    """Return the worst workflows first: dropped, late, no data, reliable."""
    ordered = sorted(
        records,
        key=lambda row: (
            RANK.get(row.get("verdict"), 4),
            row.get("percent") if row.get("percent") is not None else 101,
            row.get("repo") or "",
            row.get("workflow") or "",
        ),
    )
    return ordered[:limit] if limit else ordered


def _cell(value):
    if value is None:
        return "-"
    return str(value)


def render_table(records, limit=None):
    """Return a markdown table with one line per workflow."""
    rows = worst_workflows(records, limit) if limit else worst_workflows(records, 0)
    lines = [
        "| Repo | Workflow | Expected | Actual | Percent | Longest gap (min) | Newest gap (min) | Verdict |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| %s | %s | %s | %s | %s%% | %s | %s | %s |"
            % (
                _cell(row.get("repo")),
                _cell(row.get("workflow")),
                _cell(row.get("expected")),
                _cell(row.get("actual")),
                _cell(row.get("percent")),
                _cell(row.get("longest_gap_minutes")),
                _cell(row.get("newest_gap_minutes")),
                _cell(row.get("verdict")),
            )
        )
    return "\n".join(lines)


def _missing_line(missing):
    if not missing:
        return ""
    parts = []
    for item in missing:
        name = "%s/%s" % (item.get("repo") or "unknown", item.get("workflow") or "unknown")
        parts.append(name)
    return "Missing: %s." % ", ".join(parts)


def render_markdown(payload):
    """Return the full reliability table and total."""
    days = payload.get("window_days") or DEFAULT_DAYS
    records = payload.get("workflows") or []
    lines = [
        "# Schedule reliability",
        "",
        "Last %d days. Verdict: reliable >= 90%%, late 50-90%%, dropped < 50%%, "
        "no data = no runs or fewer than 3 expected." % days,
        "",
    ]
    if records:
        lines.append(render_table(records))
    else:
        lines.append("No scheduled workflows measured.")
    total = payload.get("total") or total_of(records)
    lines.append("")
    lines.append(
        "Total: expected %d, actual %d, %d%% across %d workflow(s)."
        % (
            total.get("expected", 0),
            total.get("actual", 0),
            total.get("percent", 0),
            total.get("workflows", 0),
        )
    )
    if payload.get("rate_limit_line"):
        lines.append("Rate limit hit: %s." % payload["rate_limit_line"])
    for warning in payload.get("warnings") or []:
        lines.append(
            "Warning: %s/%s: %s"
            % (
                warning.get("repo") or "unknown",
                warning.get("file") or "unknown",
                warning.get("reason") or "skipped an invalid entry",
            )
        )
    missing = _missing_line(payload.get("missing") or [])
    if missing:
        lines.append(missing)
    return "\n".join(lines).rstrip() + "\n"


def render_section(payload, limit=10):
    """Return the short `## Schedules` section for the weekly report."""
    days = payload.get("window_days") or DEFAULT_DAYS
    records = payload.get("workflows") or []
    lines = [
        "## Schedules",
        "",
        "Last %d days. Verdict: reliable >= 90%%, late 50-90%%, dropped < 50%%, "
        "no data = no runs or fewer than 3 expected." % days,
        "",
    ]
    if records:
        lines.append(render_table(records, limit))
    else:
        lines.append("No scheduled workflows measured.")
    total = payload.get("total") or total_of(records)
    lines.append("")
    lines.append(
        "Total: expected %d, actual %d, %d%% across %d workflow(s)."
        % (
            total.get("expected", 0),
            total.get("actual", 0),
            total.get("percent", 0),
            total.get("workflows", 0),
        )
    )
    if payload.get("rate_limit_line"):
        lines.append("Rate limit hit: %s." % payload["rate_limit_line"])
    for warning in payload.get("warnings") or []:
        lines.append(
            "Warning: %s/%s: %s"
            % (
                warning.get("repo") or "unknown",
                warning.get("file") or "unknown",
                warning.get("reason") or "skipped an invalid entry",
            )
        )
    missing = _missing_line(payload.get("missing") or [])
    if missing:
        lines.append(missing)
    lines.append("")
    return "\n".join(lines)


def load_contract(path):
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ValueError("%s cannot be read (%s)." % (path, error.strerror or error))
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("%s is larger than the %d-byte size limit." % (path, MAX_INPUT_BYTES))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("%s is not valid UTF-8 text." % path)
    if not text.strip():
        raise ValueError("%s is empty." % path)
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("%s is not valid JSON." % path)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no repos object with at least one repository." % path)
    for repo in repos:
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
            raise ValueError("%s has a repository name that is not owner/name: %s" % (path, short_text(repo, 80)))
    return data


def write_text(path, text, append=False):
    path = os.path.abspath(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    old = ""
    if append and os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            old = handle.read()
    fd, temp_path = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(old + text)
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def main(argv=None, client=None, now=None):
    parser = PlainArgumentParser(description="Measure schedule reliability for every repo.")
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))
    parser.add_argument("--out", default=None, help="optional markdown file to write")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--now", default=None, help="UTC time for tests, ISO 8601")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % short_text(error, 240), file=sys.stderr)
        return 1

    if isinstance(args.days, bool) or args.days is None or args.days < 1 or args.days > 366:
        print("Error: --days must be a whole number from 1 to 366", file=sys.stderr)
        return 1
    if now is None and args.now:
        now = parse_time(args.now)
        if now is None:
            print("Error: --now must be an ISO 8601 UTC time from 2000 onward", file=sys.stderr)
            return 1
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if not isinstance(now, dt.datetime):
        print("Error: now must be a datetime", file=sys.stderr)
        return 1
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    if now < MIN_TIME:
        print("Error: now must be from 2000 onward", file=sys.stderr)
        return 1

    try:
        contract = load_contract(args.contract)
    except (OSError, ValueError) as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1

    if client is None:
        token = os.environ.get(TOKEN_ENV, "").strip() or os.environ.get("GITHUB_TOKEN", "").strip()
        client = Client(token)

    try:
        payload = measure_contract(contract, client, now, days=args.days)
    except (ValueError, ApiError, LimitReached) as error:
        print("Error: %s" % short_text(error, 300), file=sys.stderr)
        return 1
    markdown = render_markdown(payload)
    print(markdown)
    if args.summary:
        try:
            write_text(args.summary, markdown, append=True)
        except OSError as error:
            print("Error: %s cannot be written (%s)" % (args.summary, error), file=sys.stderr)
            return 1
    if args.out:
        try:
            write_text(args.out, markdown)
        except OSError as error:
            print("Error: %s cannot be written (%s)" % (args.out, error), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
