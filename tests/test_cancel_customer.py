#!/usr/bin/env python3
"""Tests for customer cancellation, the cancel script and money views."""

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import cancel_customer  # noqa: E402
import check_money_cycle  # noqa: E402
import customer_cancel  # noqa: E402
import customers_watch  # noqa: E402
import money_summary  # noqa: E402
import owner_dues  # noqa: E402
import payment_ledger  # noqa: E402

REPO = "KingVacua/pre-push-audit"
MONTH = "2026-12"


def repo_for(folder):
    return folder.replace("-", "/", 1) if "-" in folder else folder


def good_mail(folder, month):
    repository = repo_for(folder)
    return (
        "Hello,\n\n"
        "Your monthly report for %s for %s is ready. Read it in "
        "customers/%s/reports/%s.md.\n\n"
        "Amount due for %s: %s.\n\n"
        "The owner will follow up with a payment link.\n\n"
        "Thank you.\n"
    ) % (
        repository,
        month,
        folder,
        month,
        month,
        check_money_cycle.MONTHLY_PRICE,
    )


def due_issue(month, customers, number=50):
    title = owner_dues.issue_title(month)
    lines = [
        "<!-- owner-dues:%s -->" % month,
        "# %s" % title,
        "",
        "Amount due: %s per customer." % check_money_cycle.MONTHLY_PRICE,
        "Customers: %d." % len(customers),
        "Total due: %s for %s."
        % (
            owner_dues.format_amount(owner_dues.monthly_amount() * len(customers)),
            month,
        ),
        "",
        "## Customers",
        "",
    ]
    for folder in customers:
        lines.append(
            "- `customers/%s/` - %s. Mail body: `customers/%s/reports/%s-mail.txt`"
            % (folder, check_money_cycle.MONTHLY_PRICE, folder, month)
        )
    return {
        "number": number,
        "title": title,
        "body": "\n".join(lines) + "\n",
        "state": "open",
        "assignees": [{"login": "KingVacua"}],
        "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
    }


class FakeIssueClient:
    def __init__(self, issues=None):
        self.issues = list(issues or [])
        self.opened = []
        self.patches = []
        self.comments = []
        self._next_number = (
            max([99] + [int(item.get("number") or 0) for item in self.issues]) + 1
        )

    def get(self, path):
        return list(self.issues)

    def post(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 6 and parts[5] == "comments":
            self.comments.append(payload)
            return {"id": len(self.comments), "body": payload.get("body", "")}
        issue = {
            "number": self._next_number,
            "title": payload["title"],
            "body": payload["body"],
            "state": "open",
            "assignees": payload.get("assignees", []),
            "html_url": "https://github.com/%s/issues/%d"
            % (REPO, self._next_number),
        }
        self._next_number += 1
        self.opened.append(payload)
        self.issues.append(issue)
        return issue

    def patch(self, path, payload):
        number = int(path.rstrip("/").split("/")[-1])
        self.patches.append((number, payload))
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return issue
        raise AssertionError("no issue #%s" % number)


class FakeScanClient:
    def __call__(self, repository):
        return ([], [])


class CancelTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    def add_customer(
        self,
        folder,
        start_month=MONTH,
        report_months=(MONTH,),
        mail=True,
    ):
        path = os.path.join(self.customers, folder)
        os.makedirs(path, exist_ok=True)
        repository = repo_for(folder)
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
            if mail:
                with open(
                    os.path.join(reports, month + "-mail.txt"),
                    "w",
                    encoding="utf-8",
                ) as handle:
                    handle.write(good_mail(folder, month))
        return path

    def write_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")

    def write_payment(self, folder, month):
        self.write_json(
            payment_ledger.ledger_path(self.customers, folder, month),
            payment_ledger.record_document(
                folder, month, payment_ledger.amount_text(), month + "-05", "ref"
            ),
        )

    def write_cancel(self, folder, month="2026-12", **overrides):
        data = customer_cancel.record_document(
            folder, month, "2026-12-05", "customer asked to stop"
        )
        data.update(overrides)
        path = customer_cancel.cancel_path(self.customers, folder)
        self.write_json(path, data)
        return path

    def run_main(self, function, args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = function(list(args))
        return code, out.getvalue(), err.getvalue()

    def cancel_args(self, folder="acme-widgets", **overrides):
        values = {
            "customer": folder,
            "month": MONTH,
            "date": MONTH + "-05",
            "note": "customer asked to stop",
        }
        values.update(overrides)
        args = ["--customers-dir", self.customers]
        for key in ("customer", "month", "date", "note"):
            if values.get(key) is not None:
                args.extend(["--" + key, values[key]])
        if values.get("dry_run"):
            args.append("--dry-run")
        if values.get("undo"):
            args.append("--undo")
        return args

    def run_cancel(self, folder="acme-widgets", **overrides):
        return self.run_main(
            cancel_customer.main, self.cancel_args(folder, **overrides)
        )

    def run_dues(self, client, date):
        return self._run_with_client(owner_dues, client, date)

    def _run_with_client(self, function, client, date_or_month):
        out = io.StringIO()
        err = io.StringIO()
        if function is owner_dues:
            args = [
                "--customers-dir",
                self.customers,
                "--repo",
                REPO,
                "--owner",
                "KingVacua",
                "--date",
                date_or_month,
            ]
        else:
            args = [
                "--customers-dir",
                self.customers,
                "--repo",
                REPO,
                "--month",
                date_or_month,
            ]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = function.main(args, client=client)
        return code, out.getvalue(), err.getvalue()

    def run_summary(self, client, month=MONTH):
        return self._run_with_client(money_summary, client, month)

    def run_cycle(self, client, month=MONTH):
        return self._run_with_client(check_money_cycle, client, month)

    def assert_plain_refusal(self, result, needle):
        code, out, err = result
        self.assertNotEqual(code, 0, out + err)
        self.assertNotIn("Traceback (most recent call last)", out + err)
        lines = [line for line in (out + err).splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out + err)
        self.assertIn(needle.lower(), lines[0].lower())


class CancelScriptTest(CancelTestBase):
    def test_success_writes_documented_shape_and_prints_one_line(self):
        folder = self.add_customer("acme-widgets", report_months=("2026-11", "2026-12"))
        self.write_payment("acme-widgets", "2026-12")
        before = {}
        for base, _dirs, files in os.walk(folder):
            for name in files:
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    before[path] = handle.read()
        code, out, err = self.run_cancel(date="20261205")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("acme-widgets", lines[0])
        self.assertIn("2026-12", lines[0])
        path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(
            data,
            {
                "schema_version": 1,
                "customer": "acme-widgets",
                "month": "2026-12",
                "date": "2026-12-05",
                "note": "customer asked to stop",
            },
        )
        for file_path, content in before.items():
            with open(file_path, "rb") as handle:
                self.assertEqual(handle.read(), content, file_path)

    def test_dry_run_writes_nothing_and_prints_a_plain_line(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_cancel(dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(len([line for line in out.splitlines() if line.strip()]), 1)
        self.assertIn("dry run", out.lower())
        self.assertIn("acme-widgets", out)
        self.assertFalse(
            os.path.exists(customer_cancel.cancel_path(self.customers, "acme-widgets"))
        )

    def test_refuses_unknown_customer(self):
        self.add_customer("acme-widgets")
        result = self.run_cancel("ghost-co")
        self.assert_plain_refusal(result, "unknown customer")
        self.assertFalse(
            os.path.exists(customer_cancel.cancel_path(self.customers, "ghost-co"))
        )

    def test_refuses_example_folder(self):
        example = os.path.join(self.customers, "EXAMPLE-owner-repo")
        os.makedirs(example)
        result = self.run_cancel("EXAMPLE-owner-repo")
        self.assert_plain_refusal(result, "EXAMPLE-")
        self.assertFalse(
            os.path.exists(
                customer_cancel.cancel_path(self.customers, "EXAMPLE-owner-repo")
            )
        )

    def test_refuses_bad_month(self):
        self.add_customer("acme-widgets")
        for bad in ("2026-1", "2026-13", "2026-00", "202612", "2026-12-01"):
            with self.subTest(month=bad):
                result = self.run_cancel(month=bad)
                self.assert_plain_refusal(result, "month must be YYYY-MM")
                self.assertFalse(
                    os.path.exists(
                        customer_cancel.cancel_path(self.customers, "acme-widgets")
                    )
                )

    def test_refuses_bad_date_and_normalizes_compact_date(self):
        self.add_customer("acme-widgets")
        for bad in ("2026-02-30", "20261301", "not-a-date"):
            with self.subTest(date=bad):
                result = self.run_cancel(date=bad)
                self.assert_plain_refusal(result, "date must be YYYY-MM-DD")
                self.assertFalse(
                    os.path.exists(
                        customer_cancel.cancel_path(self.customers, "acme-widgets")
                    )
                )
        code, out, err = self.run_cancel(date="20261205")
        self.assertEqual(code, 0, err)
        with open(
            customer_cancel.cancel_path(self.customers, "acme-widgets"),
            encoding="utf-8",
        ) as handle:
            self.assertEqual(json.load(handle)["date"], "2026-12-05")

    def test_refuses_each_missing_field(self):
        self.add_customer("acme-widgets")
        for field in ("customer", "month", "date", "note"):
            with self.subTest(field=field):
                result = self.run_cancel(**{field: None})
                self.assert_plain_refusal(
                    result, "missing required field --%s" % field
                )
                self.assertFalse(
                    os.path.exists(
                        customer_cancel.cancel_path(self.customers, "acme-widgets")
                    )
                )
        result = self.run_cancel(note="   ")
        self.assert_plain_refusal(result, "missing required field --note")

    def test_refuses_month_before_first_recorded_month(self):
        self.add_customer("acme-widgets", start_month="2026-11", report_months=())
        result = self.run_cancel(month="2026-10")
        self.assert_plain_refusal(result, "before the customer's first recorded month")
        self.assertFalse(
            os.path.exists(customer_cancel.cancel_path(self.customers, "acme-widgets"))
        )

    def test_first_recorded_month_uses_earliest_report_and_payment(self):
        self.add_customer("acme-widgets", start_month="2026-12", report_months=())
        path = os.path.join(self.customers, "acme-widgets", "reports")
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "2026-11.md"), "w", encoding="utf-8") as handle:
            handle.write("# Earlier report\n")
        self.write_payment("acme-widgets", "2026-10")
        result = self.run_cancel(month="2026-09")
        self.assert_plain_refusal(result, "first recorded month 2026-10")
        code, out, err = self.run_cancel(month="2026-11")
        self.assertEqual(code, 0, err)

    def test_refuses_already_cancelled_for_that_month_unless_undo(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_cancel(note="first reason")
        self.assertEqual(code, 0, err)
        path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        with open(path, encoding="utf-8") as handle:
            first = handle.read()
        result = self.run_cancel(note="second reason")
        self.assert_plain_refusal(result, "already cancelled")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), first)
        code, out, err = self.run_cancel(note="second reason", undo=True)
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cancel(note="second reason")
        self.assertEqual(code, 0, err)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["note"], "second reason")

    def test_undo_removes_only_cancel_file_and_says_so_plainly(self):
        folder = self.add_customer("acme-widgets", report_months=("2026-11", "2026-12"))
        self.write_payment("acme-widgets", "2026-12")
        self.run_cancel()
        path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        self.assertTrue(os.path.isfile(path))
        code, out, err = self.run_cancel(undo=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("Removed", lines[0])
        self.assertIn("acme-widgets", lines[0])
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.isdir(folder))
        self.assertTrue(os.path.isfile(os.path.join(folder, "README.md")))
        self.assertTrue(
            os.path.isfile(
                os.path.join(folder, "reports", "2026-12.md")
            )
        )
        self.assertTrue(
            os.path.isfile(
                payment_ledger.ledger_path(self.customers, "acme-widgets", "2026-12")
            )
        )

    def test_undo_missing_record_refuses_and_dry_run_keeps_record(self):
        self.add_customer("acme-widgets")
        result = self.run_cancel(undo=True)
        self.assert_plain_refusal(result, "no cancellation record")
        self.run_cancel()
        path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        code, out, err = self.run_cancel(undo=True, dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertIn("dry run", out.lower())
        self.assertTrue(os.path.isfile(path))

    def test_cancel_path_that_is_a_directory_is_refused(self):
        folder = self.add_customer("acme-widgets")
        path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        os.makedirs(path)
        result = self.run_cancel()
        self.assert_plain_refusal(result, "already")
        self.assertTrue(os.path.isdir(path))


class CancelViewTest(CancelTestBase):
    def test_owner_dues_and_money_summary_exclude_cancelled_from_stop_and_later(self):
        self.add_customer(
            "acme-widgets",
            start_month="2026-10",
            report_months=("2026-10", "2026-11", "2026-12"),
        )
        self.add_customer(
            "beta-tools",
            start_month="2026-12",
            report_months=("2026-11", "2026-12"),
        )
        self.write_cancel("acme-widgets", "2026-12")
        self.assertEqual(
            owner_dues.list_customers_for_month(self.customers, "2026-11"),
            ["acme-widgets", "beta-tools"],
        )
        self.assertEqual(
            owner_dues.list_customers_for_month(self.customers, "2026-12"),
            ["beta-tools"],
        )
        self.assertEqual(
            payment_ledger.customer_arrears(
                self.customers, "acme-widgets", "2026-11"
            )["months"],
            ["2026-10"],
        )
        self.assertEqual(
            payment_ledger.customer_arrears(
                self.customers, "acme-widgets", "2026-12"
            )["months"],
            [],
        )
        arrears = payment_ledger.arrears_state(
            self.customers, "2026-12", ["acme-widgets", "beta-tools"]
        )
        self.assertEqual(arrears["debtors"], [])
        self.assertEqual(arrears["total_text"], "$0.00")
        month_state = payment_ledger.month_state(
            self.customers, "2026-12", ["acme-widgets", "beta-tools"]
        )
        self.assertEqual(month_state["unpaid"], ["beta-tools"])
        self.assertEqual(
            [row["folder"] for row in month_state["customers"]], ["beta-tools"]
        )

        client = FakeIssueClient()
        code, out, err = self.run_dues(client, "2026-12-01")
        self.assertEqual(code, 0, err)
        body = client.issues[0]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)
        self.assertIn("beta-tools", body)
        self.assertNotIn("acme-widgets", body)
        self.assertNotIn("owes for earlier months", body)

        code, out, err = self.run_summary(client, "2026-12")
        self.assertEqual(code, 0, err)
        summary = check_money_cycle.find_marker_issue(
            client.issues, money_summary.issue_marker("2026-12")
        )
        summary_body = summary["body"]
        self.assertIn("Customers: 1.", summary_body)
        self.assertIn("- `beta-tools`: unpaid for 2026-12.", summary_body)
        self.assertNotIn("acme-widgets", summary_body)
        self.assertIn(
            "Total owed from earlier months by everyone: $0.00.", summary_body
        )

        earlier_client = FakeIssueClient()
        code, out, err = self.run_dues(earlier_client, "2026-11-01")
        self.assertEqual(code, 0, err)
        earlier_body = earlier_client.issues[0]["body"]
        self.assertIn("acme-widgets", earlier_body)
        self.assertIn(
            "- `customers/acme-widgets/`: owes for earlier months 2026-10; "
            "total owed $19.77.",
            earlier_body,
        )
        code, out, err = self.run_summary(earlier_client, "2026-11")
        self.assertEqual(code, 0, err)
        earlier_summary = check_money_cycle.find_marker_issue(
            earlier_client.issues, money_summary.issue_marker("2026-11")
        )
        self.assertIn("acme-widgets", earlier_summary["body"])
        self.assertIn(
            "- `acme-widgets`: owes for earlier months 2026-10; total owed $19.77.",
            earlier_summary["body"],
        )

    def test_paid_cancelled_customer_not_counted_but_payment_kept(self):
        self.add_customer("acme-widgets", report_months=("2026-12",))
        self.add_customer("beta-tools", report_months=("2026-12",))
        self.write_payment("acme-widgets", "2026-12")
        self.write_cancel("acme-widgets", "2026-12")
        self.assertTrue(
            os.path.isfile(
                payment_ledger.ledger_path(self.customers, "acme-widgets", "2026-12")
            )
        )
        state = payment_ledger.month_state(
            self.customers, "2026-12", ["acme-widgets", "beta-tools"]
        )
        self.assertEqual(state["paid"], [])
        self.assertEqual(state["unpaid"], ["beta-tools"])
        self.assertEqual(state["collected_text"], "$0.00")
        client = FakeIssueClient([due_issue("2026-12", ["beta-tools"])])
        code, out, err = self.run_summary(client, "2026-12")
        self.assertEqual(code, 0, err)
        body = client.opened[0]["body"]
        self.assertNotIn("acme-widgets", body)
        self.assertIn("Customers: 1.", body)
        self.assertIn("Total collected for 2026-12: $0.00.", body)
        self.assertIn("- `beta-tools`: unpaid for 2026-12.", body)

    def test_customers_watch_skips_cancelled_from_stop_and_keeps_earlier_reports(self):
        folder = self.add_customer(
            "acme-widgets", start_month="2026-10", report_months=()
        )
        self.write_cancel("acme-widgets", "2026-11")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customers_watch.main(
                ["--customers-dir", self.customers, "--date", "2026-10-01"],
                client=FakeScanClient(),
            )
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        earlier = os.path.join(folder, "reports", "2026-10.md")
        self.assertTrue(os.path.isfile(earlier))
        with open(earlier, encoding="utf-8") as handle:
            earlier_text = handle.read()
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customers_watch.main(
                ["--customers-dir", self.customers, "--date", "2026-11-01"],
                client=FakeScanClient(),
            )
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertIn("cancelled", out.getvalue().lower())
        self.assertIn("acme-widgets", out.getvalue())
        self.assertFalse(
            os.path.exists(os.path.join(folder, "reports", "2026-11.md"))
        )
        self.assertFalse(
            os.path.exists(os.path.join(folder, "reports", "2026-11.json"))
        )
        self.assertFalse(
            os.path.exists(os.path.join(folder, "reports", "2026-11-mail.txt"))
        )
        with open(earlier, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), earlier_text)

    def test_money_summary_corrupt_cancel_is_a_gap_and_shows_cancel_fail(self):
        self.add_customer("acme-widgets", report_months=("2026-12",))
        client = FakeIssueClient([due_issue("2026-12", ["acme-widgets"])])
        path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        code, out, err = self.run_summary(client, "2026-12")
        self.assertEqual(code, 1)
        self.assertIn("Cancel fail", client.opened[0]["body"])
        self.assertIn("corrupt", (out + err).lower())

    def test_check_money_cycle_valid_cancel_and_active_customer_passes(self):
        self.add_customer("acme-widgets", report_months=("2026-12",))
        self.add_customer("beta-tools", report_months=("2026-12",))
        self.write_cancel("acme-widgets", "2026-12")
        client = FakeIssueClient([due_issue("2026-12", ["beta-tools"])])
        code, out, err = self.run_cycle(client, "2026-12")
        self.assertEqual(code, 0, out + err)
        self.assertIn("is complete. No issue opened.", out)

    def test_check_money_cycle_reports_bad_cancel_files(self):

        def corrupt():
            path = customer_cancel.cancel_path(self.customers, "acme-widgets")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{not json")

        def misplaced_top():
            self.write_json(
                os.path.join(self.customers, "cancel.json"),
                customer_cancel.record_document(
                    "acme-widgets", "2026-12", "2026-12-05", "note"
                ),
            )

        def misplaced_nested():
            self.write_json(
                os.path.join(
                    self.customers, "acme-widgets", "reports", "cancel.json"
                ),
                customer_cancel.record_document(
                    "acme-widgets", "2026-12", "2026-12-05", "note"
                ),
            )

        def unknown_customer():
            path = os.path.join(self.customers, "ghost-co", "cancel.json")
            self.write_json(
                path,
                customer_cancel.record_document(
                    "ghost-co", "2026-12", "2026-12-05", "note"
                ),
            )

        def example_folder():
            path = os.path.join(self.customers, "EXAMPLE-owner-repo", "cancel.json")
            self.write_json(
                path,
                customer_cancel.record_document(
                    "EXAMPLE-owner-repo", "2026-12", "2026-12-05", "note"
                ),
            )

        def missing_note():
            data = customer_cancel.record_document(
                "acme-widgets", "2026-12", "2026-12-05", "note"
            )
            del data["note"]
            self.write_json(
                customer_cancel.cancel_path(self.customers, "acme-widgets"),
                data,
            )

        def wrong_month():
            self.write_cancel("acme-widgets", month="2026-13")

        def wrong_date():
            self.write_cancel("acme-widgets", date="2026-02-30")

        def wrong_customer():
            self.write_cancel("acme-widgets", customer="other-co")

        def wrong_schema():
            self.write_cancel("acme-widgets", schema_version=2)

        def before_first_month():
            self.write_cancel("acme-widgets", month="2026-10")

        cases = [
            ("corrupt", corrupt, "corrupt"),
            ("misplaced top", misplaced_top, "misplaced"),
            ("misplaced nested", misplaced_nested, "misplaced"),
            ("unknown customer", unknown_customer, "belongs to unknown customer"),
            ("example folder", example_folder, "example-"),
            ("missing note", missing_note, "missing field `note`"),
            ("wrong month", wrong_month, "month must be YYYY-MM"),
            ("wrong date", wrong_date, "date"),
            ("wrong customer", wrong_customer, "customer must be"),
            ("wrong schema", wrong_schema, "schema_version must be 1"),
            ("before first month", before_first_month, "before the first recorded month"),
        ]
        for label, prepare, needle in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    self.customers = os.path.join(temp_dir, "customers")
                    os.makedirs(self.customers)
                    self.add_customer(
                        "acme-widgets",
                        start_month="2026-11",
                        report_months=("2026-12",),
                    )
                    prepare()
                    client = FakeIssueClient(
                        [due_issue("2026-12", ["acme-widgets"])]
                    )
                    code, out, err = self.run_cycle(client, "2026-12")
                    text = (out + err).lower()
                    self.assertEqual(code, 1, out + err)
                    self.assertIn("cancel file", text)
                    self.assertIn(needle.lower(), text)

    def test_check_money_cycle_early_no_customers_still_reports_misplaced_cancel(self):
        self.write_json(
            os.path.join(self.customers, "cancel.json"),
            customer_cancel.record_document(
                "acme-widgets", "2026-12", "2026-12-05", "note"
            ),
        )
        client = FakeIssueClient()
        code, out, err = self.run_cycle(client, "2026-12")
        self.assertEqual(code, 1, out + err)
        self.assertIn("misplaced", (out + err).lower())
        self.assertEqual(len(client.issues), 1)

    def test_check_money_cycle_flags_cancelled_customer_in_stop_month_issue(self):
        self.add_customer(
            "acme-widgets",
            start_month="2026-11",
            report_months=("2026-11", "2026-12"),
        )
        self.add_customer("beta-tools", report_months=("2026-12",))
        self.write_cancel("acme-widgets", "2026-12")
        due = due_issue("2026-12", ["acme-widgets", "beta-tools"])
        due["body"] += (
            "\n## Earlier unpaid months\n\n"
            "- `customers/acme-widgets/`: owes for earlier months 2026-11; "
            "total owed $19.77.\n"
            "Total owed from earlier months by everyone: $19.77.\n"
        )
        summary = {
            "number": 60,
            "title": money_summary.issue_title("2026-12"),
            "body": (
                "<!-- money-summary:2026-12 -->\n"
                "# Money summary for 2026-12\n\n"
                "Customers: 2.\n\n"
                "- `acme-widgets`: unpaid for 2026-12.\n"
                "- `beta-tools`: unpaid for 2026-12.\n\n"
                "## Earlier unpaid months\n\n"
                "- `acme-widgets`: owes for earlier months 2026-11; "
                "total owed $19.77.\n"
            ),
            "state": "open",
        }
        client = FakeIssueClient([due, summary])
        code, out, err = self.run_cycle(client, "2026-12")
        self.assertEqual(code, 1, out + err)
        text = (out + err).lower()
        self.assertIn("cancelled customer acme-widgets", text)
        self.assertIn("still listed as a customer in the owner dues issue", text)
        self.assertIn("still listed as owing in the owner dues issue", text)
        self.assertIn("still listed as owing in the money summary issue", text)
        self.assertIn("still listed in the money summary issue", text)

    def test_check_money_cycle_allows_cancelled_customer_in_earlier_month_issue(self):
        self.add_customer(
            "acme-widgets",
            start_month="2026-11",
            report_months=("2026-11",),
        )
        self.write_cancel("acme-widgets", "2026-12")
        client = FakeIssueClient([due_issue("2026-11", ["acme-widgets"])])
        code, out, err = self.run_cycle(client, "2026-11")
        self.assertEqual(code, 0, out + err)
        self.assertIn("is complete. No issue opened.", out)

    def test_check_money_cycle_paid_cancelled_customer_old_issue_is_flagged(self):
        self.add_customer("acme-widgets", report_months=("2026-12",))
        self.add_customer("beta-tools", report_months=("2026-12",))
        self.write_payment("acme-widgets", "2026-12")
        self.write_cancel("acme-widgets", "2026-12")
        old_due = due_issue("2026-12", ["acme-widgets", "beta-tools"])
        old_summary = {
            "number": 60,
            "title": money_summary.issue_title("2026-12"),
            "body": (
                "<!-- money-summary:2026-12 -->\n"
                "# Money summary for 2026-12\n\n"
                "Customers: 2.\n\n"
                "- `acme-widgets`: paid for 2026-12.\n"
                "- `beta-tools`: unpaid for 2026-12.\n"
            ),
            "state": "open",
        }
        client = FakeIssueClient([old_due, old_summary])
        code, out, err = self.run_cycle(client, "2026-12")
        self.assertEqual(code, 1, out + err)
        self.assertIn("cancelled customer acme-widgets", (out + err).lower())


if __name__ == "__main__":
    unittest.main()
