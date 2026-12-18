#!/usr/bin/env python3
"""Check the monthly money cycle and open one issue for any gap.

Usage:
    python3 scripts/check_money_cycle.py --customers-dir customers --repo KingVacua/pre-push-audit
    python3 scripts/check_money_cycle.py --customers-dir customers --repo KingVacua/pre-push-audit --month 2026-12
    python3 scripts/check_money_cycle.py --customers-dir customers --repo KingVacua/pre-push-audit --dry-run

The script lists every real customer folder under `--customers-dir`, using the
same skip rules as `owner_dues.py`: dotfiles and the made-up `EXAMPLE-` folder
are skipped. For the month it checks:

1. `customers/<folder>/reports/<YYYY-MM>.md` exists and is not empty;
2. `customers/<folder>/reports/<YYYY-MM>.json` exists, is not empty and is
   valid JSON;
3. `customers/<folder>/reports/<YYYY-MM>-mail.txt` exists and is not empty,
   and holds the ready-to-send header, the subject for the month, the due or
   paid payment line, the report attached line, the cancel line and no internal
   names, paths, workflow names or tokens;
4. an owner dues issue for the month exists, open or closed, found through the
   GitHub issues API by the `owner-dues:<month>` marker, is assigned to
   KingVacua, has the expected title built from `MONTHLY_PRICE`, and lists
   every real customer folder in its body.

Any gap is reported in one issue titled `Money cycle gap for <YYYY-MM>` with
the marker `money-watchdog:<month>`, assigned to KingVacua, and one line per
gap. If that marker issue already exists and is open, the script opens no
second issue. When the gap list changes, it updates the issue body and adds one
short comment. When the gaps are the same, it does nothing. When the month has
no gaps and the marker issue is open, it adds one short comment naming what was
fixed and closes the issue. A closed marker issue is not reopened or commented
on. When there are no gaps and no issue, it opens nothing. The script sends no
mail, takes no money, and writes no repository files.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import customer_cancel
import owner_dues
import payment_ledger
from customers_watch import MONTHLY_PRICE, mail_problems

API = "https://api.github.com"
DEFAULT_OWNER = "KingVacua"
DEFAULT_REPO = "KingVacua/pre-push-audit"
MONTH = re.compile(r"^(?!0000)\d{4}-(?:0[1-9]|1[0-2])$")
MARKER = "money-watchdog:%s"
SUMMARY_MARKER = "money-summary:%s"
TITLE = "Money cycle gap for %s"
REPOSITORY_LINE = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?Repository\s*:\s*(\S+)"
)
ARREARS_LINE = re.compile(
    r"^-\s+`(?:customers/)?([A-Za-z0-9._-]+)/?`:\s+owes for earlier months\s+"
    r"(none|\d{4}-(?:0[1-9]|1[0-2])(?:,\s*\d{4}-(?:0[1-9]|1[0-2]))*);"
    r"\s+total owed\s+(\$[0-9]+\.[0-9]{2})\.\s*$"
)
ARREARS_TOTAL_LINE = re.compile(
    r"^Total owed from earlier months by everyone:\s*(\$[0-9]+\.[0-9]{2})\.\s*$"
)


class ApiError(Exception):
    """One short plain error from the GitHub API."""


def _one_line(value):
    return " ".join(str(value or "").split())


def _reason(error):
    text = _one_line(error)
    return text or type(error).__name__


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def parse_month(value):
    """Return a checked `YYYY-MM` month."""
    text = str(value or "").strip()
    if not MONTH.match(text):
        raise ValueError("month must be YYYY-MM: %s" % value)
    return text


def current_month():
    """The current month in UTC as YYYY-MM."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")


def issue_title(month):
    """The plain issue title for one month."""
    return TITLE % month


def issue_marker(month):
    """The hidden marker for the money watchdog issue of one month."""
    return MARKER % month


def non_empty_file(path):
    """True when the file exists and is not empty."""
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def repository_from_readme(folder_path):
    """Return the repository name from a customer README, or an empty string."""
    path = os.path.join(folder_path, "README.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return ""
    match = REPOSITORY_LINE.search(text)
    if not match:
        return ""
    value = match.group(1).strip().rstrip("/")
    for prefix in ("https://github.com/", "http://github.com/"):
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    if value.endswith(".git"):
        value = value[:-4]
    return value


def customer_repository(customers_dir, folder):
    """Return the customer repository name for one customer folder."""
    repository = repository_from_readme(os.path.join(customers_dir, folder))
    if repository:
        return repository
    if "-" in folder:
        owner, name = folder.split("-", 1)
        return "%s/%s" % (owner, name)
    return folder


def issue_assigned_to(issue, owner):
    """True when the issue has the given owner in its assignees."""
    names = []
    for item in issue.get("assignees") or []:
        if isinstance(item, dict):
            login = item.get("login")
        else:
            login = item
        if login:
            names.append(str(login))
    assignee = issue.get("assignee")
    if isinstance(assignee, dict) and assignee.get("login"):
        names.append(str(assignee["login"]))
    wanted = str(owner or "").casefold()
    return any(name.casefold() == wanted for name in names)


def body_names_folder(body, folder):
    """True when the issue body names one customer folder."""
    text = str(body or "")
    if "customers/%s/" % folder in text:
        return True
    pattern = r"(?<![A-Za-z0-9._-])%s(?![A-Za-z0-9._-])" % re.escape(folder)
    return re.search(pattern, text) is not None


def cancel_issue_gaps(
    month, issues=None, dues_issue=None, summary_issue=None, cancels=None
):
    """Return gaps when a cancelled customer still appears for its stop month or later."""
    gaps = []
    if not cancels:
        return gaps
    month = parse_month(month)
    for folder in sorted(cancels):
        stop_month = str((cancels.get(folder) or {}).get("month") or "")
        if not stop_month or month < stop_month:
            continue
        if dues_issue is None and issues is not None:
            dues_issue = find_marker_issue(issues, owner_dues.MARKER % month)
        if summary_issue is None and issues is not None:
            summary_issue = find_marker_issue(issues, SUMMARY_MARKER % month)
        if isinstance(dues_issue, dict):
            body = str(dues_issue.get("body") or "")
            if body_names_folder(body, folder):
                gaps.append(
                    "Cancelled customer customers/%s/ is still listed as a customer "
                    "in the owner dues issue for %s (stop month %s)."
                    % (folder, month, stop_month)
                )
            for raw in body.splitlines():
                match = ARREARS_LINE.match(raw.strip())
                if match and match.group(1) == folder and match.group(2) != "none":
                    gaps.append(
                        "Cancelled customer %s is still listed as owing in the "
                        "owner dues issue for %s (stop month %s)."
                        % (folder, month, stop_month)
                    )
        if isinstance(summary_issue, dict):
            body = str(summary_issue.get("body") or "")
            for raw in body.splitlines():
                match = ARREARS_LINE.match(raw.strip())
                if match and match.group(1) == folder and match.group(2) != "none":
                    gaps.append(
                        "Cancelled customer %s is still listed as owing in the "
                        "money summary issue for %s (stop month %s)."
                        % (folder, month, stop_month)
                    )
            pattern = (
                r"(?m)^-\s+`?%s`?:\s+(?:paid|unpaid)\s+for\s+%s\b"
                % (re.escape(folder), re.escape(month))
            )
            if re.search(pattern, body):
                gaps.append(
                    "Cancelled customer %s is still listed in the money summary "
                    "issue for %s (stop month %s)."
                    % (folder, month, stop_month)
                )
            customer_pattern = r"(?m)^-\s+`?%s`?:\s+report\s+" % re.escape(folder)
            if re.search(customer_pattern, body):
                gaps.append(
                    "Cancelled customer %s is still listed in the money summary "
                    "issue for %s (stop month %s)."
                    % (folder, month, stop_month)
                )
    unique = []
    seen = set()
    for gap in gaps:
        if gap not in seen:
            seen.add(gap)
            unique.append(gap)
    return unique


def find_marker_issue(issues, marker):
    """Return the first issue whose body holds the marker, or None."""
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if owner_dues.body_has_marker(issue.get("body"), marker):
            return issue
    return None


def body_gaps(body):
    """Return the bullet gap lines stored in a money watchdog issue body."""
    gaps = []
    for raw in str(body or "").splitlines():
        line = raw.strip()
        if line.startswith("- "):
            gaps.append(line[2:].strip())
    return gaps


def list_issues(client, repo):
    """Return all issues in a repository, without pull requests."""
    issues = []
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/issues?%s"
            % (
                repo,
                query(
                    {
                        "direction": "desc",
                        "page": page,
                        "per_page": 100,
                        "sort": "created",
                        "state": "all",
                    }
                ),
            )
        )
        if not isinstance(data, list):
            raise ApiError("the issues response for %s is not a list" % repo)
        issues.extend(
            item
            for item in data
            if isinstance(item, dict) and "pull_request" not in item
        )
        if len(data) < 100:
            break
        page += 1
    return issues


def customer_checks(customers_dir, month, folder):
    """Return the gap lines for one customer, split by report, JSON and mail."""
    reports = "customers/%s/reports" % folder
    checks = {"report": [], "json": [], "mail": []}
    report_path = os.path.join(customers_dir, folder, "reports", month + ".md")
    if not non_empty_file(report_path):
        checks["report"].append(
            "Report missing or empty: %s/%s.md." % (reports, month)
        )
    json_path = os.path.join(customers_dir, folder, "reports", month + ".json")
    if not non_empty_file(json_path):
        checks["json"].append(
            "Report JSON missing or empty: %s/%s.json." % (reports, month)
        )
    else:
        try:
            with open(json_path, encoding="utf-8") as handle:
                json.load(handle)
        except OSError as error:
            checks["json"].append(
                "Report JSON cannot be read: %s/%s.json: %s."
                % (reports, month, _reason(error))
            )
        except ValueError as error:
            checks["json"].append(
                "Report JSON corrupt: %s/%s.json: %s."
                % (reports, month, _reason(error))
            )
    mail_path = os.path.join(
        customers_dir, folder, "reports", month + "-mail.txt"
    )
    if not non_empty_file(mail_path):
        checks["mail"].append(
            "Mail body missing or empty: %s/%s-mail.txt." % (reports, month)
        )
        return checks
    try:
        with open(mail_path, encoding="utf-8") as handle:
            mail_text = handle.read()
    except OSError:
        checks["mail"].append(
            "Mail body cannot be read: %s/%s-mail.txt." % (reports, month)
        )
        return checks
    for problem in mail_problems(month, mail_text):
        checks["mail"].append(
            "Mail body %s: %s/%s-mail.txt." % (problem, reports, month)
        )
    return checks


def customer_gaps(customers_dir, month, folder):
    """Return one plain line per report, JSON or mail gap for one customer."""
    checks = customer_checks(customers_dir, month, folder)
    return checks["report"] + checks["json"] + checks["mail"]


def arrears_issue_gaps(
    label,
    body,
    month,
    customers_dir,
    customers,
    scanned=None,
    cancels=None,
):
    """Check every arrears line and total in one issue body."""
    month = parse_month(month)
    if scanned is None:
        records, _findings = payment_ledger.scan_ledgers(
            customers_dir, customers
        )
    else:
        records, _findings = scanned
    if cancels is None:
        cancels, _cancel_findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=records
        )
    state = payment_ledger.arrears_state(
        customers_dir, month, customers, scanned=(records, []), cancels=cancels
    )
    known = set(customers) | set(cancels)
    start_months = {
        row["folder"]: row.get("start_month") for row in state["customers"]
    }
    price = owner_dues.monthly_amount()
    price_text = owner_dues.format_amount(price)
    gaps = []
    for raw in str(body or "").splitlines():
        line = raw.strip()
        match = ARREARS_LINE.match(line)
        if match:
            folder = match.group(1)
            months_text = match.group(2)
            actual_total = match.group(3)
            if folder not in known:
                gaps.append(
                    "%s arrears line names unknown customer %s."
                    % (label, folder)
                )
                continue
            months = (
                []
                if months_text == "none"
                else [part.strip() for part in months_text.split(",")]
            )
            if len(months) != len(set(months)):
                gaps.append(
                    "%s arrears line for %s names a month more than once."
                    % (label, folder)
                )
            for named in months:
                if named >= month:
                    gaps.append(
                        "%s arrears line for %s names month %s, which is not "
                        "before %s." % (label, folder, named, month)
                    )
                start_month = start_months.get(folder)
                if start_month and named < start_month:
                    gaps.append(
                        "%s arrears line for %s names month %s before the "
                        "customer start month %s."
                        % (label, folder, named, start_month)
                    )
                report_path = os.path.join(
                    customers_dir, folder, "reports", named + ".md"
                )
                if not non_empty_file(report_path):
                    gaps.append(
                        "%s arrears line for %s names month %s with no "
                        "customer report: customers/%s/reports/%s.md."
                        % (label, folder, named, folder, named)
                    )
                if named in (records.get(folder) or {}):
                    gaps.append(
                        "%s arrears line for %s names month %s but a ledger "
                        "record exists: customers/%s/payments/%s.json."
                        % (label, folder, named, folder, named)
                    )
            expected_total = owner_dues.format_amount(price * len(months))
            if actual_total != expected_total:
                gaps.append(
                    "%s arrears line for %s has wrong total owed: expected "
                    "%s for %d %s at %s, got %s."
                    % (
                        label,
                        folder,
                        expected_total,
                        len(months),
                        "month" if len(months) == 1 else "months",
                        price_text,
                        actual_total,
                    )
                )
            continue
        match = ARREARS_TOTAL_LINE.match(line)
        if match:
            actual_total = match.group(1)
            expected_total = state["total_text"]
            if actual_total != expected_total:
                gaps.append(
                    "%s has wrong arrears total owed by everyone: expected "
                    "%s for %d unpaid %s at %s, got %s."
                    % (
                        label,
                        expected_total,
                        state["total_months"],
                        "month" if state["total_months"] == 1 else "months",
                        price_text,
                        actual_total,
                    )
                )
    return gaps


def dues_gaps(
    month,
    customers,
    dues_issue_present,
    dues_issue=None,
    check_summary=True,
    customers_dir=None,
    scanned=None,
    check_arrears=True,
    cancels=None,
):
    """Return one plain line per gap in the owner dues issue for the month."""
    if isinstance(dues_issue_present, dict) and dues_issue is None:
        dues_issue = dues_issue_present
        dues_issue_present = True
    gaps = []
    if customers and not dues_issue_present:
        gaps.append(
            "Owner dues issue missing: expected an issue with marker %s and "
            'title "%s".' % (owner_dues.MARKER % month, owner_dues.issue_title(month))
        )
    elif customers and isinstance(dues_issue, dict):
        expected_title = owner_dues.issue_title(month)
        actual_title = str(dues_issue.get("title") or "")
        if actual_title != expected_title:
            gaps.append(
                'Owner dues issue has wrong title: expected "%s", got "%s".'
                % (expected_title, actual_title)
            )
        if not issue_assigned_to(dues_issue, DEFAULT_OWNER):
            gaps.append(
                "Owner dues issue is not assigned to %s." % DEFAULT_OWNER
            )
        body = str(dues_issue.get("body") or "")
        for folder in customers:
            if not body_names_folder(body, folder):
                gaps.append(
                    "Owner dues issue body is missing customer folder "
                    "customers/%s/." % folder
                )
        if check_summary:
            expected_count = len(customers)
            count_match = re.search(r"(?m)^Customers:\s*(\d+)\.\s*$", body)
            if not count_match:
                gaps.append(
                    "Owner dues issue body is missing customer count line."
                )
            elif int(count_match.group(1)) != expected_count:
                gaps.append(
                    "Owner dues issue has wrong customer count: expected %d, "
                    "got %s." % (expected_count, count_match.group(1))
                )
            expected_total = owner_dues.format_amount(
                owner_dues.monthly_amount() * expected_count
            )
            total_match = re.search(
                r"(?m)^Total due:\s*(\$[0-9]+(?:\.[0-9]+)?)\s+for\s+"
                r"(\d{4}-\d{2})\.\s*$",
                body,
            )
            if not total_match:
                gaps.append(
                    "Owner dues issue body is missing total due line for %s."
                    % month
                )
            else:
                if total_match.group(1) != expected_total:
                    gaps.append(
                        "Owner dues issue has wrong total due: expected %s, "
                        "got %s." % (expected_total, total_match.group(1))
                    )
                if total_match.group(2) != month:
                    gaps.append(
                        "Owner dues issue total due names wrong month: expected "
                        "%s, got %s." % (month, total_match.group(2))
                    )
            amount_line = "Amount due: %s per customer." % MONTHLY_PRICE
            if amount_line not in body:
                gaps.append(
                    "Owner dues issue body is missing amount due line: %s."
                    % amount_line
                )
        if check_arrears and customers_dir is not None:
            gaps.extend(
                arrears_issue_gaps(
                    "Owner dues issue",
                    body,
                    month,
                    customers_dir,
                    customers,
                    scanned=scanned,
                    cancels=cancels,
                )
            )
    return gaps


def paid_month_gaps(
    customers_dir, month, customers, issues, records, cancels=None
):
    """Return gaps when a month marked paid is missing dues or summary facts."""
    gaps = []
    if cancels is None:
        cancels, _findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=records
        )
    paid_months = sorted(
        {
            paid_month
            for folder in customers
            for paid_month in (records.get(folder) or {})
        }
    )
    for paid_month in paid_months:
        active = customer_cancel.active_customers(
            cancels, customers, paid_month
        )
        paid = [
            folder
            for folder in active
            if paid_month in (records.get(folder) or {})
        ]
        unpaid = [folder for folder in active if folder not in paid]
        dues_issue = find_marker_issue(
            issues, owner_dues.MARKER % paid_month
        )
        summary_issue = find_marker_issue(
            issues, SUMMARY_MARKER % paid_month
        )
        if not paid:
            gaps.extend(
                cancel_issue_gaps(
                    paid_month,
                    dues_issue=dues_issue,
                    summary_issue=summary_issue,
                    cancels=cancels,
                )
            )
            continue
        if dues_issue is None:
            gaps.append(
                "Paid month %s is missing the owner dues issue." % paid_month
            )
        else:
            gaps.extend(
                dues_gaps(
                    paid_month,
                    active,
                    True,
                    dues_issue=dues_issue,
                    customers_dir=customers_dir,
                    scanned=(records, []),
                    cancels=cancels,
                )
            )
        for folder in active:
            gaps.extend(customer_gaps(customers_dir, paid_month, folder))
        if summary_issue is None:
            gaps.append(
                "Paid month %s is missing the money summary issue." % paid_month
            )
            gaps.extend(
                cancel_issue_gaps(
                    paid_month,
                    dues_issue=dues_issue,
                    summary_issue=None,
                    cancels=cancels,
                )
            )
            continue
        body = str(summary_issue.get("body") or "")
        gaps.extend(
            arrears_issue_gaps(
                "Money summary issue for %s" % paid_month,
                body,
                paid_month,
                customers_dir,
                active,
                scanned=(records, []),
                cancels=cancels,
            )
        )
        gaps.extend(
            cancel_issue_gaps(
                paid_month,
                dues_issue=dues_issue,
                summary_issue=summary_issue,
                cancels=cancels,
            )
        )
        for folder in active:
            state = "paid" if folder in paid else "unpaid"
            needle = "- `%s`: %s for %s" % (folder, state, paid_month)
            if needle not in body:
                gaps.append(
                    "Money summary issue for %s is missing the %s line for %s."
                    % (paid_month, state, folder)
                )
        amount = owner_dues.monthly_amount()
        expected_collected = owner_dues.format_amount(amount * len(paid))
        expected_due = owner_dues.format_amount(amount * len(unpaid))
        for label, needle in (
            (
                "total collected",
                "Total collected for %s: %s."
                % (paid_month, expected_collected),
            ),
            (
                "total still due",
                "Total still due for %s: %s."
                % (paid_month, expected_due),
            ),
        ):
            if needle not in body:
                gaps.append(
                    "Money summary issue for %s has a missing or wrong %s line."
                    % (paid_month, label)
                )
    return gaps


def find_gaps(
    customers_dir,
    month,
    customers,
    dues_issue_present,
    dues_issue=None,
    issues=None,
    cancels=None,
):
    """Return one plain line per gap for the month."""
    gaps = []
    records, ledger_findings = payment_ledger.scan_ledgers(
        customers_dir, customers
    )
    if cancels is None:
        cancels, cancel_findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=records
        )
    else:
        cancel_findings = []
    active = customer_cancel.active_customers(cancels, customers, month)
    for folder in active:
        gaps.extend(customer_gaps(customers_dir, month, folder))
    gaps.extend(
        dues_gaps(
            month,
            active,
            dues_issue_present,
            dues_issue=dues_issue,
            customers_dir=customers_dir,
            scanned=(records, ledger_findings),
            cancels=cancels,
        )
    )
    gaps.extend(ledger_findings)
    gaps.extend(cancel_findings)
    if issues is not None:
        summary_issue = find_marker_issue(issues, SUMMARY_MARKER % month)
        if summary_issue is not None:
            gaps.extend(
                arrears_issue_gaps(
                    "Money summary issue for %s" % month,
                    summary_issue.get("body"),
                    month,
                    customers_dir,
                    active,
                    scanned=(records, ledger_findings),
                    cancels=cancels,
                )
            )
        gaps.extend(
            cancel_issue_gaps(
                month,
                dues_issue=dues_issue,
                summary_issue=summary_issue,
                cancels=cancels,
            )
        )
        gaps.extend(
            paid_month_gaps(
                customers_dir,
                month,
                customers,
                issues,
                records,
                cancels=cancels,
            )
        )
    unique = []
    seen = set()
    for gap in gaps:
        if gap in seen:
            continue
        seen.add(gap)
        unique.append(gap)
    return unique


def render_body(month, gaps):
    """Build the money watchdog issue body in plain words."""
    lines = [
        "<!-- %s -->" % issue_marker(month),
        "# %s" % issue_title(month),
        "",
        "The monthly money cycle for %s has %d %s:"
        % (month, len(gaps), "gap" if len(gaps) == 1 else "gaps"),
        "",
    ]
    for gap in gaps:
        lines.append("- %s" % gap)
    lines.extend(
        [
            "",
            "The watchdog sends no mail and takes no money.",
            "",
        ]
    )
    return "\n".join(lines)


class Client:
    """Small GitHub API client for listing, opening, updating and commenting on issues."""

    def __init__(self, token, base=API):
        self.token = token
        self.base = base

    def request(self, method, path, payload=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-money-watchdog",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            raise ApiError("HTTP %d on %s %s" % (error.code, method, path)) from error
        except Exception as error:  # noqa: BLE001 - one plain error line
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error
        try:
            return json.loads(body) if body else {}
        except ValueError as error:
            raise ApiError("invalid JSON response on %s %s" % (method, path)) from error

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, payload):
        return self.request("POST", path, payload=payload)

    def patch(self, path, payload):
        return self.request("PATCH", path, payload=payload)


def close_comment(month, old_gaps):
    """Build the one-line comment for a month that is now clean."""
    if old_gaps:
        return "Money cycle for %s is now clean. Fixed: %s" % (
            month,
            " ".join(old_gaps),
        )
    return "Money cycle for %s is now clean. All gaps are fixed." % month


def update_comment(month, gaps):
    """Build the one-line comment for a changed gap list."""
    return "Money cycle gap for %s changed. %s" % (month, " ".join(gaps))


def check_month(
    customers_dir, repo, month, client, dry_run=False, owner=DEFAULT_OWNER
):
    """Check one month and open, update or close at most one watchdog issue."""
    month = parse_month(month)
    owner = str(owner or DEFAULT_OWNER).strip() or DEFAULT_OWNER
    customers = owner_dues.list_customers(customers_dir)
    if not customers:
        _records, ledger_findings = payment_ledger.scan_ledgers(
            customers_dir, customers
        )
        _cancels, cancel_findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=_records
        )
        if not ledger_findings and not cancel_findings:
            return {
                "month": month,
                "customers": [],
                "gaps": [],
                "action": "none",
                "line": "No customer folders. No issue opened.",
            }

    issues = list_issues(client, repo)
    dues_marker = owner_dues.MARKER % month
    dues_issue = find_marker_issue(issues, dues_marker)
    gaps = find_gaps(
        customers_dir,
        month,
        customers,
        dues_issue is not None,
        dues_issue=dues_issue,
        issues=issues,
    )
    title = issue_title(month)
    marker = issue_marker(month)
    existing = find_marker_issue(issues, marker)
    if existing is not None:
        existing_title = str(existing.get("title") or "")
        if existing_title != title:
            raise ApiError(
                'existing money watchdog issue #%s has wrong month in title: '
                'expected "%s", got "%s".'
                % (existing.get("number"), title, existing_title)
            )
        existing_body = str(existing.get("body") or "")
        if ("# %s" % title) not in existing_body:
            raise ApiError(
                "existing money watchdog issue #%s body names the wrong month: "
                'expected "%s".' % (existing.get("number"), title)
            )

    if existing is not None and str(existing.get("state") or "open").lower() == "closed":
        number = existing.get("number")
        label = "#%s" % number if number else "an issue"
        return {
            "month": month,
            "customers": customers,
            "gaps": gaps,
            "action": "none",
            "issue": existing,
            "line": "Issue %s for %s is closed; nothing done." % (label, month),
        }

    if not gaps:
        if existing is None:
            return {
                "month": month,
                "customers": customers,
                "gaps": [],
                "action": "none",
                "line": "Money cycle for %s is complete. No issue opened." % month,
            }
        number = existing.get("number")
        label = "#%s" % number if number else "an issue"
        old_gaps = body_gaps(existing.get("body"))
        comment = close_comment(month, old_gaps)
        if dry_run:
            return {
                "month": month,
                "customers": customers,
                "gaps": [],
                "action": "dry-run-close",
                "issue": existing,
                "line": "Dry run: would close issue %s for %s and add one comment."
                % (label, month),
            }
        if not number:
            raise ApiError("the money watchdog issue has no number to close")
        client.post(
            "/repos/%s/issues/%s/comments" % (repo, number), {"body": comment}
        )
        client.patch(
            "/repos/%s/issues/%s" % (repo, number), {"state": "closed"}
        )
        return {
            "month": month,
            "customers": customers,
            "gaps": [],
            "action": "closed",
            "issue": existing,
            "line": "Closed issue %s for %s; the month is now clean." % (label, month),
        }

    body = render_body(month, gaps)
    if existing is None:
        if dry_run:
            return {
                "month": month,
                "customers": customers,
                "gaps": gaps,
                "action": "dry-run-open",
                "line": 'Dry run: would open issue "%s" for %s with %d %s.'
                % (title, month, len(gaps), "gap" if len(gaps) == 1 else "gaps"),
            }
        created = client.post(
            "/repos/%s/issues" % repo,
            {"title": title, "body": body, "assignees": [owner]},
        )
        if not isinstance(created, dict):
            raise ApiError("the new issue response is not an object")
        number = created.get("number")
        url = created.get("html_url") or ""
        label = "#%s" % number if number else "an issue"
        return {
            "month": month,
            "customers": customers,
            "gaps": gaps,
            "action": "opened",
            "issue": created,
            "line": "Opened issue %s for %s with %d %s%s"
            % (
                label,
                month,
                len(gaps),
                "gap" if len(gaps) == 1 else "gaps",
                (": " + url) if url else ".",
            ),
        }

    number = existing.get("number")
    label = "#%s" % number if number else "an issue"
    old_gaps = body_gaps(existing.get("body"))
    if old_gaps == gaps:
        return {
            "month": month,
            "customers": customers,
            "gaps": gaps,
            "action": "none",
            "issue": existing,
            "line": "Issue %s for %s already lists the same gaps; nothing added."
            % (label, month),
        }
    comment = update_comment(month, gaps)
    if dry_run:
        return {
            "month": month,
            "customers": customers,
            "gaps": gaps,
            "action": "dry-run-update",
            "issue": existing,
            "line": "Dry run: would update issue %s for %s and add one comment "
            "because the gap list changed (%d %s)."
            % (label, month, len(gaps), "gap" if len(gaps) == 1 else "gaps"),
        }
    if not number:
        raise ApiError("the money watchdog issue has no number to update")
    client.patch(
        "/repos/%s/issues/%s" % (repo, number), {"body": body}
    )
    client.post(
        "/repos/%s/issues/%s/comments" % (repo, number), {"body": comment}
    )
    return {
        "month": month,
        "customers": customers,
        "gaps": gaps,
        "action": "updated",
        "issue": existing,
        "line": "Updated issue %s for %s and added one comment because the gap list changed."
        % (label, month),
    }


def main(argv=None, client=None, month=None):
    parser = argparse.ArgumentParser(
        description="Check the monthly money cycle and open one issue for any gap."
    )
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository as owner/name (default: GITHUB_REPOSITORY or %s)" % DEFAULT_REPO,
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help="GitHub login to assign the gap issue to (default: %s)" % DEFAULT_OWNER,
    )
    parser.add_argument(
        "--month",
        default=None,
        help="month as YYYY-MM (default: current month in UTC)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what it would do and write nothing",
    )
    args = parser.parse_args(argv)

    try:
        raw_month = (
            month
            if month is not None
            else (args.month if args.month is not None else current_month())
        )
        chosen = parse_month(raw_month)
    except ValueError as error:
        print("money cycle: %s" % error, file=sys.stderr)
        return 2

    if client is None:
        token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get(
            "GITHUB_TOKEN", ""
        ).strip()
        if not token:
            print(
                "::error title=GH_TOKEN not set::GH_TOKEN is not set. "
                "The money watchdog script needs this repository's own token.",
                file=sys.stderr,
            )
            return 1
        client = Client(token)

    try:
        outcome = check_month(
            args.customers_dir,
            args.repo,
            chosen,
            client,
            dry_run=args.dry_run,
            owner=args.owner,
        )
    except Exception as error:  # noqa: BLE001 - one plain error line
        print("money cycle: %s" % _reason(error), file=sys.stderr)
        return 1
    print(outcome["line"])
    for gap in outcome.get("gaps") or []:
        print("money cycle: %s" % gap)
    return 1 if outcome.get("gaps") else 0


if __name__ == "__main__":
    sys.exit(main())
