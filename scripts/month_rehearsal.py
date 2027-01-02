#!/usr/bin/env python3
"""Dry-run rehearsal of the monthly money cycle across a month rollover.

Usage:
    python3 scripts/month_rehearsal.py --month 2026-12
    python3 scripts/month_rehearsal.py --month 2026-12 --keep
    python3 scripts/month_rehearsal.py --month 2026-12 --temp-dir /tmp/my-rehearsal

The script runs the real day-1 functions in order for the chosen month and
then for the next calendar month. It uses a temporary customer folder and a
fake GitHub client only. It never touches the real customers folder, real
issues, real mail or real money.

The month is required and is never read from the host clock. Each month runs:
customers_watch, owner_dues, check_money_cycle, and money_summary. After both
months it checks that month markers, issues and titles stay distinct, including
when an older summary or gap issue mentions the other month in its body.

The temporary folder is removed at the end unless --keep is given.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True

import urllib.parse

import add_customer_from_request
import cancel_rehearsal
import check_money_cycle
import customers_watch
import money_summary
import owner_dues
import payment_ledger
import record_payment
import rehearsal_safety

REPO = "KingVacua/pre-push-audit"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = "KingVacua"
TEMP_PREFIX = "month-rehearsal-"
FAKE_CUSTOMERS = (
    ("acme-widgets", "acme/widgets"),
    ("beta-tools", "beta/tools"),
)
CLEAN_WORKFLOW = """# Purpose: Run the repository checks.
# State: live
name: ci
on:
  push:
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
      - run: echo ok
"""


class RehearsalError(Exception):
    """A rehearsal step failed."""

    def __init__(self, step, message):
        self.step = step
        self.message = message
        super().__init__("%s: %s" % (step, message))


class FakeIssueClient:
    """Small in-memory GitHub issue client. It never calls the network."""

    def __init__(self):
        self.issues = []
        self.comments = []
        self.calls = []
        self._next_number = 100

    def _parts(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected issue path: %s" % path)
        return parsed, parts

    def get(self, path):
        parsed, _parts = self._parts(path)
        self.calls.append(("GET", path))
        query = urllib.parse.parse_qs(parsed.query)
        try:
            page = int((query.get("page") or ["1"])[0])
        except (TypeError, ValueError):
            page = 1
        try:
            per_page = int((query.get("per_page") or ["100"])[0])
        except (TypeError, ValueError):
            per_page = 100
        if page < 1 or per_page < 1:
            raise AssertionError("invalid issue pagination: %s" % path)
        start = (page - 1) * per_page
        return [dict(issue) for issue in self.issues[start : start + per_page]]

    def post(self, path, payload):
        _parsed, parts = self._parts(path)
        self.calls.append(("POST", path))
        if len(parts) == 4:
            issue = {
                "number": self._next_number,
                "title": payload.get("title") or "",
                "body": payload.get("body") or "",
                "state": "open",
                "assignees": list(payload.get("assignees") or []),
                "html_url": "https://github.com/%s/issues/%d"
                % (REPO, self._next_number),
            }
            self._next_number += 1
            self.issues.append(issue)
            return dict(issue)
        if len(parts) == 6 and parts[5] == "comments":
            number = int(parts[4])
            comment = {
                "id": len(self.comments) + 1,
                "issue": number,
                "body": payload.get("body") or "",
            }
            self.comments.append(comment)
            return dict(comment)
        raise AssertionError("unexpected issue POST path: %s" % path)

    def patch(self, path, payload):
        _parsed, parts = self._parts(path)
        self.calls.append(("PATCH", path))
        if len(parts) != 5:
            raise AssertionError("unexpected issue PATCH path: %s" % path)
        number = int(parts[4])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return dict(issue)
        raise AssertionError("no issue #%s to update" % number)


class FakeScanClient:
    """Fake customer scan client that returns one clean workflow file."""

    def __init__(self, workflow=CLEAN_WORKFLOW):
        self.workflow = workflow
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        return ([{"path": ".github/workflows/ci.yml", "text": self.workflow}], [])


def _one_line(value):
    return " ".join(str(value or "").split())


def _reason(error):
    return rehearsal_safety.error_text(error)


def current_month(now=None):
    """Return YYYY-MM from one explicit date or datetime; never read a clock."""
    return rehearsal_safety.month_from_moment(now)


def next_month(month):
    """Return the calendar month after a checked YYYY-MM month."""
    month = check_money_cycle.parse_month(month)
    year = int(month[:4])
    number = int(month[5:7])
    if number == 12:
        return "%04d-01" % (year + 1)
    return "%04d-%02d" % (year, number + 1)


def previous_month(month):
    """Return the calendar month before a checked YYYY-MM month."""
    month = check_money_cycle.parse_month(month)
    year = int(month[:4])
    number = int(month[5:7])
    if number == 1:
        return "%04d-12" % (year - 1)
    return "%04d-%02d" % (year, number - 1)


def default_month(now=None):
    """Return the next calendar month for an explicit date or datetime."""
    return next_month(current_month(now))


def _make_temp_dir(temp_dir=None):
    """Create or validate the rehearsal temp folder."""
    return rehearsal_safety.make_temp_dir(TEMP_PREFIX, REPO_ROOT, temp_dir)


def _call_main(function, args, **kwargs):
    """Run one script entry point with a timeout and capture its output."""
    out = io.StringIO()
    err = io.StringIO()
    saved_output = os.environ.pop("GITHUB_OUTPUT", None)
    label = "%s.%s" % (
        getattr(function, "__module__", "step"),
        getattr(function, "__name__", "main"),
    )

    def run():
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return function(list(args), **kwargs)
        finally:
            if saved_output is not None:
                os.environ["GITHUB_OUTPUT"] = saved_output

    code = rehearsal_safety.call_with_timeout(
        run, rehearsal_safety.current_step_timeout(), label
    )
    if code == 0:
        rehearsal_safety.validate_current_store()
    return code, out.getvalue().strip(), err.getvalue().strip()


def _setup_customers(customers_dir, month):
    for _folder, repository in FAKE_CUSTOMERS:
        add_customer_from_request.add_customer(
            {"repository": repository}, customers_dir, date=month + "-01"
        )


def _write_historical_report(customers_dir, folder, month, repository):
    reports = os.path.join(customers_dir, folder, "reports")
    os.makedirs(reports, exist_ok=True)
    with open(
        os.path.join(reports, month + ".md"), "w", encoding="utf-8"
    ) as handle:
        handle.write("# Monthly report for %s - %s\n" % (repository, month))


def _set_start_month(customers_dir, folder, month):
    path = os.path.join(customers_dir, folder, "README.md")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    text = re.sub(
        r"(?m)^- Start date: .*$",
        "- Start date: %s-01" % month,
        text,
    )
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def _seed_history(customers_dir, month):
    """Seed two earlier reports and a stray pre-start report.

    acme-widgets was active and unpaid for the two earlier months.
    beta-tools only started in `month`, so its stray earlier report must not
    count as owed.
    """
    previous = previous_month(month)
    before_previous = previous_month(previous)
    for folder, repository in FAKE_CUSTOMERS:
        if folder == "acme-widgets":
            _write_historical_report(
                customers_dir, folder, before_previous, repository
            )
            _write_historical_report(customers_dir, folder, previous, repository)
            _set_start_month(customers_dir, folder, before_previous)
        elif folder == "beta-tools":
            _write_historical_report(customers_dir, folder, previous, repository)


def _expected_arrears(month, first_month):
    chosen = month if first_month else previous_month(month)
    before_chosen = previous_month(chosen)
    before_before = previous_month(before_chosen)
    expected = {"acme-widgets": [before_before, before_chosen], "beta-tools": []}
    if not first_month:
        expected["beta-tools"] = [chosen]
    return expected


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _validate_written_files(month, customers_dir, previous_month):
    for folder, repository in FAKE_CUSTOMERS:
        reports = os.path.join(customers_dir, folder, "reports")
        report_path = os.path.join(reports, month + ".md")
        json_path = os.path.join(reports, month + ".json")
        mail_path = os.path.join(reports, month + "-mail.txt")
        for label, path in (
            ("report", report_path),
            ("report JSON", json_path),
            ("mail body", mail_path),
        ):
            if not os.path.isfile(path) or os.path.getsize(path) <= 0:
                raise AssertionError(
                    "%s is missing or empty for %s: %s" % (label, folder, path)
                )
        try:
            with open(json_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            raise AssertionError(
                "report JSON cannot be read for %s: %s" % (folder, _reason(error))
            ) from error
        if not isinstance(data, dict):
            raise AssertionError("report JSON is not an object for %s" % folder)
        if data.get("month") != month:
            raise AssertionError(
                "report JSON month is %r for %s, expected %s"
                % (data.get("month"), folder, month)
            )
        if data.get("repository") != repository:
            raise AssertionError(
                "report JSON repository is %r for %s, expected %s"
                % (data.get("repository"), folder, repository)
            )
        if data.get("previous_month") != previous_month:
            raise AssertionError(
                "report JSON previous month is %r for %s, expected %r"
                % (data.get("previous_month"), folder, previous_month)
            )
        expected_line = "%s\n%s" % (
            customers_watch.due_line(month),
            customers_watch.PAYMENT_LINKS,
        )
        if data.get("payment_line") != expected_line:
            raise AssertionError(
                "report JSON payment line is %r for %s, expected %r"
                % (data.get("payment_line"), folder, expected_line)
            )
        report_text = _read_text(report_path)
        if expected_line not in report_text:
            raise AssertionError(
                "report is missing the due line `%s` for %s"
                % (expected_line, folder)
            )
        mail_text = _read_text(mail_path)
        problems = customers_watch.mail_problems(month, mail_text)
        if problems:
            raise AssertionError(
                "mail body problems for %s: %s"
                % (folder, "; ".join(problems))
            )
        if expected_line not in mail_text:
            raise AssertionError(
                "mail body is missing the due line `%s` for %s"
                % (expected_line, folder)
            )


def _new_issues(client, before_numbers):
    return [
        issue
        for issue in client.issues
        if isinstance(issue, dict) and issue.get("number") not in before_numbers
    ]


def _validate_owner_dues(month, new_issues, expected_arrears=None):
    if len(new_issues) != 1:
        raise AssertionError(
            "expected one new owner dues issue for %s, got %d"
            % (month, len(new_issues))
        )
    issue = new_issues[0]
    expected_title = owner_dues.issue_title(month)
    marker = owner_dues.MARKER % month
    if issue.get("title") != expected_title:
        raise AssertionError(
            "owner dues issue title is %r, expected %r"
            % (issue.get("title"), expected_title)
        )
    body = str(issue.get("body") or "")
    if not owner_dues.body_has_marker(body, marker):
        raise AssertionError("owner dues issue is missing marker %s" % marker)
    if not check_money_cycle.issue_assigned_to(issue, OWNER):
        raise AssertionError("owner dues issue is not assigned to %s" % OWNER)
    for folder, _repository in FAKE_CUSTOMERS:
        if not check_money_cycle.body_names_folder(body, folder):
            raise AssertionError(
                "owner dues issue body is missing customer folder %s" % folder
            )
    amount = owner_dues.monthly_amount()
    for expected in (
        "Amount due: %s per customer." % customers_watch.MONTHLY_PRICE,
        "Total due: %s for %s."
        % (owner_dues.format_amount(amount * len(FAKE_CUSTOMERS)), month),
    ):
        if expected not in body:
            raise AssertionError("owner dues body is missing %r" % expected)
    if "Mail body missing" in body:
        raise AssertionError("owner dues issue lists a missing mail body")
    expected_arrears = expected_arrears or {}
    total_months = 0
    for folder, months in expected_arrears.items():
        total_months += len(months)
        if months:
            expected = (
                "- `customers/%s/`: owes for earlier months %s; "
                "total owed %s."
                % (
                    folder,
                    ", ".join(months),
                    owner_dues.format_amount(amount * len(months)),
                )
            )
            if expected not in body:
                raise AssertionError(
                    "owner dues body is missing the arrears line for %s"
                    % folder
                )
        elif "- `customers/%s/`: owes for earlier months" % folder in body:
            raise AssertionError(
                "owner dues body wrongly lists earlier debt for %s" % folder
            )
    if total_months:
        expected = "Total owed from earlier months by everyone: %s." % (
            owner_dues.format_amount(amount * total_months)
        )
        if expected not in body:
            raise AssertionError(
                "owner dues body is missing the overall arrears total"
            )
        if "not counted as late" not in body:
            raise AssertionError(
                "owner dues body does not say which months count"
            )
    return issue


def _validate_money_cycle(month, customers_dir, client):
    issues = check_money_cycle.list_issues(client, REPO)
    dues_issue = check_money_cycle.find_marker_issue(
        issues, owner_dues.MARKER % month
    )
    if dues_issue is None:
        raise AssertionError("owner dues issue for %s is missing" % month)
    customers = owner_dues.list_customers(customers_dir)
    expected_folders = sorted(folder for folder, _repository in FAKE_CUSTOMERS)
    if sorted(customers) != expected_folders:
        raise AssertionError(
            "customer folders are %r, expected %r" % (customers, expected_folders)
        )
    gaps = check_money_cycle.find_gaps(
        customers_dir,
        month,
        customers,
        True,
        dues_issue=dues_issue,
        issues=issues,
    )
    if gaps:
        raise AssertionError("money cycle found gaps: %s" % "; ".join(gaps))
    for folder in customers:
        checks = check_money_cycle.customer_checks(customers_dir, month, folder)
        for kind in ("report", "json", "mail"):
            if checks[kind]:
                raise AssertionError(
                    "customer %s %s check failed: %s"
                    % (folder, kind, "; ".join(checks[kind]))
                )


def _validate_money_summary(
    month,
    new_issues,
    paid_folders=None,
    expected_arrears=None,
    customers_dir=None,
):
    if len(new_issues) != 1:
        raise AssertionError(
            "expected one new money summary issue for %s, got %d"
            % (month, len(new_issues))
        )
    issue = new_issues[0]
    expected_title = money_summary.issue_title(month)
    marker = money_summary.issue_marker(month)
    if issue.get("title") != expected_title:
        raise AssertionError(
            "money summary title is %r, expected %r"
            % (issue.get("title"), expected_title)
        )
    body = str(issue.get("body") or "")
    paid_folders = set(paid_folders or [])
    if not owner_dues.body_has_marker(body, marker):
        raise AssertionError("money summary issue is missing marker %s" % marker)
    count = len(FAKE_CUSTOMERS)
    amount = owner_dues.monthly_amount()
    total = owner_dues.format_amount(amount * count)
    collected = owner_dues.format_amount(amount * len(paid_folders))
    still_due = owner_dues.format_amount(amount * (count - len(paid_folders)))
    expected_lines = (
        "Customers: %d." % count,
        "Price: %s." % customers_watch.MONTHLY_PRICE,
        "Total due for %s: %s." % (month, total),
        "Total collected for %s: %s." % (month, collected),
        "Total still due for %s: %s." % (month, still_due),
        "An unpaid customer is not a gap.",
        "This summary sends no mail and takes no money.",
    )
    for expected in expected_lines:
        if expected not in body:
            raise AssertionError("money summary body is missing %r" % expected)
    for folder, _repository in FAKE_CUSTOMERS:
        expected = (
            "- `%s`: report pass; mail body pass; dues issue pass. "
            "Dues issue state: open." % folder
        )
        if expected not in body:
            raise AssertionError(
                "money summary body is missing the pass line for %s" % folder
            )
        state = "paid" if folder in paid_folders else "unpaid"
        if "- `%s`: %s for %s" % (folder, state, month) not in body:
            raise AssertionError(
                "money summary body is missing the %s line for %s"
                % (state, folder)
            )
    expected_arrears = expected_arrears or {}
    total_months = 0
    for folder, months in expected_arrears.items():
        total_months += len(months)
        if months:
            expected = (
                "- `%s`: owes for earlier months %s; total owed %s."
                % (
                    folder,
                    ", ".join(months),
                    owner_dues.format_amount(amount * len(months)),
                )
            )
        else:
            expected = (
                "- `%s`: owes for earlier months none; total owed $0.00."
                % folder
            )
        if expected not in body:
            raise AssertionError(
                "money summary body is missing the arrears line for %s"
                % folder
            )
    expected_total = owner_dues.format_amount(amount * total_months)
    expected_total_line = (
        "Total owed from earlier months by everyone: %s." % expected_total
    )
    if expected_total_line not in body:
        raise AssertionError(
            "money summary body is missing the overall arrears total"
        )
    if "not counted as late" not in body:
        raise AssertionError(
            "money summary body does not say which months count"
        )
    if customers_dir is not None and total_months:
        tampered = body.replace(
            expected_total_line,
            "Total owed from earlier months by everyone: $0.00.",
        )
        gaps = check_money_cycle.arrears_issue_gaps(
            "Money summary issue",
            tampered,
            month,
            customers_dir,
            [folder for folder, _repository in FAKE_CUSTOMERS],
        )
        if not any(
            "wrong arrears total" in gap.lower() for gap in gaps
        ):
            raise AssertionError(
                "wrong arrears total was not a finding: %r" % gaps
            )
    return issue


def _run_month(
    month,
    previous_month_value,
    customers_dir,
    client,
    scan_client,
    lines,
    paid=False,
    first_month=False,
):
    date = month + "-01"
    paid_folders = []

    step = "customers_watch"
    try:
        code, out, err = _call_main(
            customers_watch.main,
            ["--customers-dir", customers_dir, "--date", date],
            client=scan_client,
        )
        if code != 0:
            raise AssertionError(
                "exit code %s: %s" % (code, err or out or "no output")
            )
        _validate_written_files(month, customers_dir, previous_month_value)
    except Exception as error:
        raise RehearsalError(step, _reason(error)) from error
    lines.append(
        "customers_watch: wrote report, JSON, and mail body for %d customers for %s"
        % (len(FAKE_CUSTOMERS), month)
    )

    if first_month:
        step = "arrears_history"
        try:
            _seed_history(customers_dir, month)
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "arrears_history: seeded two earlier unpaid months and one "
            "later-active customer with an earlier stray report"
        )
    expected_arrears = _expected_arrears(month, first_month)

    step = "owner_dues"
    try:
        before = {issue.get("number") for issue in client.issues if isinstance(issue, dict)}
        code, out, err = _call_main(
            owner_dues.main,
            [
                "--customers-dir",
                customers_dir,
                "--repo",
                REPO,
                "--owner",
                OWNER,
                "--date",
                date,
            ],
            client=client,
        )
        if code != 0:
            raise AssertionError(
                "exit code %s: %s" % (code, err or out or "no output")
            )
        issue = _validate_owner_dues(
            month, _new_issues(client, before), expected_arrears
        )
    except Exception as error:
        raise RehearsalError(step, _reason(error)) from error
    lines.append(
        "owner_dues: opened issue #%s with marker %s for %s"
        % (issue.get("number"), owner_dues.MARKER % month, month)
    )

    if paid:
        folder = FAKE_CUSTOMERS[0][0]
        step = "record_payment"
        try:
            code, out, err = _call_main(
                record_payment.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--customer",
                    folder,
                    "--month",
                    month,
                    "--amount",
                    payment_ledger.amount_text(),
                    "--date",
                    month + "-05",
                    "--note",
                    "rehearsal payment link ref",
                ],
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if not os.path.isfile(
                payment_ledger.ledger_path(customers_dir, folder, month)
            ):
                raise AssertionError("payment ledger file was not written")
            paid_folders = [folder]
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "record_payment: recorded %s for %s for %s"
            % (
                owner_dues.format_amount(owner_dues.monthly_amount()),
                folder,
                month,
            )
        )

    step = "money_summary"
    try:
        before = {issue.get("number") for issue in client.issues if isinstance(issue, dict)}
        code, out, err = _call_main(
            money_summary.main,
            ["--customers-dir", customers_dir, "--repo", REPO, "--month", month],
            client=client,
        )
        if code != 0:
            raise AssertionError(
                "exit code %s: %s" % (code, err or out or "no output")
            )
        if "Opened issue" not in out:
            raise AssertionError(
                "summary did not open a new issue: %s"
                % (err or out or "no output")
            )
        issue = _validate_money_summary(
            month,
            _new_issues(client, before),
            paid_folders=paid_folders,
            expected_arrears=expected_arrears,
            customers_dir=customers_dir,
        )
    except Exception as error:
        raise RehearsalError(step, _reason(error)) from error
    total = owner_dues.format_amount(
        owner_dues.monthly_amount() * len(FAKE_CUSTOMERS)
    )
    lines.append(
        "money_summary: opened issue #%s with %d customers, price %s, total %s for %s"
        % (
            issue.get("number"),
            len(FAKE_CUSTOMERS),
            customers_watch.MONTHLY_PRICE,
            total,
            month,
        )
    )

    step = "check_money_cycle"
    try:
        before_count = len(client.issues)
        code, out, err = _call_main(
            check_money_cycle.main,
            ["--customers-dir", customers_dir, "--repo", REPO, "--month", month],
            client=client,
        )
        if code != 0:
            raise AssertionError(
                "exit code %s: %s" % (code, err or out or "no output")
            )
        if len(client.issues) != before_count:
            raise AssertionError(
                "money cycle opened an issue for a clean month: %s" % month
            )
        _validate_money_cycle(month, customers_dir, client)
        expected_line = "Money cycle for %s is complete. No issue opened." % month
        if expected_line not in out:
            raise AssertionError(
                "output did not say the month is complete: %s"
                % (err or out or "no output")
            )
    except Exception as error:
        raise RehearsalError(step, _reason(error)) from error
    lines.append(
        "check_money_cycle: no gaps for %s; report, JSON, mail body, dues details, and payment ledger pass"
        % month
    )


def _summary_body(owner_month, mentioned):
    return (
        "<!-- %s -->\n"
        "# %s\n\n"
        "- Next month %s is mentioned in this body: owner-dues:%s, "
        "money-watchdog:%s, money-summary:%s, and titles \"%s\" and \"%s\".\n"
    ) % (
        money_summary.issue_marker(owner_month),
        money_summary.issue_title(owner_month),
        mentioned,
        mentioned,
        mentioned,
        mentioned,
        owner_dues.issue_title(mentioned),
        money_summary.issue_title(mentioned),
    )


def _gap_body(owner_month, mentioned):
    return (
        "<!-- %s -->\n"
        "# %s\n\n"
        "- Owner dues issue missing: expected an issue with marker owner-dues:%s "
        "and title \"%s\". Also mentioned: money-watchdog:%s and money-summary:%s, "
        "with title \"%s\".\n"
    ) % (
        check_money_cycle.issue_marker(owner_month),
        check_money_cycle.issue_title(owner_month),
        mentioned,
        owner_dues.issue_title(mentioned),
        mentioned,
        mentioned,
        money_summary.issue_title(mentioned),
    )


def _check_markers(first, second, client):
    issues = [issue for issue in client.issues if isinstance(issue, dict)]
    actual = {}
    for month in (first, second):
        dues = owner_dues.find_existing_issue(
            issues, month, owner_dues.issue_title(month)
        )
        summary = check_money_cycle.find_marker_issue(
            issues, money_summary.issue_marker(month)
        )
        if dues is None:
            raise AssertionError("owner dues issue for %s was not found" % month)
        if summary is None:
            raise AssertionError("money summary issue for %s was not found" % month)
        if not owner_dues.body_has_marker(dues.get("body"), owner_dues.MARKER % month):
            raise AssertionError("owner dues issue for %s lost its marker" % month)
        if not owner_dues.body_has_marker(
            summary.get("body"), money_summary.issue_marker(month)
        ):
            raise AssertionError("money summary issue for %s lost its marker" % month)
        actual[month] = [dues, summary]

    all_actual = actual[first] + actual[second]
    numbers = [issue.get("number") for issue in all_actual]
    if len(set(numbers)) != len(numbers):
        raise AssertionError("issue numbers collide across months: %r" % numbers)
    titles = [issue.get("title") for issue in all_actual]
    if len(set(titles)) != len(titles):
        raise AssertionError("issue titles collide across months: %r" % titles)

    for month, other in ((first, second), (second, first)):
        other_markers = (
            owner_dues.MARKER % other,
            check_money_cycle.issue_marker(other),
            money_summary.issue_marker(other),
        )
        other_titles = (
            owner_dues.issue_title(other),
            check_money_cycle.issue_title(other),
            money_summary.issue_title(other),
        )
        for issue in actual[month]:
            if issue.get("title") in other_titles:
                raise AssertionError(
                    "issue title %r for %s matches %s"
                    % (issue.get("title"), month, other)
                )
            for marker in other_markers:
                if owner_dues.body_has_marker(issue.get("body"), marker):
                    raise AssertionError(
                        "issue #%s for %s matches marker for %s"
                        % (issue.get("number"), month, other)
                    )

    decoys = [
        {
            "number": 9001,
            "title": money_summary.issue_title(first),
            "body": _summary_body(first, second),
            "state": "open",
        },
        {
            "number": 9002,
            "title": check_money_cycle.issue_title(first),
            "body": _gap_body(first, second),
            "state": "open",
        },
        {
            "number": 9003,
            "title": money_summary.issue_title(second),
            "body": _summary_body(second, first),
            "state": "open",
        },
        {
            "number": 9004,
            "title": check_money_cycle.issue_title(second),
            "body": _gap_body(second, first),
            "state": "open",
        },
    ]
    for decoy in decoys:
        owner_month = first if decoy["number"] in (9001, 9002) else second
        mentioned = second if owner_month == first else first
        own_marker = (
            money_summary.issue_marker(owner_month)
            if decoy["title"] == money_summary.issue_title(owner_month)
            else check_money_cycle.issue_marker(owner_month)
        )
        if not owner_dues.body_has_marker(decoy["body"], own_marker):
            raise AssertionError(
                "decoy issue #%s lost its own marker %s"
                % (decoy["number"], own_marker)
            )
        other_markers = (
            owner_dues.MARKER % mentioned,
            check_money_cycle.issue_marker(mentioned),
            money_summary.issue_marker(mentioned),
        )
        for marker in other_markers:
            if owner_dues.body_has_marker(decoy["body"], marker):
                raise AssertionError(
                    "decoy issue #%s matched the other month marker %s"
                    % (decoy["number"], marker)
                )
            if check_money_cycle.find_marker_issue([decoy], marker) is not None:
                raise AssertionError(
                    "decoy issue #%s matched marker lookup %s"
                    % (decoy["number"], marker)
                )
        if (
            owner_dues.find_existing_issue(
                [decoy], mentioned, owner_dues.issue_title(mentioned)
            )
            is not None
        ):
            raise AssertionError(
                "decoy issue #%s matched the other month owner dues lookup"
                % decoy["number"]
            )

    with_decoys = issues + decoys
    for month in (first, second):
        found = owner_dues.find_existing_issue(
            with_decoys, month, owner_dues.issue_title(month)
        )
        if found is None or found.get("number") != actual[month][0].get("number"):
            raise AssertionError(
                "owner dues lookup for %s picked a colliding issue" % month
            )
        found_summary = check_money_cycle.find_marker_issue(
            with_decoys, money_summary.issue_marker(month)
        )
        if found_summary is None or found_summary.get("number") != actual[month][1].get("number"):
            raise AssertionError(
                "money summary lookup for %s picked a colliding issue" % month
            )

    for month in (first, second):
        markers = (
            owner_dues.MARKER % month,
            check_money_cycle.issue_marker(month),
            money_summary.issue_marker(month),
        )
        for marker in markers:
            for suffix in ("0", "-01"):
                longer = marker + suffix
                body = "<!-- %s -->" % longer
                if owner_dues.body_has_marker(body, marker):
                    raise AssertionError(
                        "marker %s matched the longer marker %s" % (marker, longer)
                    )
                if check_money_cycle.find_marker_issue([{"body": body}], marker):
                    raise AssertionError(
                        "marker lookup %s matched the longer marker %s"
                        % (marker, longer)
                    )
        if month.endswith("-12"):
            shorter = month[:-1]
            for marker in markers:
                shorter_marker = marker.replace(month, shorter)
                if check_money_cycle.find_marker_issue(
                    [{"body": "<!-- %s -->" % marker}], shorter_marker
                ):
                    raise AssertionError(
                        "marker %s matched the shorter month marker %s"
                        % (marker, shorter_marker)
                    )
                if check_money_cycle.find_marker_issue(
                    [{"body": "<!-- %s -->" % shorter_marker}], marker
                ):
                    raise AssertionError(
                        "shorter marker %s matched %s" % (shorter_marker, marker)
                    )


def rehearse(
    month=None,
    keep=False,
    now=None,
    temp_dir=None,
    step_timeout=rehearsal_safety.DEFAULT_STEP_TIMEOUT,
):
    """Run the two-month rehearsal and return its outcome."""
    chosen = default_month(now) if month is None else check_money_cycle.parse_month(month)
    following = next_month(chosen)
    rehearsal_safety.validate_step_timeout(step_timeout)
    temp_dir = _make_temp_dir(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)
    timeout_token = rehearsal_safety.push_step_timeout(step_timeout)
    store_token = rehearsal_safety.push_store_dir(
        os.path.join(temp_dir, "customers")
    )
    lines = []
    client = FakeIssueClient()
    scan_client = FakeScanClient()
    passed = True
    failed_step = None
    message = "rehearsal passed for %s" % chosen
    try:
        customers_dir = os.path.join(temp_dir, "customers")
        try:
            _setup_customers(customers_dir, chosen)
        except Exception as error:
            raise RehearsalError("setup", _reason(error)) from error
        previous = None
        for target in (chosen, following):
            _run_month(
                target,
                previous,
                customers_dir,
                client,
                scan_client,
                lines,
                paid=True,
                first_month=(target == chosen),
            )
            previous = target
        for scenario in cancel_rehearsal.SCENARIO_ORDER:
            step = scenario
            try:
                line = cancel_rehearsal.run_scenario(
                    scenario, temp_dir, chosen
                )
            except Exception as error:
                raise RehearsalError(step, _reason(error)) from error
            lines.append(line)
        try:
            _check_markers(chosen, following, client)
        except Exception as error:
            raise RehearsalError("markers", _reason(error)) from error
        lines.append(
            "markers: %s and %s markers, issues, and titles stay distinct"
            % (chosen, following)
        )
    except RehearsalError as error:
        passed = False
        failed_step = error.step
        message = "rehearsal failed at step %s: %s" % (error.step, error.message)
    except Exception as error:
        passed = False
        failed_step = "rehearsal"
        message = "rehearsal failed at step rehearsal: %s" % _reason(error)
    finally:
        rehearsal_safety.reset_store_dir(store_token)
        rehearsal_safety.reset_step_timeout(timeout_token)
        if not keep:
            rehearsal_safety.cleanup_temp_dir(temp_dir, REPO_ROOT)
    return {
        "month": chosen,
        "next_month": following,
        "passed": passed,
        "failed_step": failed_step,
        "message": message,
        "lines": lines,
        "temp_dir": temp_dir,
        "kept": bool(keep),
        "client": client,
    }


def main(argv=None):
    parser = rehearsal_safety.report_safety.PlainArgumentParser(
        description="Dry-run rehearse the monthly money cycle in a temp folder."
    )
    parser.add_argument(
        "--month",
        required=True,
        help="month as YYYY-MM (required; never read from the host clock)",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the temporary folder for inspection and print its path",
    )
    parser.add_argument(
        "--temp-dir",
        default=None,
        help="use this empty temp folder target instead of a new random one",
    )
    parser.add_argument(
        "--step-timeout",
        type=float,
        default=rehearsal_safety.DEFAULT_STEP_TIMEOUT,
        help="seconds allowed for each child step",
    )
    try:
        args = parser.parse_args(argv)
        chosen = check_money_cycle.parse_month(args.month)
        outcome = rehearse(
            chosen,
            keep=args.keep,
            temp_dir=args.temp_dir,
            step_timeout=args.step_timeout,
        )
    except ValueError as error:
        return rehearsal_safety.refuse(error)
    for line in outcome["lines"]:
        print(line)
    if outcome["kept"]:
        print("rehearsal folder: %s" % outcome["temp_dir"])
    print(outcome["message"])
    if not outcome["passed"]:
        print("Error: %s" % outcome["message"], file=sys.stderr)
    return 0 if outcome["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
