#!/usr/bin/env python3
"""Check that every scheduled workflow has a recent completed run (rule P26).

GitHub's scheduler is best effort: it can delay, skip or stop a schedule with
no error anywhere. This check reads every workflow with an `on.schedule`
trigger, works out the expected period from its cron, reads the newest
completed run of that workflow on `main` from the GitHub API, and marks it:

    fresh    the newest completed run is inside 2 periods;
    stale    the newest completed run is older than 2 periods; the finding
             names how old the run is;
    unknown  the API cannot answer, with the reason printed on one plain line.

Only `stale` fails the check. An `unknown` caused by a failed API call with a
token available is also a finding, so a broken API call cannot look clean. An
`unknown` caused by a missing token is printed and skipped, not a finding. A
repository with no schedules passes.

The token comes from the `GH_TOKEN` environment variable that the workflow
step already provides. When it is absent the API part is skipped and a plain
line says so. No new secret is needed. There is one API call per workflow, no
pagination, and a clear line when the rate limit is hit.

Usage:
    python3 scripts/check_schedule_freshness.py <repo-root> [--repo-name owner/name]

Exit 1 when there is a finding or the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request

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

RULE = "P26"
WORKFLOW_DIR = os.path.join(".github", "workflows")
API = "https://api.github.com"
TOKEN_ENV = "GH_TOKEN"
USER_AGENT = "kingvacua-pre-push-audit"
MAX_INPUT_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MIN_TIME = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)


class LimitReached(RuntimeError):
    """The GitHub API rate limit was reached."""


class ApiError(RuntimeError):
    """The GitHub API call failed or returned an unusable response."""


# --- crons -----------------------------------------------------------------


def _expand(field, low, high):
    """Expand one cron field into a sorted list of integers."""
    text = field.strip()
    if not text:
        raise ValueError("empty cron field")
    out = set()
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
    return sorted(out)


def _occurrences(cron, start, days):
    """Every firing time of a 5-field cron in a window, in UTC."""
    fields = str(cron).split()
    if len(fields) != 5:
        raise ValueError("cron must have 5 fields, got %r" % cron)
    minutes = _expand(fields[0], 0, 59)
    hours = _expand(fields[1], 0, 23)
    days_of_month = set(_expand(fields[2], 1, 31))
    months = set(_expand(fields[3], 1, 12))
    days_of_week = {value % 7 for value in _expand(fields[4], 0, 6)}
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


def _period_minutes(cron, now):
    """Median gap in minutes, or raise ValueError when the cron gives none."""
    for days in (140, 800):
        times = _occurrences(cron, now - dt.timedelta(days=days // 2), days=days)
        if len(times) >= 2:
            gaps = sorted((later - earlier).total_seconds() / 60 for earlier, later in zip(times, times[1:]))
            return int(gaps[len(gaps) // 2])
    raise ValueError("not enough firings in a year to work out a period")


def period_minutes(cron, now=None):
    """Expected gap between runs in minutes; 0 when the cron cannot be read."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    try:
        return _period_minutes(cron, now)
    except (TypeError, ValueError):
        return 0


def format_duration(minutes):
    """A short human duration such as 15m, 6h or 2d 4h."""
    total = int(round(float(minutes)))
    if total < 60:
        return "%dm" % total
    hours, mins = divmod(total, 60)
    if hours < 24:
        return "%dh %dm" % (hours, mins) if mins else "%dh" % hours
    days, hours = divmod(hours, 24)
    return "%dd %dh" % (days, hours) if hours else "%dd" % days


# --- local workflow reading ------------------------------------------------


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    """One finding as the tuple that check_all.py uses."""
    return (label_of(rel, repo_name), int(line), RULE, message)


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def format_finding(value):
    """Format a finding tuple as one checker line."""
    label, number, rule, message = value
    return "%s:%d: %s %s" % (label, int(number), rule, message)


def failed(error):
    """Return one finding that says the check itself failed."""
    return (
        "checker:1: P26 the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_schedule_freshness.py."
        % (type(error).__name__, error)
    )


def _workflow_name(doc, filename):
    name = doc.data.get("name") if isinstance(doc.data, dict) else None
    if isinstance(name, str) and name.strip():
        return name.strip().strip("'\"")
    return filename


def scheduled_workflows(root):
    """Every workflow with a `schedule` trigger, grouped one per workflow file."""
    if not os.path.isdir(root):
        raise ValueError("repository root %s is not a directory" % root)
    paths, problems = workflow_scan(root)
    out = []
    for rel, problem in problems:
        out.append({
            "file": os.path.basename(rel),
            "rel": rel,
            "path": rel,
            "name": os.path.basename(rel),
            "line": 1,
            "crons": [],
            "parse_error": problem,
        })
    for path in sorted(paths):
        filename = os.path.basename(path)
        rel = WORKFLOW_DIR.replace(os.sep, "/") + "/" + filename
        item = {
            "file": filename,
            "rel": rel,
            "path": rel,
            "name": filename,
            "line": 1,
            "crons": [],
            "parse_error": None,
        }
        try:
            text = read_workflow_file(path)
            if "\x00" in text:
                raise ValueError("workflow contains a NUL byte")
            is_flow, flow_problem = flow_root_state(text)
            if is_flow and flow_problem:
                raise ValueError(flow_problem)
            doc = load_yaml(text, strict=True)
        except (WorkflowReadError, WorkflowParseError, ValueError, OSError) as error:
            item["parse_error"] = short_text(error, 180)
            out.append(item)
            continue
        item["name"] = _workflow_name(doc, filename)
        triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
        if not isinstance(triggers, dict) or "schedule" not in triggers:
            continue
        node = triggers.get("schedule")
        crons = []
        lines = []
        if isinstance(node, list):
            for index, entry in enumerate(node):
                if not isinstance(entry, dict) or "cron" not in entry:
                    continue
                raw_cron = entry.get("cron")
                if not isinstance(raw_cron, str):
                    continue
                cron = raw_cron.strip().strip("'\"")
                if not cron or cron in crons:
                    continue
                crons.append(cron)
                lines.append(
                    doc.line(
                        ("on", "schedule", index, "cron"),
                        doc.line(("on", "schedule"), doc.line(("on",), 1)),
                    )
                )
        elif isinstance(node, dict) and isinstance(node.get("cron"), str):
            cron = node["cron"].strip().strip("'\"")
            if cron:
                crons.append(cron)
        item["crons"] = crons
        if lines:
            item["line"] = int(lines[0])
        else:
            item["line"] = int(doc.line(("on", "schedule"), doc.line(("on",), 1)))
        out.append(item)
    out.sort(key=lambda entry: entry["rel"])
    return out


# --- the API ---------------------------------------------------------------


class Client:
    """Small GitHub API client. The token travels in a header, never in argv."""

    def __init__(self, token, base=API, opener=None):
        self.token = (token or "").strip()
        self.base = base.rstrip("/")
        self.opener = opener or urllib.request.urlopen
        self.calls = 0

    def newest_completed(self, repo_name, workflow_file):
        """Read the newest completed run for one workflow, with one API call."""
        self.calls += 1
        query = urllib.parse.urlencode(
            {"branch": "main", "status": "completed", "per_page": "1"}
        )
        url = "%s/repos/%s/actions/workflows/%s/runs?%s" % (
            self.base,
            urllib.parse.quote(str(repo_name).strip("/"), safe="/"),
            urllib.parse.quote(str(workflow_file), safe=""),
            query,
        )
        request = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with self.opener(request, timeout=30) as response:
                raw = response.read()
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ApiError("response is larger than the size limit")
        except urllib.error.HTTPError as error:
            headers = error.headers or {}
            body = ""
            try:
                body = error.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001 - the error body is only for the message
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
            message = "HTTP %d %s" % (error.code, getattr(error, "reason", "") or "")
            if body.strip():
                message += ": " + " ".join(body.split())[:160]
            raise ApiError(message.strip())
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ApiError("network error: %s" % getattr(error, "reason", error))
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            if not isinstance(text, str):
                raise ValueError("response is not text")
            return json.loads(text) if text else {}
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - a bad response is unknown, not a crash
            raise ApiError("invalid JSON response: %s" % short_text(error, 120))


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


def _newest_completed_time(payload, now=None):
    """Return (time, reason) for the newest completed run in an API payload."""
    if not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
        raise ApiError("response has no workflow_runs list")
    runs = payload["workflow_runs"]
    if not runs:
        return None, "no completed run on main"
    newest = None
    unreadable = False
    seen_ids = set()
    for run in runs:
        if not isinstance(run, dict):
            unreadable = True
            continue
        run_id = run.get("id")
        if run_id is not None:
            if isinstance(run_id, bool) or not isinstance(run_id, (int, str)) or not str(run_id).strip():
                unreadable = True
                continue
            key = str(run_id).strip()
            if key in seen_ids:
                continue
            seen_ids.add(key)
        when = None
        for key in ("created_at", "run_started_at", "updated_at"):
            value = run.get(key)
            if value not in (None, ""):
                when = _parse_time(value, now)
                if when is not None:
                    break
        if when is None:
            unreadable = True
            continue
        if newest is None or when > newest:
            newest = when
    if newest is None:
        if unreadable:
            return None, "newest completed run has no readable timestamp"
        return None, "no completed run on main"
    return newest, None


# --- evaluation ------------------------------------------------------------


def _base_record(schedule, repo_name, token_available):
    rel = schedule["rel"]
    return {
        "file": schedule["file"],
        "path": schedule["path"],
        "rel": rel,
        "label": label_of(rel, repo_name),
        "workflow": schedule["name"],
        "line": int(schedule["line"]),
        "crons": list(schedule["crons"]),
        "period_minutes": 0,
        "age_minutes": None,
        "status": "unknown",
        "reason": None,
        "api_failed": False,
        "token_available": bool(token_available),
        "finding": None,
        "notice": None,
    }


def _unknown(schedule, repo_name, reason, *, token_available=False, api_failed=False, as_finding=False):
    record = _base_record(schedule, repo_name, token_available)
    record["status"] = "unknown"
    record["reason"] = reason
    record["api_failed"] = bool(api_failed)
    if as_finding:
        message = (
            "schedule freshness is unknown: %s. The API call failed, so the schedule was "
            "not checked. Dispatch it by hand, then check its cron and permissions." % reason
        )
        record["finding"] = (
            record["label"],
            record["line"],
            RULE,
            message,
        )
    else:
        record["notice"] = "P26 unknown %s (%s): %s" % (
            record["label"],
            record["workflow"],
            reason,
        )
    return record


def evaluate(root, repo_name="", *, now=None, token=None, client=None):
    """Return one result record per scheduled workflow, plus any rate-limit note."""
    workflows = scheduled_workflows(root)
    if not workflows:
        return []

    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)

    if token is None:
        token = os.environ.get(TOKEN_ENV, "").strip()
    token = (token or "").strip()
    if client is None and token:
        client = Client(token)
    api_available = bool(token) and client is not None

    results = []
    for index, schedule in enumerate(workflows):
        if schedule.get("parse_error"):
            record = _unknown(
                schedule,
                repo_name,
                "workflow could not be read: %s" % schedule["parse_error"],
                token_available=api_available,
                api_failed=True,
                as_finding=True,
            )
            results.append(record)
            continue
        if not schedule["crons"]:
            results.append(
                _unknown(
                    schedule,
                    repo_name,
                    "schedule trigger has no cron line",
                    token_available=api_available,
                )
            )
            continue
        if not api_available:
            results.append(
                _unknown(
                    schedule,
                    repo_name,
                    "%s is not set; API check skipped" % TOKEN_ENV,
                    token_available=False,
                )
            )
            continue

        period = 0
        cron_error = None
        periods = []
        for cron in schedule["crons"]:
            try:
                value = _period_minutes(cron, now)
                periods.append((cron, value))
                if period == 0 or value < period:
                    period = value
            except (TypeError, ValueError) as error:
                cron_error = "cannot work out the expected period from cron `%s`: %s" % (cron, error)
                break
        if cron_error or period <= 0:
            results.append(
                _unknown(
                    schedule,
                    repo_name,
                    cron_error or "cannot work out the expected period from the cron",
                    token_available=True,
                )
            )
            continue

        if "/" not in repo_name:
            results.append(
                _unknown(
                    schedule,
                    repo_name,
                    "repository name `owner/name` is required for the API check",
                    token_available=True,
                )
            )
            continue

        try:
            payload = client.newest_completed(repo_name, schedule["file"])
            newest, reason = _newest_completed_time(payload, now)
        except LimitReached as error:
            reason = str(error)
            record = _unknown(
                schedule,
                repo_name,
                reason + "; remaining schedules were not checked",
                token_available=True,
                api_failed=True,
                as_finding=True,
            )
            record["period_minutes"] = period
            record["rate_limited"] = True
            results.append(record)
            remaining = len(workflows) - index - 1
            results.append(
                {
                    "status": "rate_limit",
                    "kind": "rate_limit",
                    "label": record["label"],
                    "workflow": record["workflow"],
                    "notice": "P26 rate limit hit while checking %s (%s); stopped after %d of %d "
                    "scheduled workflow(s), %d remaining not checked."
                    % (
                        record["label"],
                        record["workflow"],
                        index + 1,
                        len(workflows),
                        remaining,
                    ),
                    "finding": None,
                }
            )
            break
        except ApiError as error:
            record = _unknown(
                schedule,
                repo_name,
                str(error),
                token_available=True,
                api_failed=True,
                as_finding=True,
            )
            record["period_minutes"] = period
            results.append(record)
            continue
        except Exception as error:  # noqa: BLE001 - a client failure is unknown, not a crash
            record = _unknown(
                schedule,
                repo_name,
                "%s: %s" % (type(error).__name__, error),
                token_available=True,
                api_failed=True,
                as_finding=True,
            )
            record["period_minutes"] = period
            results.append(record)
            continue

        if newest is None:
            record = _unknown(
                schedule,
                repo_name,
                reason or "no completed run on main",
                token_available=True,
            )
            record["period_minutes"] = period
            results.append(record)
            continue

        age_minutes = max(0.0, (now - newest).total_seconds() / 60)
        record = _base_record(schedule, repo_name, True)
        record["period_minutes"] = period
        record["age_minutes"] = age_minutes
        if age_minutes <= 2 * period:
            record["status"] = "fresh"
            results.append(record)
            continue

        record["status"] = "stale"
        age_int = int(age_minutes)
        message = (
            "schedule freshness is stale: newest completed run is %s old (%d minutes), "
            "older than 2 periods (%s) for a %s cron. Dispatch it by hand, then check "
            "its cron and permissions."
            % (
                format_duration(age_minutes),
                age_int,
                format_duration(2 * period),
                format_duration(period),
            )
        )
        record["reason"] = message
        record["finding"] = (
            record["label"],
            record["line"],
            RULE,
            message,
        )
        results.append(record)
    return results


def notice_lines(records):
    """Plain lines for unknown results that are not findings, plus rate-limit lines."""
    lines = []
    for record in records:
        if record.get("finding"):
            continue
        notice = record.get("notice")
        if notice:
            lines.append(notice)
    return sorted(lines)


def check_findings(root, repo_name="", *, now=None, token=None, client=None):
    """Return P26 findings as tuples for check_all.py."""
    records = evaluate(root, repo_name, now=now, token=token, client=client)
    return [record["finding"] for record in records if record.get("finding")]


def check(root, repo_name="", *, now=None, token=None, client=None):
    """Return every line this check prints: finding lines and unknown lines."""
    records = evaluate(root, repo_name, now=now, token=token, client=client)
    lines = []
    for record in records:
        if record.get("finding"):
            lines.append(format_finding(record["finding"]))
        elif record.get("notice"):
            lines.append(record["notice"])
    return lines


def main(argv=None):
    parser = PlainArgumentParser(
        description="Check that every scheduled workflow has a recent completed run."
    )
    parser.add_argument("repo", help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % short_text(error, 240), file=sys.stderr)
        return 1

    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print("Error: %s: is not a directory" % args.repo, file=sys.stderr)
        return 1
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        records = evaluate(root, repo_name)
    except ValueError as error:
        print("Error: %s" % short_text(error, 300), file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(failed(error))
        print("1 findings")
        return 1
    findings = sorted((record["finding"] for record in records if record.get("finding")), key=lambda item: (item[0], item[1], item[2], item[3]))
    for value in findings:
        print(format_finding(value))
    for line in notice_lines(records):
        print(line)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
