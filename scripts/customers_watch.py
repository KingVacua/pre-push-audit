#!/usr/bin/env python3
"""Write a monthly report for every active customer folder.

Usage:
    python3 scripts/customers_watch.py --customers-dir customers
    python3 scripts/customers_watch.py --customers-dir customers --date 2026-12-01

The script reads every real customer folder through `customer_status.py`,
skips the made-up `EXAMPLE-` folder, scans the customer repository with
`customer_scan.py`, and writes `customers/<owner>-<repo>/reports/<YYYY-MM>.md`,
a matching `.json` file with the scan data, and a ready-to-send
`<YYYY-MM>-mail.txt` body next to the report.

Each report compares the findings with the previous monthly report: findings
fixed, findings still open, findings new, the worst finding, one plain line
for the customer, and a Payment line that says `$19.77 due for <month>` from
`MONTHLY_PRICE`, or `paid` when the ledger shows that month paid. A cancelled
month gets no new report. The mail body next to the report says `Status: ready
to send. Not sent.` in its header and has a subject, the month, the payment
line, the report attached line and the cancel line from the runbook. The
due line carries the PayPal and Cash App links from `PAYMENT_LINKS`. It has
no internal names, paths, workflow names or tokens and no card data. The
script writes only under
`customers/<owner>-<repo>/reports/`. It never sends mail and never takes
payment.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import sys

import customer_cancel
import customer_dispatch
import customer_scan
import customer_status
import customer_trial

MONTHLY_PRICE = "$19.77 a month"
PAYMENT_LINKS = (
    "PayPal: https://paypal.me/VacuaInterval/19.77USD\n"
    "Cash App: https://cash.app/$JermontPowell6/19.77"
)
READY_TO_SEND_LINE = "Status: ready to send. Not sent."
REPORT_ATTACHED_LINE = "The report is attached."
CANCEL_LINE = "To cancel, reply to this email before the 1st of next month."
MAIL_FORBIDDEN_TERMS = (
    "customers/",
    ".github",
    "workflows/",
    "scripts/",
    "GH_TOKEN",
    "github.com",
    "KingVacua",
    "pre-push-audit",
    "ghp_",
    "github_pat_",
)
REPORT_MONTH = re.compile(r"^(\d{4}-\d{2})\.(?:json|md)$")
BULLET = re.compile(
    r"^- (High|Medium|Low): (.*?) — `([^`]+)`, line (\d+)\.\s*(.*)$"
)
SEVERITY_LABEL = {"high": "High", "medium": "Medium", "low": "Low"}
SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}


def _one_line(value):
    return " ".join(str(value or "").split())


def _short(value, limit=300):
    text = _one_line(value)
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _reason(error):
    text = _short(error)
    return text or type(error).__name__


def scan_repository(repository, client, date=None):
    """Read and analyze one repository with the customer scan checks."""
    files, unreadable = client(repository)
    files = [
        item
        for item in (files or [])
        if not customer_trial._ignored_path(item.get("path"))
    ]
    unreadable = [
        item
        for item in (unreadable or [])
        if not customer_trial._ignored_path(item.get("path"))
    ]
    return customer_scan.analyze_repository(
        repository, files, unreadable, date=date
    )


def flatten_findings(result):
    """Return every finding as one row with its workflow file path."""
    rows = []
    for item in result.get("files") or []:
        path = str(item.get("path") or "")
        for finding in item.get("findings") or []:
            rows.append(
                {
                    "file": path,
                    "line": int(finding.get("line") or 0),
                    "severity": str(finding.get("severity") or "").lower(),
                    "title": str(finding.get("title") or "finding"),
                    "detail": str(finding.get("detail") or ""),
                    "fix": str(finding.get("fix") or ""),
                }
            )
    return sort_findings(rows)


def sort_findings(rows):
    """Worst findings first, with file and line as a stable tie breaker."""
    return sorted(
        rows,
        key=lambda row: (
            -SEVERITY_ORDER.get(str(row.get("severity") or "").lower(), 0),
            str(row.get("file") or ""),
            int(row.get("line") or 0),
            str(row.get("title") or ""),
            str(row.get("detail") or ""),
        ),
    )


def finding_key(row):
    """The stable part of a finding used to compare two monthly reports."""
    return (
        str(row.get("file") or ""),
        str(row.get("severity") or "").lower(),
        str(row.get("title") or ""),
    )


def compare_findings(previous, current):
    """Split current findings into fixed, still open and new."""
    previous = list(previous or [])
    current = list(current or [])
    previous_count = collections.Counter(finding_key(row) for row in previous)
    current_count = collections.Counter(finding_key(row) for row in current)
    fixed_count = previous_count - current_count
    open_count = previous_count & current_count
    new_count = current_count - previous_count

    def pick(rows, counts):
        remaining = collections.Counter(counts)
        chosen = []
        for row in sort_findings(rows):
            key = finding_key(row)
            if remaining[key] > 0:
                chosen.append(row)
                remaining[key] -= 1
        return chosen

    fixed = pick(previous, fixed_count)
    still_open = pick(current, open_count)
    new = pick(current, new_count)
    return {"fixed": fixed, "still_open": still_open, "new": new}


def _normalize_row(row):
    if not isinstance(row, dict):
        return None
    value = {
        "file": str(row.get("file") or row.get("path") or ""),
        "line": int(row.get("line") or 0),
        "severity": str(row.get("severity") or "").lower(),
        "title": str(row.get("title") or "finding"),
        "detail": str(row.get("detail") or ""),
        "fix": str(row.get("fix") or ""),
    }
    if not value["file"] or not value["title"]:
        return None
    return value


def parse_markdown_findings(text):
    """Read current findings from an older monthly report without JSON data."""
    rows = []
    in_current = False
    saw_section = False
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if line.startswith("## "):
            heading = line[3:].strip().lower()
            in_current = (
                "still open" in heading
                or "findings new" in heading
                or heading == "new"
            )
            if in_current:
                saw_section = True
            continue
        if saw_section and not in_current:
            continue
        match = BULLET.match(line)
        if not match:
            continue
        label, title, path, number, rest = match.groups()
        detail = rest
        if "**What to do:**" in detail:
            detail = detail.split("**What to do:**", 1)[0].strip()
        rows.append(
            {
                "file": path.strip(),
                "line": int(number),
                "severity": label.lower(),
                "title": title.strip(),
                "detail": detail.strip(),
                "fix": "",
            }
        )
    return sort_findings(rows)


def load_previous_findings(folder, month):
    """Return (previous month, findings) for the latest older monthly report."""
    reports_dir = os.path.join(folder, "reports")
    if not os.path.isdir(reports_dir):
        return None, []
    months = []
    for name in os.listdir(reports_dir):
        match = REPORT_MONTH.match(name)
        if match and match.group(1) < month:
            months.append(match.group(1))
    if not months:
        return None, []
    previous_month = max(months)
    json_path = os.path.join(reports_dir, previous_month + ".json")
    markdown_path = os.path.join(reports_dir, previous_month + ".md")
    json_exists = os.path.isfile(json_path)
    markdown_exists = os.path.isfile(markdown_path)
    if not json_exists and not markdown_exists:
        raise ValueError(
            "previous report for %s is missing" % previous_month
        )
    findings = None
    if json_exists:
        try:
            with open(json_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            raise ValueError(
                "previous report JSON for %s is malformed: %s"
                % (previous_month, _reason(error))
            ) from error
        raw = data.get("findings") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            raise ValueError(
                "previous report JSON for %s has no findings list"
                % previous_month
            )
        rows = [row for row in (_normalize_row(item) for item in raw) if row]
        findings = sort_findings(rows)
    if markdown_exists:
        try:
            with open(markdown_path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            raise ValueError(
                "previous report Markdown for %s cannot be read: %s"
                % (previous_month, _reason(error))
            ) from error
        if not text.strip():
            raise ValueError(
                "previous report Markdown for %s is empty" % previous_month
            )
        if not text.lstrip().startswith("# Monthly report for "):
            raise ValueError(
                "previous report Markdown for %s is malformed" % previous_month
            )
        if findings is None:
            findings = parse_markdown_findings(text)
    return previous_month, findings if findings is not None else []


def _finding_bullet(row):
    severity = SEVERITY_LABEL.get(
        str(row.get("severity") or "").lower(),
        str(row.get("severity") or "").capitalize(),
    )
    line = "- %s: %s — `%s`, line %d." % (
        severity,
        _one_line(row.get("title") or "finding"),
        _one_line(row.get("file") or ""),
        int(row.get("line") or 0),
    )
    detail = _one_line(row.get("detail"))
    if detail:
        line += " %s" % detail
    fix = _one_line(row.get("fix"))
    if fix:
        line += " **What to do:** %s" % fix
    return line


def worst_text(row):
    if not row:
        return "none"
    severity = SEVERITY_LABEL.get(
        str(row.get("severity") or "").lower(),
        str(row.get("severity") or "").capitalize(),
    )
    return "%s — %s in `%s`, line %d" % (
        severity,
        _one_line(row.get("title") or "finding"),
        _one_line(row.get("file") or ""),
        int(row.get("line") or 0),
    )


def due_amount():
    """The dollar amount due each month, taken from `MONTHLY_PRICE`."""
    return MONTHLY_PRICE.split()[0]


def due_line(month):
    """One plain payment due line for a month, without the payment links."""
    return "Payment: %s due for %s." % (due_amount(), month)


def payment_line(month, paid=False):
    """One plain payment line for a monthly report with the payment links."""
    if paid:
        return "Payment: paid for %s." % month
    return "%s\n%s" % (due_line(month), PAYMENT_LINKS)


def mail_subject(month):
    """Short plain-text subject for the monthly report mail body."""
    return "Your monthly report for %s" % month


def mail_problems(month, text):
    """Return plain reasons a ready-to-send mail body is not usable."""
    text = str(text or "")
    lines = text.splitlines()
    problems = []
    if not lines or lines[0] != READY_TO_SEND_LINE:
        problems.append("is missing the ready-to-send header")
    if ("Subject: %s" % mail_subject(month)) not in lines:
        problems.append("is missing the subject for %s" % month)
    due_lines = (payment_line(month), payment_line(month, paid=True))
    if not any(line in text for line in due_lines):
        problems.append("does not hold the due line `%s`" % due_line(month))
    if REPORT_ATTACHED_LINE not in text:
        problems.append("is missing the report attached line")
    if CANCEL_LINE not in text:
        problems.append("is missing the cancel line")
    lowered = text.lower()
    for term in MAIL_FORBIDDEN_TERMS:
        if term.lower() in lowered:
            problems.append("has internal term `%s`" % term)
    return problems


def customer_line(repository, month, counts, comparison, worst, has_previous):
    """One plain line for the customer."""
    parts = [
        "%s for %s: %d %s (%d High, %d Medium, %d Low)."
        % (
            repository,
            month,
            counts["findings"],
            "finding" if counts["findings"] == 1 else "findings",
            counts["high"],
            counts["medium"],
            counts["low"],
        )
    ]
    if not has_previous:
        parts.append("This is the first monthly report; there is no previous monthly report to compare with.")
    parts.extend(
        [
            "Findings fixed: %d." % len(comparison["fixed"]),
            "Findings still open: %d." % len(comparison["still_open"]),
            "Findings new: %d." % len(comparison["new"]),
            "Worst finding: %s." % worst_text(worst),
        ]
    )
    return " ".join(parts)


def build_report(result, month, previous_month, comparison, paid=False):
    """Build the report data shared by the Markdown and JSON files."""
    current = flatten_findings(result)
    counts = customer_dispatch.finding_counts(result)
    worst = current[0] if current else None
    has_previous = previous_month is not None
    line = customer_line(
        result["repository"], month, counts, comparison, worst, has_previous
    )
    return {
        "schema_version": 1,
        "repository": result["repository"],
        "repository_url": result.get("repository_url") or "",
        "month": month,
        "date": result.get("date") or "",
        "previous_month": previous_month,
        "summary": {
            "files_read": result.get("summary", {}).get("files_read", 0),
            "findings": counts["findings"],
            "high": counts["high"],
            "medium": counts["medium"],
            "low": counts["low"],
            "fixed": len(comparison["fixed"]),
            "still_open": len(comparison["still_open"]),
            "new": len(comparison["new"]),
            "worst_level": result.get("summary", {}).get("worst_level", "none"),
        },
        "worst_finding": worst,
        "customer_line": line,
        "payment_line": payment_line(month, paid=paid),
        "findings": current,
        "fixed": comparison["fixed"],
        "still_open": comparison["still_open"],
        "new": comparison["new"],
        "scan": result,
    }


def render_markdown(report):
    """Render one monthly report as plain Markdown."""
    lines = [
        "# Monthly report for %s - %s" % (report["repository"], report["month"]),
        "",
        "Repository: %s" % report["repository_url"],
        "Month: %s" % report["month"],
        "Date: %s" % report["date"],
        "Previous report: %s"
        % (report["previous_month"] or "none (first monthly report)"),
        report.get("payment_line") or payment_line(report["month"]),
        "",
        "## One plain line for the customer",
        "",
        report["customer_line"],
        "",
        "## This month",
        "",
        "- Workflow files read: %d" % report["summary"]["files_read"],
        "- Findings: %d (High %d, Medium %d, Low %d)"
        % (
            report["summary"]["findings"],
            report["summary"]["high"],
            report["summary"]["medium"],
            report["summary"]["low"],
        ),
        "- Findings fixed: %d" % report["summary"]["fixed"],
        "- Findings still open: %d" % report["summary"]["still_open"],
        "- Findings new: %d" % report["summary"]["new"],
        "- Worst finding: %s" % worst_text(report.get("worst_finding")),
    ]
    unreadable = report.get("scan", {}).get("unreadable_files") or []
    if unreadable:
        lines.append(
            "- Workflow files that could not be read: %d. Counts cover only the files that were read."
            % len(unreadable)
        )
        for item in unreadable:
            lines.append(
                "- Could not read `%s`: %s."
                % (item.get("path") or "unknown", item.get("reason") or "could not be read")
            )
    lines.extend(["", "## Findings fixed", ""])
    if report["fixed"]:
        for row in report["fixed"]:
            lines.append(_finding_bullet(row))
    else:
        lines.append("- None.")
    lines.extend(["", "## Findings still open", ""])
    if report["still_open"]:
        for row in report["still_open"]:
            lines.append(_finding_bullet(row))
    else:
        lines.append("- None.")
    lines.extend(["", "## Findings new", ""])
    if report["new"]:
        for row in report["new"]:
            lines.append(_finding_bullet(row))
    else:
        lines.append("- None.")
    lines.extend(["", "## Worst finding", ""])
    if report.get("worst_finding"):
        lines.append(_finding_bullet(report["worst_finding"]))
    else:
        lines.append("- None. No findings were found.")
    lines.extend(["", "## What was checked", ""])
    for check in report.get("scan", {}).get("checks") or []:
        lines.append("- %s" % check)
    lines.extend(["", "## Files read", ""])
    files = report.get("scan", {}).get("files") or []
    if files:
        for item in files:
            lines.append("- `%s`" % item.get("path", ""))
    else:
        lines.append("- None.")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_mail(report):
    """Render one short ready-to-send mail body for a monthly report."""
    month = report["month"]
    line = report.get("payment_line") or payment_line(month)
    return (
        "%s\n"
        "Subject: %s\n\n"
        "Hello,\n\n"
        "Your monthly report for %s is ready. %s\n\n"
        "%s\n\n"
        "%s\n\n"
        "Thank you.\n"
    ) % (
        READY_TO_SEND_LINE,
        mail_subject(month),
        month,
        REPORT_ATTACHED_LINE,
        line,
        CANCEL_LINE,
    )


def watch_customer(record, customers_dir, client, date, paid=False):
    """Scan one customer and write its monthly report."""
    repository = customer_dispatch.repo_from_record(record)
    folder = os.path.join(customers_dir, record["folder"])
    month = date[:7]
    result = scan_repository(repository, client, date=date)
    previous_month, previous_findings = load_previous_findings(folder, month)
    current_findings = flatten_findings(result)
    comparison = compare_findings(previous_findings, current_findings)
    report = build_report(result, month, previous_month, comparison, paid=paid)

    reports_dir = os.path.join(folder, "reports")
    if os.path.islink(reports_dir):
        raise ValueError("reports folder is a symlink: %s" % reports_dir)
    os.makedirs(reports_dir, exist_ok=True)
    markdown_path = os.path.join(reports_dir, month + ".md")
    json_path = os.path.join(reports_dir, month + ".json")
    mail_path = os.path.join(reports_dir, month + "-mail.txt")
    for target in (markdown_path, json_path, mail_path):
        if os.path.islink(target):
            raise ValueError("report file is a symlink: %s" % target)
    with open(markdown_path, "w", encoding="utf-8") as handle:
        handle.write(render_markdown(report))
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")
    with open(mail_path, "w", encoding="utf-8") as handle:
        handle.write(render_mail(report))

    return {
        "folder": record["folder"],
        "repository": repository,
        "month": month,
        "report": report,
        "markdown_path": markdown_path,
        "json_path": json_path,
        "mail_path": mail_path,
        "line": "Repository: %s. Month: %s. Findings: %d (High %d, Medium %d, Low %d). "
        "Findings fixed: %d. Findings still open: %d. Findings new: %d. "
        "Worst level: %s. Report: %s"
        % (
            repository,
            month,
            report["summary"]["findings"],
            report["summary"]["high"],
            report["summary"]["medium"],
            report["summary"]["low"],
            report["summary"]["fixed"],
            report["summary"]["still_open"],
            report["summary"]["new"],
            customer_dispatch.worst_level(result),
            markdown_path,
        ),
    }


def watch_customers(customers_dir, client, date=None):
    """Write one monthly report for every real customer folder."""
    when = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    when = dt.date.fromisoformat(when).isoformat()
    if not os.path.isdir(customers_dir):
        return {
            "lines": [],
            "outcomes": [],
            "errors": [
                {
                    "folder": customers_dir,
                    "message": "customer folder does not exist or is not a directory",
                }
            ],
            "failed": True,
        }
    try:
        records, errors = customer_status.load_customers(customers_dir)
    except OSError as error:
        return {
            "lines": [],
            "outcomes": [],
            "errors": [
                {
                    "folder": customers_dir,
                    "message": "cannot read customer folder: %s" % _reason(error),
                }
            ],
            "failed": True,
        }
    import owner_dues
    import payment_ledger

    skipped = set(owner_dues.skipped_folders(customers_dir))
    errors = [
        error for error in errors if error.get("folder") not in skipped
    ]
    customers = [
        record["folder"] for record in records if record["folder"] not in skipped
    ]

    cancels, cancel_findings = customer_cancel.scan_cancels(
        customers_dir, customers
    )
    ledgers, ledger_findings = payment_ledger.scan_ledgers(
        customers_dir, customers
    )
    errors = list(errors)
    bad_folders = set()
    for finding in list(ledger_findings) + list(cancel_findings):
        errors.append({"folder": "", "message": finding})
        for folder in customers:
            if "customers/%s/" % folder in finding:
                bad_folders.add(folder)
                break
    lines = []
    outcomes = []
    failed = False
    for record in records:
        if record["folder"] in skipped:
            continue
        folder = record["folder"]
        if folder in bad_folders:
            continue
        if customer_cancel.is_cancelled(cancels, folder, when[:7]):
            stop_month = (cancels.get(folder) or {}).get("month") or ""
            lines.append(
                "%s: cancelled from %s. No report written for %s."
                % (folder, stop_month, when[:7])
            )
            continue
        paid = when[:7] in (ledgers.get(folder) or {})
        try:
            outcome = watch_customer(
                record, customers_dir, client, when, paid=paid
            )
        except Exception as error:  # noqa: BLE001 - one bad repository must not stop the rest
            lines.append(
                "%s: could not write the monthly report for %s: %s. No report written for %s."
                % (record["folder"], record.get("repository") or "unknown", _reason(error), when[:7])
            )
            failed = True
            continue
        outcomes.append(outcome)
        lines.append(outcome["line"])
    return {
        "lines": lines,
        "outcomes": outcomes,
        "errors": errors,
        "failed": failed,
    }


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(_one_line(message))


def main(argv=None, client=None, date=None):
    parser = _ArgumentParser(
        description="Write a monthly report for every active customer folder."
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
        print("Error: %s" % _short(error), file=sys.stderr)
        return 2

    try:
        when = date or args.date or dt.datetime.now(dt.timezone.utc).date().isoformat()
        when = dt.date.fromisoformat(when).isoformat()
    except ValueError:
        print(
            "Error: date must be YYYY-MM-DD: %s"
            % _short(args.date or date or when),
            file=sys.stderr,
        )
        return 2

    if client is None:
        client = customer_trial.make_client()

    outcome = watch_customers(args.customers_dir, client, date=when)
    for line in outcome["lines"]:
        print(line)
    for error in outcome["errors"]:
        if isinstance(error, dict):
            folder = _one_line(error.get("folder"))
            message = _one_line(error.get("message"))
            text = (
                "%s: %s" % (folder, message)
                if folder and folder not in message
                else (message or folder)
            )
        else:
            text = _one_line(error)
        print("Error: %s" % _short(text), file=sys.stderr)
    return 1 if outcome["failed"] or outcome["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
