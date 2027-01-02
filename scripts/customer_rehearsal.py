#!/usr/bin/env python3
"""Dry-run rehearsal of a brand new customer's first month.

Usage:
    python3 scripts/customer_rehearsal.py --month 2026-12
    python3 scripts/customer_rehearsal.py --month 2026-12 --keep
    python3 scripts/customer_rehearsal.py --month 2026-12 --temp-dir /tmp/my-rehearsal

The script runs the real customer entry points in order for one fake new
customer in a temporary folder with a fake GitHub client. It never touches
the real customers folder, real repositories, real issues, real mail or real
money.

The main pass runs: add_customer_from_request, customer_trial, customer_scan,
first_report, customer_dispatch, customers_watch, owner_dues,
check_money_cycle, and money_summary. It checks the folder and index entry,
report preview, mail body, one-customer summary count and total, and that a
second monthly pass is idempotent. It also checks that bad requests, a
repository with no Actions, a repository with no test suite, and a repository
already in the index are refused without changing the customer folder. An
EXAMPLE- folder is ignored, and a compact date with an odd but valid
repository name is accepted.

The month is required and is never read from the host clock. The temporary
folder is removed at the end unless --keep is given, and a --temp-dir target
must be an empty folder inside the system temp root.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True

import urllib.parse

import add_customer_from_request
import cancel_rehearsal
import check_money_cycle
import customer_dispatch
import customer_scan
import customer_trial
import customers_watch
import first_report
import money_summary
import owner_dues
import payment_ledger
import record_payment
import rehearsal_safety

REPO = "KingVacua/pre-push-audit"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = "KingVacua"
TEMP_PREFIX = "customer-rehearsal-"
CUSTOMER = "acme/widgets"
CUSTOMER_FOLDER = "acme-widgets"
CUSTOMER_NAME = "Sam Reader"
CUSTOMER_EMAIL = "sam@example.com"
ODD_REPOSITORY = "odd-owner/my.odd_repo-2"
ODD_FOLDER = "odd-owner-my.odd_repo-2"
EXAMPLE_REPOSITORY = "example-owner/example-repo"
EXAMPLE_FOLDER = "EXAMPLE-owner-repo"
NO_ACTIONS_REPOSITORY = "acme/no-actions"
NO_TESTS_REPOSITORY = "acme/no-tests"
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


class NotFound(Exception):
    """The fake GitHub repository or path was not found."""


class FakeRepoClient:
    """Fake GitHub client for scans, repository checks and dispatch."""

    def __init__(self, repositories):
        self.repositories = dict(repositories)
        self.calls = []
        self.get_calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        data = self.repositories.get(repository)
        if data is None:
            raise customer_scan.ScanError("GitHub returned HTTP 404")
        workflows = data.get("workflows") or {}
        files = [
            {"path": path, "text": workflows[path]}
            for path in sorted(workflows)
        ]
        return files, []

    def _parts(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 3 or parts[0] != "repos":
            raise AssertionError("unexpected repository path: %s" % path)
        repository = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        return repository, rest

    def get(self, path):
        self.get_calls.append(path)
        repository, rest = self._parts(path)
        data = self.repositories.get(repository)
        if data is None:
            raise NotFound("HTTP 404 on GET %s" % path)
        if rest == "":
            return {
                "private": bool(data.get("private", False)),
                "full_name": repository,
                "has_actions": data.get("has_actions", True),
            }
        if rest == "contents/.github/workflows":
            workflows = data.get("workflows") or {}
            return [
                {
                    "type": "file",
                    "path": workflow_path,
                    "name": os.path.basename(workflow_path),
                }
                for workflow_path in sorted(workflows)
            ]
        if rest.startswith("contents/"):
            workflow_path = urllib.parse.unquote(rest[len("contents/") :])
            workflows = data.get("workflows") or {}
            if workflow_path not in workflows:
                raise NotFound("HTTP 404 on GET %s" % path)
            encoded = base64.b64encode(
                workflows[workflow_path].encode("utf-8")
            ).decode("ascii")
            return {"encoding": "base64", "content": encoded}
        if rest == "git/trees/HEAD":
            paths = set(data.get("tests") or [])
            paths.update((data.get("workflows") or {}).keys())
            paths.add("README.md")
            return {"tree": [{"path": item} for item in sorted(paths)]}
        if rest == "contents":
            return [
                {"type": "file", "path": "README.md", "name": "README.md"}
            ]
        raise AssertionError("unexpected repository GET path: %s" % path)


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


class NoCommitRunner:
    """Runner that fails if the rehearsal tries to commit anything."""

    def __call__(self, args, check=False):
        raise AssertionError("rehearsal must not run git: %s" % " ".join(args))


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


def default_month(now):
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


@contextlib.contextmanager
def _patched_scan_fetch(client):
    """Use the fake repository client for customer_scan's fetch call."""
    original = customer_scan.fetch_workflow_files

    def fetch(repository, opener=None):
        return client(repository)

    customer_scan.fetch_workflow_files = fetch
    try:
        yield
    finally:
        customer_scan.fetch_workflow_files = original


def _fake_repositories():
    return {
        CUSTOMER: {
            "workflows": {".github/workflows/ci.yml": CLEAN_WORKFLOW},
            "tests": ["tests/test_app.py"],
        },
        ODD_REPOSITORY: {
            "workflows": {".github/workflows/ci.yml": CLEAN_WORKFLOW},
            "tests": ["tests/test_app.py"],
        },
        EXAMPLE_REPOSITORY: {
            "workflows": {".github/workflows/ci.yml": CLEAN_WORKFLOW},
            "tests": ["tests/test_app.py"],
        },
        NO_ACTIONS_REPOSITORY: {
            "workflows": {},
            "tests": ["tests/test_app.py"],
            "has_actions": False,
        },
        NO_TESTS_REPOSITORY: {
            "workflows": {".github/workflows/ci.yml": CLEAN_WORKFLOW},
            "tests": [],
        },
    }


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _load_json_object(path, label):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise AssertionError(
            "%s cannot be read: %s" % (label, _reason(error))
        ) from error
    if not isinstance(data, dict):
        raise AssertionError("%s is not a JSON object" % label)
    return data


def _snapshot_tree(root):
    found = {}
    if not os.path.isdir(root):
        return found
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, "rb") as handle:
                found[rel] = handle.read()
    return found


def _require(text, needle, label):
    if needle not in text:
        raise AssertionError("%s is missing %r" % (label, needle))


def _write_request(path, repository, note="Please check my workflows."):
    data = {
        "name": CUSTOMER_NAME,
        "email": CUSTOMER_EMAIL,
        "repository": repository,
        "note": note,
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def _write_example_customer(folder, date):
    os.makedirs(folder, exist_ok=True)
    readme = (
        "# Customer: %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: %s\n"
        "- Price: $19.77 per month\n"
        "- Day 1 findings: not measured yet\n"
        "- Last monthly report: none\n\n"
        "## Fixed\n\n"
        % (EXAMPLE_REPOSITORY, EXAMPLE_REPOSITORY, date)
    )
    with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as handle:
        handle.write(readme)
    with open(os.path.join(folder, "state.txt"), "w", encoding="utf-8") as handle:
        handle.write(add_customer_from_request.WAITING + "\n")


def _validate_added_customer(customers_dir, repository, date):
    slug = customer_scan.report_slug(repository)
    folder = os.path.join(customers_dir, slug)
    if not os.path.isdir(folder):
        raise AssertionError("customer folder is missing: %s" % folder)
    readme = _read_text(os.path.join(folder, "README.md"))
    for expected in (
        "- Repository: https://github.com/%s" % repository,
        "- Start date: %s" % date,
        "- Price: $19.77 per month",
        "- Day 1 findings: not measured yet",
        "- Last monthly report: none",
    ):
        _require(readme, expected, "customer README")
    state = _read_text(
        os.path.join(folder, add_customer_from_request.STATE_FILE)
    ).strip()
    if state != add_customer_from_request.WAITING:
        raise AssertionError(
            "customer state is %r, expected %r"
            % (state, add_customer_from_request.WAITING)
        )
    index = _load_json_object(
        os.path.join(customers_dir, add_customer_from_request.INDEX_FILE),
        "customer index",
    )
    entries = index.get("customers")
    if not isinstance(entries, list) or len(entries) != 1:
        raise AssertionError(
            "customer index has %r entries, expected one"
            % (len(entries) if isinstance(entries, list) else entries)
        )
    entry = entries[0]
    if not isinstance(entry, dict):
        raise AssertionError("customer index entry is not an object")
    if entry.get("folder") != slug:
        raise AssertionError(
            "customer index folder is %r, expected %r"
            % (entry.get("folder"), slug)
        )
    if entry.get("repository") != repository:
        raise AssertionError(
            "customer index repository is %r, expected %r"
            % (entry.get("repository"), repository)
        )
    if entry.get("state") != add_customer_from_request.WAITING:
        raise AssertionError(
            "customer index state is %r, expected %r"
            % (entry.get("state"), add_customer_from_request.WAITING)
        )
    if not str(entry.get("updated") or "").strip():
        raise AssertionError("customer index entry has no updated time")


def _validate_index_state(customers_dir, repository, state):
    slug = customer_scan.report_slug(repository)
    index = _load_json_object(
        os.path.join(customers_dir, add_customer_from_request.INDEX_FILE),
        "customer index",
    )
    entries = index.get("customers")
    matches = [
        item
        for item in (entries if isinstance(entries, list) else [])
        if isinstance(item, dict) and item.get("folder") == slug
    ]
    if len(matches) != 1:
        raise AssertionError("customer index has no single entry for %s" % slug)
    entry = matches[0]
    if entry.get("repository") != repository:
        raise AssertionError(
            "customer index repository is %r, expected %r"
            % (entry.get("repository"), repository)
        )
    if entry.get("state") != state:
        raise AssertionError(
            "customer index state is %r, expected %r"
            % (entry.get("state"), state)
        )


def _validate_trial_baseline(path, repository, date):
    entries = customer_trial.load_config(path)
    expected = [
        {
            "repository": repository,
            "findings": 0,
            "levels": {"high": 0, "medium": 0, "low": 0},
        }
    ]
    if entries != expected:
        raise AssertionError(
            "trial baseline is %r, expected one clean entry for %s"
            % (entries, repository)
        )
    data = _load_json_object(path, "trial baseline")
    if data.get("updated") != date:
        raise AssertionError(
            "trial baseline date is %r, expected %r"
            % (data.get("updated"), date)
        )


def _validate_scan_output(markdown_path, json_path, repository, date):
    for label, path in (
        ("scan report", markdown_path),
        ("scan JSON", json_path),
    ):
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            raise AssertionError("%s is missing or empty: %s" % (label, path))
    text = _read_text(markdown_path)
    if not text.startswith("# Workflow report for %s\n" % repository):
        raise AssertionError("scan report has the wrong title")
    for expected in (
        "Repository: https://github.com/%s" % repository,
        "Date: %s" % date,
        "**Read 1 workflow file. Found 0 findings. Worst level: None. Passed: no problems found.**",
        "## What was checked",
        "## Files read",
        "## Findings",
        "No problems were found in the workflow files that were read.",
    ):
        _require(text, expected, "scan report")
    for forbidden in ("## Files that could not be read", "needs access"):
        if forbidden in text:
            raise AssertionError("scan report preview contains %r" % forbidden)
    data = _load_json_object(json_path, "scan JSON")
    if data.get("repository") != repository or data.get("date") != date:
        raise AssertionError("scan JSON has the wrong repository or date")
    summary = data.get("summary") or {}
    expected_summary = {
        "files_read": 1,
        "findings": 0,
        "worst_level": "none",
        "files_unreadable": 0,
    }
    for key, value in expected_summary.items():
        if summary.get(key) != value:
            raise AssertionError(
                "scan JSON summary %s is %r, expected %r"
                % (key, summary.get(key), value)
            )
    files = data.get("files")
    if not isinstance(files, list) or len(files) != 1:
        raise AssertionError("scan JSON did not list one workflow file")
    if files[0].get("path") != ".github/workflows/ci.yml":
        raise AssertionError("scan JSON listed the wrong workflow file")


def _validate_first_report_output(report_path, repository):
    if not os.path.isfile(report_path) or os.path.getsize(report_path) <= 0:
        raise AssertionError("first report is missing or empty: %s" % report_path)
    text = _read_text(report_path)
    if not text.startswith("# First report for %s\n" % repository):
        raise AssertionError("first report has the wrong title")
    for expected in (
        "Repository: https://github.com/%s" % repository,
        "## What was checked",
        "## Counts by severity",
        "- High: 0",
        "- Medium: 0",
        "- Low: 0",
        "- Total: 0",
        "## The three worst findings",
        "- None. No findings were found.",
        "## What to fix first and why",
        "Nothing needs a fix first.",
        "## What you get each month",
        "$19.77 per month",
    ):
        _require(text, expected, "first report")
    for forbidden in ("needs access", "Could not read"):
        if forbidden in text:
            raise AssertionError("first report preview contains %r" % forbidden)


def _validate_dispatch_output(markdown_path, json_path, repository, date):
    for label, path in (
        ("dispatch report", markdown_path),
        ("dispatch JSON", json_path),
    ):
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            raise AssertionError("%s is missing or empty: %s" % (label, path))
    text = _read_text(markdown_path)
    if not text.startswith("# Workflow report for %s\n" % repository):
        raise AssertionError("dispatch report has the wrong title")
    for expected in (
        "Repository: https://github.com/%s" % repository,
        "Date: %s" % date,
        "Note: Monthly report",
        "**Read 1 workflow file. Found 0 findings. Worst level: None. Passed: no problems found.**",
        "## What was checked",
        "## Files read",
        "## Findings",
        "No problems were found in the workflow files that were read.",
    ):
        _require(text, expected, "dispatch report")
    data = _load_json_object(json_path, "dispatch JSON")
    if data.get("repository") != repository or data.get("date") != date:
        raise AssertionError("dispatch JSON has the wrong repository or date")
    summary = data.get("summary") or {}
    if summary.get("findings") != 0 or summary.get("files_read") != 1:
        raise AssertionError(
            "dispatch JSON summary is %r, expected one clean workflow"
            % summary
        )


def _validate_monthly_output(
    markdown_path, json_path, repository, month, date, previous_month=None
):
    for label, path in (
        ("monthly report", markdown_path),
        ("monthly JSON", json_path),
    ):
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            raise AssertionError("%s is missing or empty: %s" % (label, path))
    payment_line = "%s\n%s" % (
        customers_watch.due_line(month),
        customers_watch.PAYMENT_LINKS,
    )
    text = _read_text(markdown_path)
    if not text.startswith(
        "# Monthly report for %s - %s\n" % (repository, month)
    ):
        raise AssertionError("monthly report has the wrong title")
    for expected in (
        "Repository: https://github.com/%s" % repository,
        "Month: %s" % month,
        "Date: %s" % date,
        "Previous report: %s"
        % (previous_month or "none (first monthly report)"),
        payment_line,
        "## One plain line for the customer",
        "Findings: 0 (High 0, Medium 0, Low 0)",
        "Findings fixed: 0",
        "Findings still open: 0",
        "Findings new: 0",
        "## This month",
        "## Findings fixed",
        "## Findings still open",
        "## Findings new",
        "## Worst finding",
        "- None. No findings were found.",
        "## What was checked",
        "## Files read",
        "`.github/workflows/ci.yml`",
    ):
        _require(text, expected, "monthly report")
    data = _load_json_object(json_path, "monthly JSON")
    for key, value in (
        ("schema_version", 1),
        ("repository", repository),
        ("month", month),
        ("date", date),
        ("previous_month", previous_month),
        ("payment_line", payment_line),
    ):
        if data.get(key) != value:
            raise AssertionError(
                "monthly JSON %s is %r, expected %r"
                % (key, data.get(key), value)
            )
    summary = data.get("summary") or {}
    expected_summary = {
        "files_read": 1,
        "findings": 0,
        "high": 0,
        "medium": 0,
        "low": 0,
        "fixed": 0,
        "still_open": 0,
        "new": 0,
    }
    for key, value in expected_summary.items():
        if summary.get(key) != value:
            raise AssertionError(
                "monthly JSON summary %s is %r, expected %r"
                % (key, summary.get(key), value)
            )


def _validate_mail(mail_path, repository, month, price, report_path):
    if not os.path.isfile(mail_path) or os.path.getsize(mail_path) <= 0:
        raise AssertionError("mail body is missing or empty: %s" % mail_path)
    text = _read_text(mail_path)
    for expected in (
        customers_watch.READY_TO_SEND_LINE,
        "Subject: %s" % customers_watch.mail_subject(month),
        "Payment: %s due for %s." % (customers_watch.due_amount(), month),
        customers_watch.REPORT_ATTACHED_LINE,
        customers_watch.CANCEL_LINE,
        "Hello,",
        "Thank you.",
    ):
        _require(text, expected, "mail body")
    problems = customers_watch.mail_problems(month, text)
    if problems:
        raise AssertionError("mail body problems: %s" % "; ".join(problems))
    for forbidden in (repository, report_path, "customers/", ".github"):
        if forbidden and forbidden in text:
            raise AssertionError(
                "mail body has internal text: %s" % forbidden
            )


def _new_issues(client, before_numbers):
    return [
        issue
        for issue in client.issues
        if isinstance(issue, dict) and issue.get("number") not in before_numbers
    ]


def _validate_owner_dues_issue(month, new_issues, folder, arrears_months=None):
    if len(new_issues) != 1:
        raise AssertionError(
            "expected one new owner dues issue for %s, got %d"
            % (month, len(new_issues))
        )
    issue = new_issues[0]
    expected_title = owner_dues.issue_title(month)
    if issue.get("title") != expected_title:
        raise AssertionError(
            "owner dues issue title is %r, expected %r"
            % (issue.get("title"), expected_title)
        )
    body = str(issue.get("body") or "")
    marker = owner_dues.MARKER % month
    if not owner_dues.body_has_marker(body, marker):
        raise AssertionError("owner dues issue is missing marker %s" % marker)
    if not check_money_cycle.issue_assigned_to(issue, OWNER):
        raise AssertionError("owner dues issue is not assigned to %s" % OWNER)
    if not check_money_cycle.body_names_folder(body, folder):
        raise AssertionError(
            "owner dues issue body is missing customer folder %s" % folder
        )
    total = owner_dues.format_amount(owner_dues.monthly_amount())
    for expected in (
        "Amount due: %s per customer." % customers_watch.MONTHLY_PRICE,
        "Customers: 1.",
        "Total due: %s for %s." % (total, month),
        "Mail body: `customers/%s/reports/%s-mail.txt`" % (folder, month),
    ):
        _require(body, expected, "owner dues issue body")
    if "Mail body missing" in body:
        raise AssertionError("owner dues issue lists a missing mail body")
    if arrears_months:
        amount = owner_dues.monthly_amount()
        _require(
            body,
            "- `customers/%s/`: owes for earlier months %s; total owed %s."
            % (
                folder,
                ", ".join(arrears_months),
                owner_dues.format_amount(amount * len(arrears_months)),
            ),
            "owner dues issue body",
        )
        _require(
            body,
            "Total owed from earlier months by everyone: %s."
            % owner_dues.format_amount(amount * len(arrears_months)),
            "owner dues issue body",
        )
        _require(body, "not counted as late", "owner dues issue body")
    return issue


def _validate_money_summary_issue(
    month, new_issues, folder, paid=False, arrears_months=None
):
    if len(new_issues) != 1:
        raise AssertionError(
            "expected one new money summary issue for %s, got %d"
            % (month, len(new_issues))
        )
    issue = new_issues[0]
    expected_title = money_summary.issue_title(month)
    if issue.get("title") != expected_title:
        raise AssertionError(
            "money summary title is %r, expected %r"
            % (issue.get("title"), expected_title)
        )
    body = str(issue.get("body") or "")
    marker = money_summary.issue_marker(month)
    if not owner_dues.body_has_marker(body, marker):
        raise AssertionError("money summary issue is missing marker %s" % marker)
    amount = owner_dues.monthly_amount()
    total = owner_dues.format_amount(amount)
    collected = owner_dues.format_amount(amount if paid else amount * 0)
    still_due = owner_dues.format_amount(amount * 0 if paid else amount)
    state = "paid" if paid else "unpaid"
    for expected in (
        "Customers: 1.",
        "Price: %s." % customers_watch.MONTHLY_PRICE,
        "Total due for %s: %s." % (month, total),
        "Total collected for %s: %s." % (month, collected),
        "Total still due for %s: %s." % (month, still_due),
        "An unpaid customer is not a gap.",
        "This summary sends no mail and takes no money.",
        "- `%s`: report pass; mail body pass; dues issue pass. "
        "Dues issue state: open." % folder,
        "- `%s`: %s for %s" % (folder, state, month),
    ):
        _require(body, expected, "money summary issue body")
    arrears_months = list(arrears_months or [])
    if arrears_months:
        _require(
            body,
            "- `%s`: owes for earlier months %s; total owed %s."
            % (
                folder,
                ", ".join(arrears_months),
                owner_dues.format_amount(amount * len(arrears_months)),
            ),
            "money summary issue body",
        )
        _require(
            body,
            "Total owed from earlier months by everyone: %s."
            % owner_dues.format_amount(amount * len(arrears_months)),
            "money summary issue body",
        )
    else:
        _require(
            body,
            "- `%s`: owes for earlier months none; total owed $0.00."
            % folder,
            "money summary issue body",
        )
    _require(body, "not counted as late", "money summary issue body")
    if EXAMPLE_FOLDER in body or EXAMPLE_REPOSITORY in body:
        raise AssertionError("money summary issue body mentions the EXAMPLE- folder")
    return issue


def _seed_arrears_history(customers_dir, folder, repository, month, temp_dir):
    previous = previous_month(month)
    before_previous = previous_month(previous)
    reports = os.path.join(customers_dir, folder, "reports")
    os.makedirs(reports, exist_ok=True)
    for target in (before_previous, previous):
        with open(
            os.path.join(reports, target + ".md"), "w", encoding="utf-8"
        ) as handle:
            handle.write("# Monthly report for %s - %s\n" % (repository, target))
    readme_path = os.path.join(customers_dir, folder, "README.md")
    with open(readme_path, encoding="utf-8") as handle:
        readme_lines = handle.read().splitlines()
    for index, line in enumerate(readme_lines):
        if line.strip().startswith("- Start date:"):
            readme_lines[index] = "- Start date: %s-01" % before_previous
    with open(readme_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(readme_lines) + "\n")

    late_root = os.path.join(temp_dir, "late-start-customers")
    late_folder = os.path.join(late_root, "late-customer")
    os.makedirs(late_folder, exist_ok=True)
    with open(
        os.path.join(late_folder, "README.md"), "w", encoding="utf-8"
    ) as handle:
        handle.write(
            "# Customer: late-customer\n\n"
            "- Repository: https://github.com/late/customer\n"
            "- Start date: %s-01\n"
            "- Price: %s per month\n" % (month, customers_watch.MONTHLY_PRICE)
        )
    late_reports = os.path.join(late_folder, "reports")
    os.makedirs(late_reports, exist_ok=True)
    for target in (before_previous, previous):
        with open(
            os.path.join(late_reports, target + ".md"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                "# Monthly report for late/customer - %s\n" % target
            )
    state = payment_ledger.customer_arrears(
        late_root, "late-customer", month
    )
    if state["months"]:
        raise AssertionError(
            "later-active customer owes before its start date: %r"
            % (state["months"],)
        )
    return before_previous, previous


def _dispatch_paths(customers_dir, repository, date):
    _folder, markdown_path, json_path = customer_dispatch.report_paths(
        customers_dir, repository, date
    )
    return markdown_path, json_path


def rehearse(
    month=None,
    keep=False,
    now=None,
    temp_dir=None,
    step_timeout=rehearsal_safety.DEFAULT_STEP_TIMEOUT,
):
    """Run the customer rehearsal and return its outcome."""
    chosen = (
        default_month(now)
        if month is None
        else check_money_cycle.parse_month(month)
    )
    rehearsal_safety.validate_step_timeout(step_timeout)
    temp_dir = _make_temp_dir(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)
    timeout_token = rehearsal_safety.push_step_timeout(step_timeout)
    store_token = rehearsal_safety.push_store_dir(
        os.path.join(temp_dir, "customers")
    )
    lines = []
    issue_client = FakeIssueClient()
    repo_client = FakeRepoClient(_fake_repositories())
    passed = True
    failed_step = None
    message = "customer rehearsal passed for %s" % chosen
    try:
        customers_dir = os.path.join(temp_dir, "customers")
        date = chosen + "-01"
        request_path = os.path.join(temp_dir, "request.json")
        baseline_path = os.path.join(temp_dir, "customer-trial.json")
        folder = os.path.join(customers_dir, CUSTOMER_FOLDER)
        example_folder = os.path.join(customers_dir, EXAMPLE_FOLDER)
        example_before = None
        arrears_months = []

        step = "add_customer_from_request"
        try:
            _write_request(request_path, "https://github.com/%s" % CUSTOMER)
            customer_trial.write_config(
                baseline_path,
                [
                    {
                        "repository": CUSTOMER,
                        "findings": 0,
                        "levels": {"high": 0, "medium": 0, "low": 0},
                    }
                ],
                date,
            )
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    request_path,
                    "--customers-dir",
                    customers_dir,
                    "--date",
                    date,
                    "--validate-repository",
                    "--refuse-existing",
                ],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if ("State: %s" % add_customer_from_request.WAITING) not in out:
                raise AssertionError(
                    "output did not say the customer waits for a first report: %s"
                    % out
                )
            _validate_added_customer(customers_dir, CUSTOMER, date)
            _validate_trial_baseline(baseline_path, CUSTOMER, date)
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "add_customer_from_request: built acme-widgets folder, index entry, "
            "README and state baseline, and trial baseline"
        )

        step = "customer_trial"
        try:
            code, out, err = _call_main(
                customer_trial.main,
                ["--config", baseline_path, "--date", date],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if "Trial passed: no repository got worse." not in out:
                raise AssertionError(
                    "trial output did not say it passed: %s"
                    % (err or out or "no output")
                )
            if "%s: now 0" % CUSTOMER not in out:
                raise AssertionError(
                    "trial output did not show one clean accepted repository"
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "customer_trial: baseline audit passed for acme/widgets with 0 findings"
        )

        step = "customer_scan"
        try:
            scan_dir = os.path.join(temp_dir, "scan")
            with _patched_scan_fetch(repo_client):
                code, out, err = _call_main(
                    customer_scan.main,
                    [CUSTOMER, "--out-dir", scan_dir, "--date", date],
                )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            expected_line = (
                "Read 1 workflow file. Found 0 findings. Worst level: None."
            )
            if expected_line not in out:
                raise AssertionError(
                    "scan output did not match the clean report: %s"
                    % (err or out or "no output")
                )
            stem = customer_scan.report_slug(CUSTOMER)
            _validate_scan_output(
                os.path.join(scan_dir, stem + ".md"),
                os.path.join(scan_dir, stem + ".json"),
                CUSTOMER,
                date,
            )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "customer_scan: report and JSON passed preview checks for acme/widgets"
        )

        step = "first_report"
        try:
            code, out, err = _call_main(
                first_report.main,
                [
                    "--repository",
                    CUSTOMER,
                    "--customers-dir",
                    customers_dir,
                    "--date",
                    date,
                ],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if "State: %s" % add_customer_from_request.READY not in out:
                raise AssertionError(
                    "first report output did not say ready to send: %s"
                    % (err or out or "no output")
                )
            state = _read_text(
                os.path.join(folder, add_customer_from_request.STATE_FILE)
            ).strip()
            if state != add_customer_from_request.READY:
                raise AssertionError(
                    "customer state is %r, expected %r"
                    % (state, add_customer_from_request.READY)
                )
            readme = _read_text(os.path.join(folder, "README.md"))
            for expected in (
                "- Day 1 findings: 0 findings",
                "- Last monthly report: %s" % date,
            ):
                _require(readme, expected, "customer README after first report")
            _validate_index_state(
                customers_dir, CUSTOMER, add_customer_from_request.READY
            )
            _validate_first_report_output(
                os.path.join(folder, first_report.REPORT_FILE), CUSTOMER
            )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "first_report: wrote FIRST-REPORT.md, state ready to send, and preview checks passed"
        )

        step = "customer_dispatch"
        dispatch_md, dispatch_json = _dispatch_paths(
            customers_dir, CUSTOMER, date
        )
        try:
            _write_example_customer(example_folder, date)
            example_before = _snapshot_tree(example_folder)
            repo_calls_before = len(repo_client.calls)
            repo_gets_before = len(repo_client.get_calls)
            code, out, err = _call_main(
                customer_dispatch.main,
                [
                    "--monthly",
                    "--customers-dir",
                    customers_dir,
                    "--date",
                    date,
                ],
                client=repo_client,
                runner=NoCommitRunner(),
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            expected_line = (
                "Repository: %s. Findings: 0. Worst level: None." % CUSTOMER
            )
            if expected_line not in out:
                raise AssertionError(
                    "dispatch output did not match the clean report: %s"
                    % (err or out or "no output")
                )
            _validate_dispatch_output(dispatch_md, dispatch_json, CUSTOMER, date)
            dispatch_mail = os.path.splitext(dispatch_md)[0] + "-mail.txt"
            dispatch_report_rel = "customers/%s/reports/%s" % (
                CUSTOMER_FOLDER,
                os.path.basename(dispatch_md),
            )
            _validate_mail(
                dispatch_mail,
                CUSTOMER,
                chosen,
                customers_watch.MONTHLY_PRICE,
                dispatch_report_rel,
            )
            readme = _read_text(os.path.join(folder, "README.md"))
            _require(
                readme,
                "- Last monthly report: %s" % date,
                "customer README after monthly pass",
            )
            if os.path.exists(os.path.join(example_folder, "reports")):
                raise AssertionError("customer_dispatch wrote an EXAMPLE- report")
            if _snapshot_tree(example_folder) != example_before:
                raise AssertionError("customer_dispatch changed the EXAMPLE- folder")
            if EXAMPLE_REPOSITORY in repo_client.calls[repo_calls_before:]:
                raise AssertionError("customer_dispatch scanned the EXAMPLE- folder")
            for path in repo_client.get_calls[repo_gets_before:]:
                if EXAMPLE_REPOSITORY in path:
                    raise AssertionError(
                        "customer_dispatch read the EXAMPLE- repository"
                    )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "customer_dispatch: first monthly pass wrote report, mail body, and JSON for acme/widgets"
        )

        step = "arrears_history"
        try:
            arrears_months = _seed_arrears_history(
                customers_dir,
                CUSTOMER_FOLDER,
                CUSTOMER,
                chosen,
                temp_dir,
            )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "arrears_history: wrote earlier reports %s and %s; a later-active "
            "customer owes nothing before its start date"
            % (arrears_months[0], arrears_months[1])
        )

        step = "customers_watch"
        monthly_md = os.path.join(folder, "reports", chosen + ".md")
        monthly_json = os.path.join(folder, "reports", chosen + ".json")
        monthly_mail = os.path.join(folder, "reports", chosen + "-mail.txt")
        previous_report = arrears_months[1] if arrears_months else None
        try:
            repo_calls_before = len(repo_client.calls)
            code, out, err = _call_main(
                customers_watch.main,
                ["--customers-dir", customers_dir, "--date", date],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            _validate_monthly_output(
                monthly_md,
                monthly_json,
                CUSTOMER,
                chosen,
                date,
                previous_month=previous_report,
            )
            monthly_report_rel = "customers/%s/reports/%s.md" % (
                CUSTOMER_FOLDER,
                chosen,
            )
            _validate_mail(
                monthly_mail,
                CUSTOMER,
                chosen,
                customers_watch.MONTHLY_PRICE,
                monthly_report_rel,
            )
            if EXAMPLE_FOLDER in out or EXAMPLE_REPOSITORY in out:
                raise AssertionError("customers_watch output mentions EXAMPLE-")
            if os.path.exists(os.path.join(example_folder, "reports")):
                raise AssertionError("customers_watch wrote an EXAMPLE- report")
            if _snapshot_tree(example_folder) != example_before:
                raise AssertionError("customers_watch changed the EXAMPLE- folder")
            if EXAMPLE_REPOSITORY in repo_client.calls[repo_calls_before:]:
                raise AssertionError("customers_watch scanned the EXAMPLE- folder")
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "customers_watch: wrote monthly report, mail body, and JSON for 1 customer for %s"
            % chosen
        )

        step = "owner_dues"
        try:
            before = {
                issue.get("number")
                for issue in issue_client.issues
                if isinstance(issue, dict)
            }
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
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            dues_issue = _validate_owner_dues_issue(
                chosen,
                _new_issues(issue_client, before),
                CUSTOMER_FOLDER,
                arrears_months=arrears_months,
            )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "owner_dues: opened issue #%s for 1 customer with marker %s for %s"
            % (dues_issue.get("number"), owner_dues.MARKER % chosen, chosen)
        )

        step = "check_money_cycle"
        try:
            before_count = len(issue_client.issues)
            code, out, err = _call_main(
                check_money_cycle.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                ],
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if len(issue_client.issues) != before_count:
                raise AssertionError(
                    "money cycle opened an issue for a clean month: %s" % chosen
                )
            expected_line = (
                "Money cycle for %s is complete. No issue opened." % chosen
            )
            if expected_line not in out:
                raise AssertionError(
                    "output did not say the month is complete: %s"
                    % (err or out or "no output")
                )
            issues = check_money_cycle.list_issues(issue_client, REPO)
            dues_issue = check_money_cycle.find_marker_issue(
                issues, owner_dues.MARKER % chosen
            )
            if dues_issue is None:
                raise AssertionError(
                    "owner dues issue for %s is missing" % chosen
                )
            customers = owner_dues.list_customers(customers_dir)
            if customers != [CUSTOMER_FOLDER]:
                raise AssertionError(
                    "real customer folders are %r, expected %r"
                    % (customers, [CUSTOMER_FOLDER])
                )
            gaps = check_money_cycle.find_gaps(
                customers_dir, chosen, customers, True, dues_issue=dues_issue
            )
            if gaps:
                raise AssertionError(
                    "money cycle found gaps: %s" % "; ".join(gaps)
                )
            checks = check_money_cycle.customer_checks(
                customers_dir, chosen, CUSTOMER_FOLDER
            )
            for kind in ("report", "json", "mail"):
                if checks[kind]:
                    raise AssertionError(
                        "customer %s %s check failed: %s"
                        % (CUSTOMER_FOLDER, kind, "; ".join(checks[kind]))
                    )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "check_money_cycle: no gaps for %s; one customer report, JSON, mail body, and dues details pass"
            % chosen
        )

        step = "money_summary"
        try:
            before = {
                issue.get("number")
                for issue in issue_client.issues
                if isinstance(issue, dict)
            }
            code, out, err = _call_main(
                money_summary.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                ],
                client=issue_client,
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
            summary_issue = _validate_money_summary_issue(
                chosen,
                _new_issues(issue_client, before),
                CUSTOMER_FOLDER,
                arrears_months=arrears_months,
            )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        total = owner_dues.format_amount(owner_dues.monthly_amount())
        lines.append(
            "money_summary: opened issue #%s with 1 customer, price %s, total %s for %s"
            % (
                summary_issue.get("number"),
                customers_watch.MONTHLY_PRICE,
                total,
                chosen,
            )
        )

        step = "payment_ledger"
        try:
            code, out, err = _call_main(
                record_payment.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--customer",
                    CUSTOMER_FOLDER,
                    "--month",
                    chosen,
                    "--amount",
                    payment_ledger.amount_text(),
                    "--date",
                    date,
                    "--note",
                    "rehearsal payment link ref",
                ],
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            ledger_file = payment_ledger.ledger_path(
                customers_dir, CUSTOMER_FOLDER, chosen
            )
            if not os.path.isfile(ledger_file):
                raise AssertionError("payment ledger file was not written")
            code, out, err = _call_main(
                check_money_cycle.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                    "--dry-run",
                ],
                client=issue_client,
            )
            if code == 0:
                raise AssertionError(
                    "paid month passed while the summary still said unpaid"
                )
            if "paid" not in (out + err).lower():
                raise AssertionError(
                    "paid-month refusal has no clear paid line: %s"
                    % (err or out or "no output")
                )
            before = {
                issue.get("number")
                for issue in issue_client.issues
                if isinstance(issue, dict)
            }
            code, out, err = _call_main(
                money_summary.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                ],
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if "Updated issue" not in out:
                raise AssertionError(
                    "summary did not update for the paid month: %s"
                    % (err or out or "no output")
                )
            if _new_issues(issue_client, before):
                raise AssertionError("paid month opened a second summary issue")
            updated = check_money_cycle.find_marker_issue(
                issue_client.issues, money_summary.issue_marker(chosen)
            )
            if updated is None:
                raise AssertionError("updated money summary issue is missing")
            _validate_money_summary_issue(
                chosen,
                [updated],
                CUSTOMER_FOLDER,
                paid=True,
                arrears_months=arrears_months,
            )
            code, out, err = _call_main(
                check_money_cycle.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                ],
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if "is complete. No issue opened." not in out:
                raise AssertionError(
                    "paid month did not pass the money cycle: %s"
                    % (err or out or "no output")
                )
            summary_issue = check_money_cycle.find_marker_issue(
                issue_client.issues, money_summary.issue_marker(chosen)
            )
            if summary_issue is None:
                raise AssertionError("money summary issue is missing")
            expected_total = owner_dues.format_amount(
                owner_dues.monthly_amount() * len(arrears_months)
            )
            good_total_line = (
                "Total owed from earlier months by everyone: %s."
                % expected_total
            )
            bad_body = str(summary_issue.get("body") or "").replace(
                good_total_line,
                "Total owed from earlier months by everyone: $0.00.",
            )
            if bad_body == str(summary_issue.get("body") or ""):
                raise AssertionError(
                    "summary issue has no arrears total line to break"
                )
            tampered = [
                dict(issue, body=bad_body)
                if issue.get("number") == summary_issue.get("number")
                else issue
                for issue in issue_client.issues
                if isinstance(issue, dict)
            ]
            due_for_check = check_money_cycle.find_marker_issue(
                tampered, owner_dues.MARKER % chosen
            )
            gaps = check_money_cycle.find_gaps(
                customers_dir,
                chosen,
                owner_dues.list_customers(customers_dir),
                True,
                dues_issue=due_for_check,
                issues=tampered,
            )
            if not any(
                "wrong arrears total" in gap.lower() for gap in gaps
            ):
                raise AssertionError(
                    "wrong arrears total was not a finding: %r" % (gaps,)
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "payment_ledger: covered unpaid month %s, recorded %s, and covered "
            "paid month %s; wrong arrears total was a finding"
            % (
                chosen,
                owner_dues.format_amount(owner_dues.monthly_amount()),
                chosen,
            )
        )

        step = "idempotent"
        try:
            tracked = (
                dispatch_md,
                dispatch_json,
                os.path.splitext(dispatch_md)[0] + "-mail.txt",
                monthly_md,
                monthly_json,
                monthly_mail,
            )
            files_before = {}
            for path in tracked:
                with open(path, "rb") as handle:
                    files_before[path] = handle.read()
            issues_before = [
                dict(issue)
                for issue in issue_client.issues
                if isinstance(issue, dict)
            ]

            code, out, err = _call_main(
                customer_dispatch.main,
                [
                    "--monthly",
                    "--customers-dir",
                    customers_dir,
                    "--date",
                    date,
                ],
                client=repo_client,
                runner=NoCommitRunner(),
            )
            if code != 0:
                raise AssertionError(
                    "second customer_dispatch exit code %s: %s"
                    % (code, err or out or "no output")
                )
            if "report already exists" not in out:
                raise AssertionError(
                    "second customer_dispatch did not skip the existing report: %s"
                    % (err or out or "no output")
                )

            code, out, err = _call_main(
                customers_watch.main,
                ["--customers-dir", customers_dir, "--date", date],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "second customers_watch exit code %s: %s"
                    % (code, err or out or "no output")
                )
            paid_line = customers_watch.payment_line(chosen, paid=True)
            if paid_line not in _read_text(monthly_md):
                raise AssertionError(
                    "paid month report did not change to `%s`" % paid_line
                )
            with open(monthly_json, encoding="utf-8") as handle:
                if json.load(handle).get("payment_line") != paid_line:
                    raise AssertionError(
                        "paid month JSON did not change to `%s`" % paid_line
                    )
            paid_mail = _read_text(monthly_mail)
            if paid_line not in paid_mail:
                raise AssertionError(
                    "paid month mail body did not change to `%s`" % paid_line
                )
            if customers_watch.mail_problems(chosen, paid_mail):
                raise AssertionError(
                    "paid month mail body is not ready to send: %s"
                    % "; ".join(
                        customers_watch.mail_problems(chosen, paid_mail)
                    )
                )
            for path in (monthly_md, monthly_json, monthly_mail):
                with open(path, "rb") as handle:
                    files_before[path] = handle.read()
            code, out, err = _call_main(
                customers_watch.main,
                ["--customers-dir", customers_dir, "--date", date],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "third customers_watch exit code %s: %s"
                    % (code, err or out or "no output")
                )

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
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "second owner_dues exit code %s: %s"
                    % (code, err or out or "no output")
                )
            if "already exists; no new issue opened" not in out:
                raise AssertionError(
                    "second owner_dues did not keep the first issue: %s"
                    % (err or out or "no output")
                )

            code, out, err = _call_main(
                check_money_cycle.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                ],
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "second check_money_cycle exit code %s: %s"
                    % (code, err or out or "no output")
                )

            code, out, err = _call_main(
                money_summary.main,
                [
                    "--customers-dir",
                    customers_dir,
                    "--repo",
                    REPO,
                    "--month",
                    chosen,
                ],
                client=issue_client,
            )
            if code != 0:
                raise AssertionError(
                    "second money_summary exit code %s: %s"
                    % (code, err or out or "no output")
                )
            if "already has the same summary; nothing done" not in out:
                raise AssertionError(
                    "second money_summary did not keep the first summary: %s"
                    % (err or out or "no output")
                )

            for path in tracked:
                with open(path, "rb") as handle:
                    if handle.read() != files_before[path]:
                        raise AssertionError(
                            "second monthly pass changed %s" % path
                        )
            issues_after = [
                dict(issue)
                for issue in issue_client.issues
                if isinstance(issue, dict)
            ]
            if issues_after != issues_before:
                raise AssertionError(
                    "second monthly pass changed the issues: %r"
                    % issues_after
                )
            if len(issues_after) != 2:
                raise AssertionError(
                    "expected exactly 2 issues (dues and summary), got %d"
                    % len(issues_after)
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "idempotent: second monthly pass kept the same reports and opened no duplicate issues"
        )

        lines.append(
            "example_folder: EXAMPLE-owner-repo ignored by the monthly pass; no report written"
        )

        step = "bad_request"
        try:
            refusal_dir = os.path.join(temp_dir, "refusals", "bad-request")
            bad_request = os.path.join(temp_dir, "bad-request.json")
            _write_request(bad_request, "https://gitlab.com/acme/widgets")
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    bad_request,
                    "--customers-dir",
                    refusal_dir,
                    "--date",
                    date,
                    "--validate-repository",
                ],
                client=repo_client,
            )
            if code == 0:
                raise AssertionError("bad request was accepted")
            if "Refused:" not in err:
                raise AssertionError(
                    "bad request refusal has no clear line: %s"
                    % (err or out or "no output")
                )
            if os.path.exists(refusal_dir):
                raise AssertionError(
                    "bad request created a customer folder: %s" % refusal_dir
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "bad_request: refused with a clear line; no folder or index created"
        )

        step = "no_actions"
        try:
            refusal_dir = os.path.join(temp_dir, "refusals", "no-actions")
            no_actions_request = os.path.join(temp_dir, "no-actions.json")
            _write_request(
                no_actions_request,
                "https://github.com/%s" % NO_ACTIONS_REPOSITORY,
            )
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    no_actions_request,
                    "--customers-dir",
                    refusal_dir,
                    "--date",
                    date,
                    "--validate-repository",
                ],
                client=repo_client,
            )
            if code == 0:
                raise AssertionError("repository with no Actions was accepted")
            if "Refused:" not in err or "Actions" not in err:
                raise AssertionError(
                    "no-Actions refusal has no clear line: %s"
                    % (err or out or "no output")
                )
            if os.path.exists(refusal_dir):
                raise AssertionError(
                    "no-Actions request created a customer folder: %s"
                    % refusal_dir
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "no_actions: refused acme/no-actions with no Actions; no folder created"
        )

        step = "no_tests"
        try:
            refusal_dir = os.path.join(temp_dir, "refusals", "no-tests")
            no_tests_request = os.path.join(temp_dir, "no-tests.json")
            _write_request(
                no_tests_request,
                "https://github.com/%s" % NO_TESTS_REPOSITORY,
            )
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    no_tests_request,
                    "--customers-dir",
                    refusal_dir,
                    "--date",
                    date,
                    "--validate-repository",
                ],
                client=repo_client,
            )
            if code == 0:
                raise AssertionError("repository with no test suite was accepted")
            if "Refused:" not in err or "test suite" not in err:
                raise AssertionError(
                    "no-test-suite refusal has no clear line: %s"
                    % (err or out or "no output")
                )
            if os.path.exists(refusal_dir):
                raise AssertionError(
                    "no-test-suite request created a customer folder: %s"
                    % refusal_dir
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "no_tests: refused acme/no-tests with no test suite; no folder created"
        )

        step = "compact_date_and_odd_name"
        edge_customers = os.path.join(temp_dir, "edge", "customers")
        odd_request = os.path.join(temp_dir, "odd-request.json")
        try:
            compact_date = chosen.replace("-", "") + "01"
            _write_request(
                odd_request, "https://github.com/%s" % ODD_REPOSITORY
            )
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    odd_request,
                    "--customers-dir",
                    edge_customers,
                    "--date",
                    compact_date,
                    "--validate-repository",
                ],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            _validate_added_customer(edge_customers, ODD_REPOSITORY, date)
            odd_readme = _read_text(
                os.path.join(edge_customers, ODD_FOLDER, "README.md")
            )
            _require(
                odd_readme,
                "- Start date: %s" % date,
                "odd-name customer README",
            )
            if "- Start date: %s" % compact_date in odd_readme:
                raise AssertionError("compact date was not written in full")
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "compact_date_and_odd_name: accepted %s with compact date %s as %s"
            % (ODD_REPOSITORY, compact_date, date)
        )

        step = "already_indexed"
        try:
            edge_before = _snapshot_tree(edge_customers)
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    odd_request,
                    "--customers-dir",
                    edge_customers,
                    "--date",
                    date,
                    "--validate-repository",
                    "--refuse-existing",
                ],
                client=repo_client,
            )
            if code == 0:
                raise AssertionError("repository already in the index was accepted")
            if "Refused:" not in err or "already" not in err.lower():
                raise AssertionError(
                    "already-indexed refusal has no clear line: %s"
                    % (err or out or "no output")
                )
            if _snapshot_tree(edge_customers) != edge_before:
                raise AssertionError(
                    "already-indexed refusal changed the customer folder"
                )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "already_indexed: refused %s already in the index; nothing changed"
            % ODD_REPOSITORY
        )

        for scenario in cancel_rehearsal.SCENARIO_ORDER:
            step = scenario
            try:
                line = cancel_rehearsal.run_scenario(
                    scenario, temp_dir, chosen
                )
                rehearsal_safety.validate_customer_store(customers_dir)
            except Exception as error:
                raise RehearsalError(step, _reason(error)) from error
            lines.append(line)
    except RehearsalError as error:
        passed = False
        failed_step = error.step
        message = "customer rehearsal failed at step %s: %s" % (
            error.step,
            error.message,
        )
    except Exception as error:
        passed = False
        failed_step = "rehearsal"
        message = "customer rehearsal failed at step rehearsal: %s" % _reason(
            error
        )
    finally:
        rehearsal_safety.reset_store_dir(store_token)
        rehearsal_safety.reset_step_timeout(timeout_token)
        if not keep:
            rehearsal_safety.cleanup_temp_dir(temp_dir, REPO_ROOT)
    return {
        "month": chosen,
        "passed": passed,
        "failed_step": failed_step,
        "message": message,
        "lines": lines,
        "temp_dir": temp_dir,
        "kept": bool(keep),
        "client": issue_client,
    }


def main(argv=None):
    parser = rehearsal_safety.report_safety.PlainArgumentParser(
        description="Dry-run rehearse a new customer's first month in a temp folder."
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
