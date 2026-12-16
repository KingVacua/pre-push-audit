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
import sys
import urllib.error
import urllib.parse
import urllib.request

import check_schedule_freshness
import check_workflows

API = "https://api.github.com"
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


def parse_time(value):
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
    return moment.astimezone(dt.timezone.utc)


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
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            return json.loads(text) if text else {}
        except Exception as error:  # noqa: BLE001 - a bad response is an API error
            raise ApiError("invalid JSON response: %s" % error)


def decode_content(item, label):
    """Decode one GitHub contents API file."""
    if not isinstance(item, dict):
        raise ApiError("%s is not a file" % label)
    content = item.get("content")
    if content is None:
        raise ApiError("%s has no content" % label)
    if (item.get("encoding") or "base64") == "base64":
        try:
            return base64.b64decode(content).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as error:
            raise ApiError("%s is not readable text (%s)" % (label, error))
    return str(content)


def fetch_workflows(client, repo):
    """Return {file name: text} for every workflow file on main."""
    listing = client.get(
        "/repos/%s/contents/.github/workflows?%s"
        % (urllib.parse.quote(str(repo).strip("/"), safe="/"), _query({"ref": BRANCH}))
    )
    if not isinstance(listing, list):
        raise ApiError("the workflow list for %s is not a list" % repo)
    files = {}
    for item in listing:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in (None, "file"):
            continue
        path = str(item.get("path") or "")
        name = os.path.basename(path or str(item.get("name") or ""))
        if not name.endswith((".yml", ".yaml")):
            continue
        target = path or (".github/workflows/" + name)
        data = client.get(
            "/repos/%s/contents/%s?%s"
            % (
                urllib.parse.quote(str(repo).strip("/"), safe="/"),
                urllib.parse.quote(target, safe="/"),
                _query({"ref": BRANCH}),
            )
        )
        files[name] = decode_content(data, "%s/%s" % (repo, target))
    return files


def scheduled_workflows_from_texts(workflows):
    """Return one entry per scheduled workflow file, with its name and crons."""
    found = []
    for filename in sorted(workflows or {}):
        text = workflows[filename]
        try:
            doc = check_workflows.load_yaml(text)
        except Exception:  # noqa: BLE001 - a bad workflow is skipped, not a crash
            continue
        data = doc.data if isinstance(doc.data, dict) else {}
        triggers = data.get("on")
        if not isinstance(triggers, dict) or "schedule" not in triggers:
            continue
        node = triggers.get("schedule")
        crons = []
        if isinstance(node, list):
            for entry in node:
                if isinstance(entry, dict) and entry.get("cron"):
                    cron = str(entry.get("cron")).strip().strip("'\"")
                    if cron:
                        crons.append(cron)
        elif isinstance(node, dict) and node.get("cron"):
            cron = str(node.get("cron")).strip().strip("'\"")
            if cron:
                crons.append(cron)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            name = filename
        found.append(
            {
                "file": filename,
                "workflow": name.strip().strip("'\""),
                "crons": crons,
            }
        )
    return found


def expected_runs(crons, start, now):
    """Count cron firings in [start, now] for every cron line."""
    total = 0
    days = max(1, int((now - start).total_seconds() // 86400) + 1)
    for cron in crons or []:
        times = check_schedule_freshness._occurrences(cron, start, days=days)
        total += sum(1 for moment in times if start <= moment <= now)
    return total


def fetch_runs(client, repo, filename, start, now):
    """Read one page of schedule runs for one workflow in the window."""
    since = start.strftime("%Y-%m-%dT%H:%M:%SZ")
    path = "/repos/%s/actions/workflows/%s/runs?%s" % (
        urllib.parse.quote(str(repo).strip("/"), safe="/"),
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
    for run in data["workflow_runs"]:
        if not isinstance(run, dict):
            continue
        event = run.get("event")
        if event and event != "schedule":
            continue
        when = parse_time(run.get("created_at") or run.get("run_started_at") or run.get("updated_at"))
        if when is None:
            continue
        if start <= when <= now:
            times.append(when)
    times.sort()
    total = data.get("total_count")
    if not isinstance(total, int) or total < len(times):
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


def measure_workflow(client, repo, workflow, now, days=DEFAULT_DAYS):
    """Measure one scheduled workflow."""
    now = _utc(now)
    start = now - dt.timedelta(days=days)
    expected = expected_runs(workflow.get("crons") or [], start, now)
    times, actual = fetch_runs(client, repo, workflow["file"], start, now)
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


def measure_workflows(client, repo, workflows, now, days=DEFAULT_DAYS):
    """Measure every scheduled workflow in one repo's workflow texts.

    Returns (records, missing, rate_limit_line). One API page is read per
    workflow. On a rate limit, the current and remaining workflows are named
    in `missing` and the rate-limit line is returned.
    """
    now = _utc(now)
    scheduled = scheduled_workflows_from_texts(workflows)
    records = []
    missing = []
    rate_limited = None
    for index, workflow in enumerate(scheduled):
        try:
            records.append(measure_workflow(client, repo, workflow, now, days))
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
                    "reason": "%s: %s" % (type(error).__name__, error),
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


def build_payload(records, missing, now, days=DEFAULT_DAYS, rate_limited=None):
    """Build the JSON payload for the reliability report."""
    now = _utc(now)
    return {
        "schema_version": 1,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": days,
        "workflows": list(records),
        "missing": list(missing),
        "rate_limited": bool(rate_limited),
        "rate_limit_line": rate_limited,
        "total": total_of(records),
    }


def measure_contract(contract, client, now, days=DEFAULT_DAYS):
    """Measure every scheduled workflow in every repo of the contract."""
    now = _utc(now)
    records = []
    missing = []
    rate_limited = None
    repos = sorted((contract.get("repos") or {}).keys())
    for repo in repos:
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
                    "reason": "%s: %s" % (type(error).__name__, error),
                }
            )
            continue
        repo_records, repo_missing, limit = measure_workflows(
            client, repo, workflows, now, days
        )
        records.extend(repo_records)
        missing.extend(repo_missing)
        if limit:
            rate_limited = limit
    return build_payload(records, missing, now, days, rate_limited)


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
    missing = _missing_line(payload.get("missing") or [])
    if missing:
        lines.append(missing)
    lines.append("")
    return "\n".join(lines)


def load_contract(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no repos object with at least one repository." % path)
    return data


def write_text(path, text):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(description="Measure schedule reliability for every repo.")
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))
    parser.add_argument("--out", default=None, help="optional markdown file to write")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--now", default=None, help="UTC time for tests, ISO 8601")
    args = parser.parse_args(argv)

    if now is None and args.now:
        now = parse_time(args.now)
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)

    try:
        contract = load_contract(args.contract)
    except (OSError, ValueError) as error:
        print("::error title=Reliability report not written::%s" % error, file=sys.stderr)
        return 1

    if client is None:
        token = os.environ.get(TOKEN_ENV, "").strip() or os.environ.get("GITHUB_TOKEN", "").strip()
        client = Client(token)

    payload = measure_contract(contract, client, now, days=args.days)
    markdown = render_markdown(payload)
    print(markdown)
    if args.summary:
        try:
            with open(args.summary, "a", encoding="utf-8") as handle:
                handle.write(markdown)
        except OSError as error:
            print("::warning::Could not write the step summary: %s" % error, file=sys.stderr)
    if args.out:
        try:
            write_text(args.out, markdown)
        except OSError as error:
            print("::error title=Reliability report not written::%s" % error, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
