#!/usr/bin/env python3
"""Temporary-folder scenarios for a customer cancellation.

The two rehearsals call these scenarios with their own temporary folder. Every
scenario uses real money and cancellation scripts against a throwaway customers
folder and a fake GitHub client. No scenario touches real customers, real
issues, real mail or real money.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import sys

sys.dont_write_bytecode = True

import cancel_customer
import check_money_cycle
import customer_cancel
import customers_watch
import money_summary
import owner_dues
import payment_ledger
import record_payment
import rehearsal_safety

REPO = "KingVacua/pre-push-audit"
OWNER = "KingVacua"
SCENARIO_ORDER = (
    "cancel_after_paying",
    "cancel_while_owing",
    "cancel_before_dues",
    "bad_cancel_file",
    "cancel_undo",
)


class FakeIssueClient:
    """Small in-memory issue client for rehearsal scenarios."""

    def __init__(self):
        self.issues = []
        self.comments = []
        self.posts = []
        self._next_number = 100

    def get(self, path):
        return list(self.issues)

    def post(self, path, payload):
        self.posts.append((path, payload))
        if path.endswith("/comments"):
            comment = {
                "id": len(self.comments) + 1,
                "body": payload.get("body", ""),
            }
            self.comments.append(comment)
            return dict(comment)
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

    def patch(self, path, payload):
        number = int(path.rstrip("/").split("/")[-1])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return dict(issue)
        raise AssertionError("no issue #%s" % number)


class FakeScanClient:
    """Scan client that returns one empty workflow result."""

    def __call__(self, repository):
        return ([], [])


def _call_main(function, args, **kwargs):
    out = io.StringIO()
    err = io.StringIO()
    label = "%s.%s" % (
        getattr(function, "__module__", "step"),
        getattr(function, "__name__", "main"),
    )

    def run():
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return function(list(args), **kwargs)

    code = rehearsal_safety.call_with_timeout(
        run, rehearsal_safety.current_step_timeout(), label
    )
    return code, out.getvalue().strip(), err.getvalue().strip()


def _shift_month(month, delta):
    year, number = [int(part) for part in month.split("-")]
    index = year * 12 + (number - 1) + delta
    return "%04d-%02d" % (index // 12, index % 12 + 1)


def _repository(folder):
    return folder.replace("-", "/", 1)


def _mail(folder, month):
    return customers_watch.render_mail(
        {"month": month, "payment_line": customers_watch.payment_line(month)}
    )


def _add_customer(customers_dir, folder, start_month, report_months=()):
    path = os.path.join(customers_dir, folder)
    os.makedirs(path, exist_ok=True)
    repository = _repository(folder)
    with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as handle:
        handle.write(
            "# Customer: %s\n\n"
            "- Repository: https://github.com/%s\n"
            "- Start date: %s-01\n"
            "- Price: $19.77 per month\n"
            "- Day 1 findings: 0\n"
            "- Last monthly report: %s-01\n"
            "- Fixed: 0\n"
            % (repository, repository, start_month, start_month)
        )
    reports = os.path.join(path, "reports")
    os.makedirs(reports, exist_ok=True)
    for month in report_months:
        with open(
            os.path.join(reports, month + ".md"), "w", encoding="utf-8"
        ) as handle:
            handle.write("# Monthly report for %s - %s\n" % (repository, month))
        with open(
            os.path.join(reports, month + ".json"), "w", encoding="utf-8"
        ) as handle:
            handle.write('{"findings": []}\n')
        with open(
            os.path.join(reports, month + "-mail.txt"), "w", encoding="utf-8"
        ) as handle:
            handle.write(_mail(folder, month))
    return path


def _cancel(customers_dir, folder, month, date=None, note="customer asked to stop"):
    code, out, err = _call_main(
        cancel_customer.main,
        [
            "--customers-dir",
            customers_dir,
            "--customer",
            folder,
            "--month",
            month,
            "--date",
            date or month + "-05",
            "--note",
            note,
        ],
    )
    if code != 0:
        raise AssertionError(
            "cancel script failed: %s" % (err or out or "no output")
        )
    return out


def _owner_dues(customers_dir, date, client):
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
            "owner dues failed: %s" % (err or out or "no output")
        )
    return out


def _money_summary(customers_dir, month, client):
    code, out, err = _call_main(
        money_summary.main,
        ["--customers-dir", customers_dir, "--repo", REPO, "--month", month],
        client=client,
    )
    if code != 0:
        raise AssertionError(
            "money summary failed: %s" % (err or out or "no output")
        )
    return out


def _check_cycle(customers_dir, month, client):
    return _call_main(
        check_money_cycle.main,
        ["--customers-dir", customers_dir, "--repo", REPO, "--month", month],
        client=client,
    )


def _cancel_after_paying(root, month):
    customers_dir = os.path.join(root, "customers")
    previous = _shift_month(month, -1)
    folder = "paid-co"
    _add_customer(
        customers_dir, folder, previous, (previous, month)
    )
    client = FakeIssueClient()
    for paid_month in (previous, month):
        code, out, err = _call_main(
            record_payment.main,
            [
                "--customers-dir",
                customers_dir,
                "--customer",
                folder,
                "--month",
                paid_month,
                "--amount",
                payment_ledger.amount_text(),
                "--date",
                paid_month + "-05",
                "--note",
                "rehearsal payment link ref",
            ],
        )
        if code != 0:
            raise AssertionError(
                "record payment failed: %s" % (err or out or "no output")
            )
    _owner_dues(customers_dir, previous + "-01", client)
    _money_summary(customers_dir, previous, client)
    out = _cancel(customers_dir, folder, month)
    if folder not in out or month not in out:
        raise AssertionError("cancel line did not name customer and month: %s" % out)
    record = customer_cancel.scan_cancels(customers_dir)[0].get(folder)
    if not record or record.get("month") != month:
        raise AssertionError("cancel record is missing or has the wrong stop month")
    if not os.path.isfile(
        payment_ledger.ledger_path(customers_dir, folder, month)
    ):
        raise AssertionError("cancellation deleted the payment record")
    for suffix in (".md", ".json", "-mail.txt"):
        if not os.path.isfile(
            os.path.join(customers_dir, folder, "reports", month + suffix)
        ):
            raise AssertionError("cancellation deleted a report file")
    state_before = payment_ledger.month_state(
        customers_dir, previous, [folder]
    )
    if state_before["paid"] != [folder]:
        raise AssertionError("earlier paid month no longer shows paid")
    state_stop = payment_ledger.month_state(customers_dir, month, [folder])
    if state_stop["paid"] or state_stop["customers"]:
        raise AssertionError("stop month still counts the cancelled customer")
    out = _owner_dues(customers_dir, month + "-01", client)
    if "No issue opened" not in out:
        raise AssertionError("owner dues opened an issue for a paid cancelled month")
    _money_summary(customers_dir, month, client)
    summary = check_money_cycle.find_marker_issue(
        client.issues, money_summary.issue_marker(month)
    )
    body = str((summary or {}).get("body") or "")
    if "Customers: 0." not in body or folder in body:
        raise AssertionError("money summary for the stop month still counts the customer")
    code, stdout, stderr = _check_cycle(customers_dir, month, client)
    if code != 0:
        raise AssertionError(
            "money cycle failed after a paid cancellation: %s"
            % (stderr or stdout or "no output")
        )
    return (
        "cancel_after_paying: %s cancelled from %s after paying; earlier month "
        "still shows paid and stop month excludes it" % (folder, month)
    )


def _cancel_while_owing(root, month):
    customers_dir = os.path.join(root, "customers")
    previous = _shift_month(month, -1)
    before_previous = _shift_month(previous, -1)
    folder = "owing-co"
    _add_customer(
        customers_dir, folder, before_previous, (before_previous, previous, month)
    )
    _cancel(customers_dir, folder, month)
    before = payment_ledger.customer_arrears(
        customers_dir, folder, previous
    )
    if before["months"] != [before_previous]:
        raise AssertionError(
            "earlier month no longer shows earlier debt: %r" % before
        )
    at_stop = payment_ledger.customer_arrears(customers_dir, folder, month)
    if at_stop["months"] or at_stop["total_text"] != "$0.00":
        raise AssertionError(
            "stop month still shows cancelled customer arrears: %r" % at_stop
        )
    client = FakeIssueClient()
    _owner_dues(customers_dir, previous + "-01", client)
    _money_summary(customers_dir, previous, client)
    prior_issues = [
        str(issue.get("body") or "")
        for issue in client.issues
        if issue.get("title") == money_summary.issue_title(previous)
    ]
    if not prior_issues or ("owes for earlier months %s" % before_previous) not in prior_issues[0]:
        raise AssertionError("earlier month summary lost the earlier debt line")
    out = _owner_dues(customers_dir, month + "-01", client)
    if "All customers are cancelled" not in out:
        raise AssertionError("owner dues did not say all customers are cancelled: %s" % out)
    _money_summary(customers_dir, month, client)
    summary = check_money_cycle.find_marker_issue(
        client.issues, money_summary.issue_marker(month)
    )
    body = str((summary or {}).get("body") or "")
    if "Customers: 0." not in body or folder in body:
        raise AssertionError("stop month summary still counts the owing customer")
    if "Total owed from earlier months by everyone: $0.00." not in body:
        raise AssertionError("stop month summary still carries cancelled arrears")
    return (
        "cancel_while_owing: %s cancelled from %s while owing %s; earlier "
        "month still shows the debt and stop month clears it"
        % (folder, month, before_previous)
    )


def _cancel_before_dues(root, month):
    customers_dir = os.path.join(root, "customers")
    previous = _shift_month(month, -1)
    stopped = "stopped-co"
    staying = "staying-co"
    _add_customer(customers_dir, stopped, previous, (previous,))
    _add_customer(customers_dir, staying, month, (month,))
    _cancel(customers_dir, stopped, month)
    code, out, err = _call_main(
        customers_watch.main,
        ["--customers-dir", customers_dir, "--date", month + "-01"],
        client=FakeScanClient(),
    )
    if code != 0:
        raise AssertionError(
            "customers watch failed: %s" % (err or out or "no output")
        )
    if "cancelled" not in out.lower() or stopped not in out:
        raise AssertionError("customers watch did not say the customer was skipped: %s" % out)
    if os.path.exists(
        os.path.join(customers_dir, stopped, "reports", month + ".md")
    ):
        raise AssertionError("customers watch wrote a report for a cancelled customer")
    if not os.path.isfile(
        os.path.join(customers_dir, stopped, "reports", previous + ".md")
    ):
        raise AssertionError("customers watch deleted an earlier report")
    client = FakeIssueClient()
    out = _owner_dues(customers_dir, month + "-01", client)
    dues = check_money_cycle.find_marker_issue(
        client.issues, owner_dues.MARKER % month
    )
    body = str((dues or {}).get("body") or "")
    if staying not in body or stopped in body or "Customers: 1." not in body:
        raise AssertionError("owner dues still lists the cancelled customer")
    if "Total due: $19.77 for %s." % month not in body:
        raise AssertionError("owner dues total still counts the cancelled customer")
    _money_summary(customers_dir, month, client)
    summary = check_money_cycle.find_marker_issue(
        client.issues, money_summary.issue_marker(month)
    )
    summary_body = str((summary or {}).get("body") or "")
    if staying not in summary_body or stopped in summary_body:
        raise AssertionError("money summary still lists the cancelled customer")
    if "Customers: 1." not in summary_body:
        raise AssertionError("money summary count still includes the cancelled customer")
    code, stdout, stderr = _check_cycle(customers_dir, month, client)
    if code != 0:
        raise AssertionError(
            "money cycle failed after cancelling before dues: %s"
            % (stderr or stdout or "no output")
        )
    return (
        "cancel_before_dues: %s cancelled before the %s dues run; watch, dues, "
        "summary and watchdog skip it and keep %s" % (stopped, month, staying)
    )


def _bad_cancel_file(root, month):
    customers_dir = os.path.join(root, "customers")
    folder = "bad-cancel-co"
    _add_customer(customers_dir, folder, month, (month,))
    client = FakeIssueClient()
    _owner_dues(customers_dir, month + "-01", client)
    corrupt_path = customer_cancel.cancel_path(customers_dir, folder)
    with open(corrupt_path, "w", encoding="utf-8") as handle:
        handle.write("{not json\n")
    code, out, err = _check_cycle(customers_dir, month, client)
    text = (out + "\n" + err).lower()
    if code == 0:
        raise AssertionError("money cycle accepted a corrupt cancel file")
    if "cancel" not in text or "corrupt" not in text:
        raise AssertionError("money cycle finding did not name the corrupt cancel file: %s" % text)
    code, out, err = _call_main(
        cancel_customer.main,
        [
            "--customers-dir",
            customers_dir,
            "--customer",
            folder,
            "--month",
            month,
            "--date",
            month + "-05",
            "--note",
            "try again",
        ],
    )
    if code == 0:
        raise AssertionError("cancel script overwrote a bad cancel file")
    with open(corrupt_path, encoding="utf-8") as handle:
        if handle.read() != "{not json\n":
            raise AssertionError("cancel script changed a bad cancel file")
    return (
        "bad_cancel_file: corrupt %s/cancel.json was a watchdog finding and "
        "the cancel script refused to overwrite it" % folder
    )


def _cancel_undo(root, month):
    customers_dir = os.path.join(root, "customers")
    folder = "undo-co"
    _add_customer(customers_dir, folder, month, (month,))
    out = _cancel(customers_dir, folder, month)
    path = customer_cancel.cancel_path(customers_dir, folder)
    if not os.path.isfile(path):
        raise AssertionError("cancel script did not write cancel.json")
    if folder not in out or month not in out:
        raise AssertionError("cancel line did not name customer and month: %s" % out)
    code, out, err = _call_main(
        cancel_customer.main,
        [
            "--customers-dir",
            customers_dir,
            "--customer",
            folder,
            "--undo",
            "--dry-run",
        ],
    )
    if code != 0 or not os.path.isfile(path):
        raise AssertionError(
            "dry-run undo changed the cancellation: %s" % (err or out or "no output")
        )
    code, out, err = _call_main(
        cancel_customer.main,
        [
            "--customers-dir",
            customers_dir,
            "--customer",
            folder,
            "--undo",
        ],
    )
    if code != 0:
        raise AssertionError("undo failed: %s" % (err or out or "no output"))
    if os.path.exists(path):
        raise AssertionError("undo did not remove cancel.json")
    if "Removed" not in out or folder not in out:
        raise AssertionError("undo line did not say what was removed: %s" % out)
    if not os.path.isfile(os.path.join(customers_dir, folder, "README.md")):
        raise AssertionError("undo deleted the customer folder contents")
    client = FakeIssueClient()
    _owner_dues(customers_dir, month + "-01", client)
    dues = check_money_cycle.find_marker_issue(
        client.issues, owner_dues.MARKER % month
    )
    if folder not in str((dues or {}).get("body") or ""):
        raise AssertionError("owner dues did not list the customer after undo")
    return (
        "cancel_undo: dry-run kept the record, undo removed it plainly, and "
        "%s is active for %s again" % (folder, month)
    )


def run_scenario(name, temp_dir, month):
    """Run one named cancellation scenario and return its plain line."""
    if name not in SCENARIO_ORDER:
        raise ValueError("unknown cancellation scenario: %s" % name)
    root = os.path.join(temp_dir, "cancel-%s" % name)
    os.makedirs(root, exist_ok=True)
    function = globals()["_" + name]
    return function(root, month)
