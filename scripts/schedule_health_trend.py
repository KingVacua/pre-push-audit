#!/usr/bin/env python3
"""Write a 30-day schedule health trend view from main run history.

This reads the completed runs of the schedule health workflow on main for one
repository, counts red and green runs per UTC day, and counts STALE lines in
each red run log. A red run is recovered when a later run on main succeeds,
and the report shows the recovery time in minutes.

Run this from `.github/workflows/schedule-health.yml` after the health check
with `if: always()`, so a red check still writes its trend. A GitHub API or log
read failure is written as a plain warning and the command exits 0 after it
writes the report files; only a report write failure exits 1.

Usage:
    python3 scripts/schedule_health_trend.py --repo KingVacua/pre-push-audit \
        --days 30 --write reports/schedule-health-trend.md \
        --json reports/schedule-health-trend.json --summary "$GITHUB_STEP_SUMMARY"

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import statistics
import sys
import urllib.parse

import ecosystem_report
import open_repeat_issues

DEFAULT_REPO = "KingVacua/pre-push-audit"
DEFAULT_WORKFLOW = ".github/workflows/schedule-health.yml"
DEFAULT_DAYS = 30
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
STALE_RE = re.compile(r"\bstate=STALE\b")
FAILING_RE = re.compile(r"\bstate=FAILING\b")
NEVER_RAN_RE = re.compile(r"\bstate=NEVER RAN\b")


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def resolve_now(value):
    """Read an ISO time or return the current UTC time once."""
    if value is None:
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(value, dt.datetime):
        moment = value
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=dt.timezone.utc)
        return moment.astimezone(dt.timezone.utc)
    moment = ecosystem_report.parse_time(value)
    if moment is None:
        raise ValueError("--now must be an ISO 8601 time")
    return moment


def format_time(moment):
    """Format one UTC time as GitHub writes it."""
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Client:
    """Small GitHub API client for run history and job logs."""

    def __init__(self, token=None):
        self.token = (
            token
            or os.environ.get("GH_TOKEN")
            or os.environ.get("GITHUB_TOKEN")
            or ""
        ).strip()
        self.inner = ecosystem_report.Client(self.token)

    def get(self, path):
        return self.inner.get(path)

    def download(self, path):
        return self.inner.download(path)


def run_moment(run):
    """Return the UTC time of one run, or None."""
    return ecosystem_report.parse_time(
        run.get("created_at") or run.get("run_started_at") or run.get("updated_at") or ""
    )


def list_runs(client, repo, workflow, now, days):
    """Return completed main runs for one workflow since the trend window."""
    since = format_time(now - dt.timedelta(days=int(days)))
    path = "/repos/%s/actions/workflows/%s/runs?%s" % (
        urllib.parse.quote(str(repo).strip("/"), safe="/"),
        urllib.parse.quote(str(workflow), safe=""),
        query(
            {
                "branch": "main",
                "created": ">=" + since,
                "per_page": "100",
                "status": "completed",
            }
        ),
    )
    data = client.get(path)
    if not isinstance(data, dict) or not isinstance(data.get("workflow_runs"), list):
        raise ecosystem_report.ApiError("the runs response has no workflow_runs list")
    runs = []
    for raw in data["workflow_runs"]:
        if not isinstance(raw, dict):
            continue
        moment = run_moment(raw)
        if moment is None or moment < now - dt.timedelta(days=int(days)):
            continue
        branch = raw.get("head_branch")
        if branch and branch != "main":
            continue
        status = str(raw.get("status") or "").strip().lower()
        if status and status != "completed":
            continue
        run_id = raw.get("id")
        if not isinstance(run_id, int) or run_id <= 0:
            continue
        runs.append(
            {
                "id": run_id,
                "head_sha": str(raw.get("head_sha") or ""),
                "name": str(raw.get("name") or "schedule health"),
                "conclusion": str(raw.get("conclusion") or "").strip().lower(),
                "created_at": format_time(moment),
                "moment": moment,
            }
        )
    runs.sort(key=lambda run: (run["moment"], run["id"]))
    return runs


def stale_count(client, repo, run, errors):
    """Return the number of STALE lines in one red run log, or None."""
    try:
        log_text, _tail, error = open_repeat_issues.newest_log(client, repo, run)
    except Exception as exc:  # noqa: BLE001 - one unreadable log is a plain warning
        log_text, error = None, str(exc)
    if error or log_text is None:
        errors.append("run %s log not read: %s" % (run["id"], error or "no log"))
        return None
    return len(STALE_RE.findall(log_text))


def build_trend(repo, workflow, runs, client, now, days):
    """Build the trend object from sorted runs."""
    errors = []
    successes = [run for run in runs if run["conclusion"] == "success"]
    daily = collections.defaultdict(
        lambda: {
            "date": "",
            "runs": 0,
            "green": 0,
            "red": 0,
            "stale_items": 0,
            "stale_known": True,
            "recoveries": [],
        }
    )
    red_details = []
    for run in runs:
        day = run["moment"].astimezone(dt.timezone.utc).strftime("%Y-%m-%d")
        bucket = daily[day]
        bucket["date"] = day
        bucket["runs"] += 1
        if run["conclusion"] == "success":
            bucket["green"] += 1
            continue
        if run["conclusion"] not in FAILED_CONCLUSIONS:
            continue
        bucket["red"] += 1
        stale = stale_count(client, repo, run, errors)
        if stale is None:
            bucket["stale_known"] = False
        else:
            bucket["stale_items"] += stale
        later = next(
            (
                success
                for success in successes
                if success["moment"] > run["moment"] and success["id"] != run["id"]
            ),
            None,
        )
        recovery = None
        if later is not None:
            recovery = round(
                (later["moment"] - run["moment"]).total_seconds() / 60.0, 1
            )
            bucket["recoveries"].append(recovery)
        red_details.append(
            {
                "run_id": run["id"],
                "date": day,
                "created_at": run["created_at"],
                "conclusion": run["conclusion"],
                "stale_items": stale,
                "recovery_minutes": recovery,
                "recovered_by_run": later["id"] if later else None,
            }
        )
    days_out = []
    for day in sorted(daily):
        bucket = daily[day]
        recoveries = bucket.pop("recoveries")
        bucket["median_recovery_minutes"] = (
            round(statistics.median(recoveries), 1) if recoveries else None
        )
        days_out.append(bucket)
    green = sum(day["green"] for day in days_out)
    red = sum(day["red"] for day in days_out)
    stale_total = sum(day["stale_items"] for day in days_out)
    recovered = sum(1 for item in red_details if item["recovery_minutes"] is not None)
    return {
        "schema_version": 1,
        "repo": repo,
        "workflow": workflow,
        "days": int(days),
        "generated_at": format_time(now),
        "window_start": format_time(now - dt.timedelta(days=int(days))),
        "runs_checked": len(runs),
        "green_runs": green,
        "red_runs": red,
        "stale_findings": stale_total,
        "recovered_reds": recovered,
        "unrecovered_reds": red - recovered,
        "daily": days_out,
        "red_details": red_details,
        "errors": errors,
        "error": None,
    }


def render_markdown(report):
    """Return the trend view as Markdown."""
    lines = [
        "# Schedule health trend (last %d days)" % report["days"],
        "",
        "Repository: `%s`" % report["repo"],
        "Workflow: `%s`" % report["workflow"],
        "Generated: %s" % report["generated_at"],
        "",
        "Window: %s to %s" % (report["window_start"], report["generated_at"]),
        "",
    ]
    if report.get("error"):
        lines.append("Error: %s" % report["error"])
        lines.append("")
    lines.extend(
        [
            "| Date (UTC) | Runs | Green | Red | STALE items | Recovered (median min) |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    if not report["daily"]:
        lines.append("| _none_ | 0 | 0 | 0 | 0 | - |")
    for day in report["daily"]:
        stale = str(day["stale_items"]) if day.get("stale_known", True) else "?"
        recovery = day.get("median_recovery_minutes")
        lines.append(
            "| %s | %d | %d | %d | %s | %s |"
            % (
                day["date"],
                day["runs"],
                day["green"],
                day["red"],
                stale,
                "-" if recovery is None else "%.1f" % recovery,
            )
        )
    lines.append("")
    lines.append(
        "Total: %d runs, %d green, %d red, %d STALE items, %d recovered reds, %d unrecovered."
        % (
            report["runs_checked"],
            report["green_runs"],
            report["red_runs"],
            report["stale_findings"],
            report["recovered_reds"],
            report["unrecovered_reds"],
        )
    )
    if report.get("red_details"):
        lines.extend(
            [
                "",
                "## Red runs",
                "",
                "| Date (UTC) | Run | STALE items | Recovery (min) |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for item in report["red_details"]:
            lines.append(
                "| %s | %d | %s | %s |"
                % (
                    item["date"],
                    item["run_id"],
                    "?" if item["stale_items"] is None else item["stale_items"],
                    "not recovered"
                    if item["recovery_minutes"] is None
                    else "%.1f" % item["recovery_minutes"],
                )
            )
    if report.get("errors"):
        lines.extend(["", "## Warnings", ""])
        for error in report["errors"][:20]:
            lines.append("- %s" % error)
    lines.append("")
    return "\n".join(lines)


def summary_text(report):
    """Return one plain summary line for logs and the step summary."""
    text = (
        "%d-day schedule health trend for %s: %d runs, %d green, %d red, "
        "%d STALE items, %d recovered, %d unrecovered."
        % (
            report["days"],
            report["repo"],
            report["runs_checked"],
            report["green_runs"],
            report["red_runs"],
            report["stale_findings"],
            report["recovered_reds"],
            report["unrecovered_reds"],
        )
    )
    if report.get("error"):
        text += " Error: %s" % report["error"]
    elif report.get("errors"):
        text += " Warnings: %d." % len(report["errors"])
    return text


def write_text(path, text):
    """Write one report file, creating its folder."""
    absolute = os.path.abspath(path)
    folder = os.path.dirname(absolute)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(absolute, "w", encoding="utf-8") as handle:
        handle.write(text)
    return absolute


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(
        description="Write a 30-day schedule health trend view from main run history."
    )
    parser.add_argument("--repo", default=DEFAULT_REPO, help="repository owner/name")
    parser.add_argument(
        "--workflow",
        default=DEFAULT_WORKFLOW,
        help="schedule health workflow file path on main",
    )
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="trend window in days")
    parser.add_argument("--now", default=None, help="ISO 8601 UTC time, for tests and reruns")
    parser.add_argument("--write", default="", help="write the Markdown trend view to this path")
    parser.add_argument("--json", dest="json_path", default="", help="write the JSON trend report to this path")
    parser.add_argument("--summary", default="", help="append the summary line to this file")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    if args.days < 1 or args.days > 90:
        print("Error: --days must be between 1 and 90.", file=sys.stderr)
        return 1
    try:
        now = resolve_now(now if now is not None else args.now)
    except ValueError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    if client is None:
        client = Client()
    try:
        runs = list_runs(client, args.repo, args.workflow, now, args.days)
        report = build_trend(args.repo, args.workflow, runs, client, now, args.days)
    except Exception as error:  # noqa: BLE001 - a trend read failure must not hide the trend view
        report = {
            "schema_version": 1,
            "repo": args.repo,
            "workflow": args.workflow,
            "days": int(args.days),
            "generated_at": format_time(now),
            "window_start": format_time(now - dt.timedelta(days=int(args.days))),
            "runs_checked": 0,
            "green_runs": 0,
            "red_runs": 0,
            "stale_findings": 0,
            "recovered_reds": 0,
            "unrecovered_reds": 0,
            "daily": [],
            "red_details": [],
            "errors": [],
            "error": open_repeat_issues.reason(error),
        }
    try:
        if args.write:
            write_text(args.write, render_markdown(report))
        if args.json_path:
            write_text(args.json_path, json.dumps(report, indent=2, sort_keys=True) + "\n")
        line = summary_text(report)
        print(line)
        if args.summary:
            with open(args.summary, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except OSError as error:
        print("Error: trend report not written: %s" % error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
