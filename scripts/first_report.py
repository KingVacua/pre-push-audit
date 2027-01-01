#!/usr/bin/env python3
"""Write the measured first report for one customer folder.

Usage:
    python3 scripts/first_report.py customers/<owner>-<repo>
    python3 scripts/first_report.py --repository owner/repo --customers-dir customers

The script runs the same workflow checks as the customer trial, then writes
`customers/<owner>-<repo>/FIRST-REPORT.md`. When the scan finishes, the state
file says `ready to send`. When the repository cannot be read, the report says
so in one line with no counts, and the state file says `needs access`.

The report lists what was checked, counts by severity, the three worst
findings with file and line, what to fix first and why, and one plain line
about the monthly service. This script never sends mail and never takes money.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys

import add_customer_from_request as onboarding
import customer_dispatch
import customer_scan
import customer_trial
import report_safety as safety

MAX_INPUT_BYTES = safety.MAX_INPUT_BYTES
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REPORT_FILE = "FIRST-REPORT.md"
SEVERITY_LABEL = {"high": "High", "medium": "Medium", "low": "Low"}
SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}
DAY_1_LINE = re.compile(r"(?m)^-\s*Day 1 findings:.*$")
LAST_REPORT_LINE = re.compile(r"(?m)^-\s*Last monthly report:.*$")
MONTHLY_LINE = (
    "Each month you get a new workflow report with the same checks and a list "
    "of new findings for $19.77 per month."
)


class FirstReportError(RuntimeError):
    """The customer folder or request cannot be used."""


def parse_date_text(value):
    """Return one strict YYYY-MM-DD date or raise ValueError plainly."""
    text = str(value or "").strip()
    if not DATE_RE.fullmatch(text):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError as error:
        raise ValueError("date must be YYYY-MM-DD") from error


def scan_repository(repository, client, date=None):
    """Read and analyze one repository with the same checks as the trial."""
    files, unreadable = client(repository)
    files = [
        item for item in (files or []) if not customer_trial._ignored_path(item.get("path"))
    ]
    unreadable = [
        item
        for item in (unreadable or [])
        if not customer_trial._ignored_path(item.get("path"))
    ]
    return customer_scan.analyze_repository(
        repository, files, unreadable, date=date
    )


def worst_findings(result, limit=3):
    """Return the worst findings, each with its file path and line."""
    rows = []
    for item in result.get("files", []):
        for finding in item.get("findings", []):
            row = dict(finding)
            row["file"] = item.get("path") or ""
            rows.append(row)
    rows.sort(
        key=lambda row: (
            -SEVERITY_ORDER.get(row.get("severity"), 0),
            row.get("file") or "",
            int(row.get("line") or 0),
            row.get("title") or "",
        )
    )
    return rows[:limit]


def _reason(error):
    return safety.reason_text(error, limit=300)


def render_needs_access(repository, reason):
    """One short report when the repository cannot be read. No counts."""
    return (
        "# First report for %s\n\n"
        "Could not read %s: %s. State: needs access.\n"
        % (repository, repository, _reason(reason))
    )


def _why_text(severity):
    if severity == "high":
        return (
            "High findings can let a workflow run different code or use more "
            "access than it needs."
        )
    if severity == "medium":
        return (
            "Medium findings can give a workflow more access than it needs or "
            "leave its state unclear."
        )
    return (
        "Low findings are advice only. They do not put this repository at "
        "risk, so fix them last or leave them."
    )


def _fix_first_text(result, worst):
    if not worst:
        if result["summary"]["findings"] == 0:
            return (
                "Nothing needs a fix first. No problems were found in the "
                "workflow files checked."
            )
        return "Nothing needs a fix first."
    top = worst[0]
    severity = str(top.get("severity") or "").lower()
    return (
        "Fix first: the %s finding in `%s` at line %d (%s). Why: %s "
        "After High findings, fix Medium findings, then Low advice."
        % (
            SEVERITY_LABEL.get(severity, severity.capitalize()),
            safety.safe_text(top.get("file") or "", 200),
            int(top.get("line") or 0),
            safety.safe_text(top.get("title") or "finding", 300),
            _why_text(severity),
        )
    )


def render_report(result):
    """Render a measured first report from one customer_scan result."""
    counts = customer_dispatch.finding_counts(result)
    worst = worst_findings(result)
    lines = [
        "# First report for %s" % result["repository"],
        "",
        "Repository: %s" % result["repository_url"],
        "Date: %s" % result["date"],
        "",
        "## What was checked",
        "",
    ]
    for check in result.get("checks") or []:
        lines.append("- %s" % check)
    lines.extend(
        [
            "",
            "- Workflow files read: %d." % result["summary"].get("files_read", 0),
        ]
    )
    unreadable = result.get("unreadable_files") or []
    if unreadable:
        lines.append(
            "- Workflow files that could not be read: %d. Counts cover only the files that were read."
            % len(unreadable)
        )
        for item in unreadable:
            lines.append(
                "- Could not read `%s`: %s."
                % (
                    safety.safe_text(item.get("path") or "unknown", 200),
                    safety.safe_text(item.get("reason") or "could not be read", 300),
                )
            )
    lines.extend(
        [
            "",
            "## Counts by severity",
            "",
            "- High: %d" % counts["high"],
            "- Medium: %d" % counts["medium"],
            "- Low: %d" % counts["low"],
            "- Total: %d" % counts["findings"],
            "",
            "## The three worst findings",
            "",
        ]
    )
    if not worst:
        lines.append("- None. No findings were found.")
    else:
        for row in worst:
            lines.append(
                "- %s: %s — `%s`, line %d."
                % (
                    SEVERITY_LABEL.get(str(row.get("severity")), str(row.get("severity")).capitalize()),
                    safety.safe_text(row.get("title") or "finding", 300),
                    safety.safe_text(row.get("file") or "", 200),
                    int(row.get("line") or 0),
                )
            )
    lines.extend(
        [
            "",
            "## What to fix first and why",
            "",
            _fix_first_text(result, worst),
            "",
            "## What you get each month",
            "",
            MONTHLY_LINE,
            "",
        ]
    )
    return "\n".join(lines)


def _write_state(folder, state):
    """Write one customer state file atomically inside the folder."""
    if state not in onboarding.STATES:
        raise FirstReportError("unknown customer state: %s" % state)
    path = os.path.join(folder, onboarding.STATE_FILE)
    try:
        safety.write_text_atomic(path, state + "\n", label=path, root=folder)
    except (OSError, ValueError) as error:
        raise FirstReportError(str(error)) from error


def _check_customer_inputs(folder):
    """Refuse missing, symlinked, empty, binary, corrupt or huge README input."""
    folder = os.path.abspath(folder)
    if os.path.islink(folder):
        raise FirstReportError("customer folder is a symlink; refusing to use it: %s" % folder)
    if not os.path.isdir(folder):
        raise FirstReportError("customer folder does not exist: %s" % folder)
    readme_path = os.path.join(folder, "README.md")
    if os.path.islink(readme_path):
        raise FirstReportError("README.md is a symlink; refusing to read it: %s" % readme_path)
    try:
        safety.read_text(readme_path, label=readme_path, allow_empty=False)
    except ValueError as error:
        raise FirstReportError(str(error)) from error
    return folder


def _check_index(index_dir):
    """Refuse a symlinked, corrupt, empty or huge customers index."""
    index_path = os.path.join(index_dir, onboarding.INDEX_FILE)
    if os.path.islink(index_path):
        raise FirstReportError("customers index is a symlink; refusing to use it: %s" % index_path)
    if os.path.exists(index_path):
        try:
            data = safety.read_json(index_path, label=index_path)
        except ValueError as error:
            raise FirstReportError(str(error)) from error
        if not isinstance(data, dict):
            raise FirstReportError("%s must be a JSON object" % index_path)


def _refresh_index_safe(index_dir):
    """Refresh the customer index without following a temp-file symlink."""
    temp = os.path.join(index_dir, onboarding.INDEX_FILE + ".tmp")
    if os.path.islink(temp):
        raise FirstReportError(
            "customers index temp path is a symlink; refusing to write: %s" % temp
        )
    try:
        onboarding.refresh_index(index_dir)
    except (OSError, ValueError, onboarding.RequestError) as error:
        raise FirstReportError(str(error)) from error


def update_readme(folder, date, counts):
    """Record the measured Day 1 findings and report date in the README."""
    path = os.path.join(folder, "README.md")
    try:
        text = safety.read_text(path, label=path, allow_empty=True)
    except ValueError as error:
        raise FirstReportError(str(error)) from error
    replacement_day = "- Day 1 findings: %s" % customer_dispatch.format_findings(counts)
    replacement_last = "- Last monthly report: %s" % date
    if DAY_1_LINE.search(text):
        text = DAY_1_LINE.sub(lambda _m: replacement_day, text, count=1)
    if LAST_REPORT_LINE.search(text):
        text = LAST_REPORT_LINE.sub(lambda _m: replacement_last, text, count=1)
    try:
        safety.write_text_atomic(path, text, label=path, root=folder)
    except (OSError, ValueError) as error:
        raise FirstReportError(str(error)) from error


def run_first_report(folder, client, date=None, customers_dir=None):
    """Scan one customer folder and write its FIRST-REPORT.md and state."""
    folder = _check_customer_inputs(folder)
    repository = onboarding.repository_from_readme(folder)
    try:
        when = parse_date_text(
            date or dt.datetime.now(dt.timezone.utc).date().isoformat()
        )
    except ValueError as error:
        raise FirstReportError(str(error)) from error
    report_path = os.path.join(folder, REPORT_FILE)
    index_dir = customers_dir or os.path.dirname(folder)
    _check_index(index_dir)
    import owner_dues

    if owner_dues.is_skipped_folder(
        index_dir, os.path.basename(folder.rstrip(os.sep)), repository
    ):
        raise FirstReportError(
            "Refused: %s is a demo or own-repo folder and is not billed." % repository
        )

    try:
        result = scan_repository(repository, client, date=when)
    except Exception as error:  # noqa: BLE001 - an unreadable repo is a clear state
        reason = _reason(error)
        try:
            safety.write_text_atomic(
                report_path,
                render_needs_access(repository, reason),
                label=report_path,
                root=folder,
            )
        except (OSError, ValueError) as write_error:
            raise FirstReportError(str(write_error)) from write_error
        _write_state(folder, onboarding.NEEDS_ACCESS)
        _refresh_index_safe(index_dir)
        return {
            "repository": repository,
            "folder": folder,
            "state": onboarding.NEEDS_ACCESS,
            "report_path": report_path,
            "result": None,
            "reason": reason,
        }

    counts = customer_dispatch.finding_counts(result)
    try:
        safety.write_text_atomic(
            report_path,
            render_report(result),
            label=report_path,
            root=folder,
        )
    except (OSError, ValueError) as error:
        raise FirstReportError(str(error)) from error
    _write_state(folder, onboarding.READY)
    update_readme(folder, when, counts)
    _refresh_index_safe(index_dir)
    return {
        "repository": repository,
        "folder": folder,
        "state": onboarding.READY,
        "report_path": report_path,
        "result": result,
        "counts": counts,
    }


def _write_github_output(outcome):
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key in ("folder", "repository", "state", "report_path"):
            value = str(outcome.get(key) or "").replace("\n", " ")
            handle.write("%s=%s\n" % (key, value))


def main(argv=None, client=None, date=None):
    parser = safety.PlainArgumentParser(
        description="Write the measured first report for one customer folder."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default="",
        help="customer folder, for example customers/owner-repo",
    )
    parser.add_argument(
        "--repository",
        default="",
        help="repository address; resolves to its customer folder",
    )
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="report date as YYYY-MM-DD (default: today in UTC)",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1
    if args.folder and args.repository:
        print("Error: give one customer folder or one repository, not both.", file=sys.stderr)
        return 1
    try:
        when = parse_date_text(
            date or args.date or dt.datetime.now(dt.timezone.utc).date().isoformat()
        )
        if args.repository:
            repository = onboarding.clean_repository_address(args.repository)
            folder = onboarding.customer_folder(args.customers_dir, repository)
        elif args.folder:
            folder = args.folder
        else:
            raise FirstReportError("give one customer folder or --repository")
    except (ValueError, onboarding.RequestError, FirstReportError) as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1

    if client is None:
        client = customer_trial.make_client()
    try:
        outcome = run_first_report(
            folder,
            client,
            date=when,
            customers_dir=args.customers_dir if args.repository else None,
        )
    except (OSError, ValueError, onboarding.RequestError, FirstReportError) as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1

    if outcome["result"] is None:
        print(
            "Repository: %s. State: %s. Report: %s"
            % (outcome["repository"], outcome["state"], outcome["report_path"])
        )
        print("Could not read %s: %s" % (outcome["repository"], outcome["reason"]))
    else:
        counts = outcome["counts"]
        print(
            "Repository: %s. Findings: %d (High %d, Medium %d, Low %d). Worst level: %s. State: %s. Report: %s"
            % (
                outcome["repository"],
                counts["findings"],
                counts["high"],
                counts["medium"],
                counts["low"],
                customer_dispatch.worst_level(outcome["result"]),
                outcome["state"],
                outcome["report_path"],
            )
        )
    _write_github_output(outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
