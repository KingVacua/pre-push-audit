#!/usr/bin/env python3
"""Tests for the customer money status view in scripts/customer_status.py."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_cancel  # noqa: E402
import customer_status  # noqa: E402
import money_summary  # noqa: E402
import owner_dues  # noqa: E402
import payment_ledger  # noqa: E402

MONTH = "2026-12"
CUSTOMERS_NAME = "custom" + "ers"
SKIP_NAMES = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}


def snapshot_tree(path):
    items = {}
    if not os.path.isdir(path):
        return items
    for base, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_NAMES)
        for name in sorted(files):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, path).replace(os.sep, "/")
            with open(full, "rb") as handle:
                items[rel] = handle.read()
    return items


class CustomerMoneyStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    @staticmethod
    def repo_for(folder):
        return folder.replace("-", "/", 1) if "-" in folder else folder

    def add_report(self, folder, month):
        reports = os.path.join(self.customers, folder, "reports")
        os.makedirs(reports, exist_ok=True)
        with open(
            os.path.join(reports, month + ".md"), "w", encoding="utf-8"
        ) as handle:
            handle.write("# Monthly report\n")
        repository = self.repo_for(folder)
        with open(
            os.path.join(reports, month + "-mail.txt"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                "Hello,\n\n"
                "Your monthly report for %s for %s is ready.\n\n"
                "Amount due for %s: %s.\n\n"
                "The owner will follow up with a payment link.\n\n"
                "Thank you.\n"
                % (repository, month, month, "$19.77 a month")
            )

    def add_payment(self, folder, month):
        data = payment_ledger.record_document(
            folder,
            month,
            payment_ledger.amount_text(),
            month + "-05",
            "payment link reference",
        )
        path = payment_ledger.ledger_path(self.customers, folder, month)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")

    def add_cancel(self, folder, month):
        data = customer_cancel.record_document(
            folder, month, month + "-01", "customer asked to stop"
        )
        path = customer_cancel.cancel_path(self.customers, folder)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")

    def add_customer(
        self,
        folder,
        start_month,
        reports=(),
        payments=(),
        cancel_month=None,
    ):
        repository = self.repo_for(folder)
        path = os.path.join(self.customers, folder)
        os.makedirs(path, exist_ok=True)
        last_report = reports[-1] + "-01" if reports else "none"
        with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: %s\n\n"
                "- Repository: https://github.com/%s\n"
                "- Start date: %s-01\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: 0\n"
                "- Last monthly report: %s\n"
                "- Fixed: 0\n"
                % (repository, repository, start_month, last_report)
            )
        for month in reports:
            self.add_report(folder, month)
        for month in payments:
            self.add_payment(folder, month)
        if cancel_month is not None:
            self.add_cancel(folder, cancel_month)

    def build_fixture(self):
        self.add_customer(
            "alpha-paid",
            "2026-12",
            reports=["2026-12"],
            payments=["2026-12"],
        )
        self.add_customer("beta-due", "2026-12", reports=["2026-12"])
        self.add_customer(
            "gamma-behind",
            "2026-10",
            reports=["2026-10", "2026-11", "2026-12"],
        )
        self.add_customer(
            "delta-cancel-paid",
            "2026-11",
            reports=["2026-11", "2026-12"],
            payments=["2026-12"],
            cancel_month="2026-12",
        )
        self.add_customer(
            "epsilon-cancel-behind",
            "2026-10",
            reports=["2026-10", "2026-11"],
            cancel_month="2026-12",
        )
        self.add_customer("eta-not-started", "2026-12")
        self.add_customer(
            "zeta-cancel-before-dues",
            "2026-12",
            reports=["2026-12"],
            payments=["2026-12"],
            cancel_month="2027-01",
        )
        self.add_customer(
            "EXAMPLE-owner-repo",
            "2026-12",
            reports=["2026-12"],
            payments=["2026-12"],
        )
        self.add_customer(
            ".hidden",
            "2026-12",
            reports=["2026-12"],
        )

    def run_main(self, extra):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customer_status.main(
                ["--customers-dir", self.customers] + list(extra)
            )
        return code, out.getvalue(), err.getvalue()

    def assert_block(self, out, folder, fields):
        lines = [
            "Folder: %s" % folder,
        ]
        lines.extend("%s: %s" % (key, value) for key, value in fields)
        self.assertIn("\n".join(lines), out)

    def test_blocks_and_totals_show_every_standing_and_skip_example(self):
        self.build_fixture()
        code, out, err = self.run_main(["--month", MONTH])
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertNotIn("EXAMPLE-owner-repo", out)
        self.assertNotIn(".hidden", out)
        self.assert_block(
            out,
            "alpha-paid",
            [
                ("Repository", "alpha/paid"),
                ("First month seen", "2026-12"),
                ("Last report committed", "2026-12"),
                ("Last month paid", "2026-12 ($19.77)"),
                ("Month now due", "2026-12 ($0.00)"),
                ("Standing", "paid up"),
            ],
        )
        self.assert_block(
            out,
            "beta-due",
            [
                ("Repository", "beta/due"),
                ("First month seen", "2026-12"),
                ("Last report committed", "2026-12"),
                ("Last month paid", "none"),
                ("Month now due", "2026-12 ($19.77)"),
                ("Standing", "due this month"),
            ],
        )
        self.assert_block(
            out,
            "gamma-behind",
            [
                ("Repository", "gamma/behind"),
                ("First month seen", "2026-10"),
                ("Last report committed", "2026-12"),
                ("Last month paid", "none"),
                ("Month now due", "2026-12 ($19.77)"),
                ("Standing", "behind since 2026-10"),
            ],
        )
        self.assert_block(
            out,
            "delta-cancel-paid",
            [
                ("Repository", "delta/cancel-paid"),
                ("First month seen", "2026-11"),
                ("Last report committed", "2026-12"),
                ("Last month paid", "2026-12 ($19.77)"),
                ("Month now due", "none ($0.00)"),
                ("Standing", "cancelled from 2026-12"),
            ],
        )
        self.assert_block(
            out,
            "epsilon-cancel-behind",
            [
                ("Repository", "epsilon/cancel-behind"),
                ("First month seen", "2026-10"),
                ("Last report committed", "2026-11"),
                ("Last month paid", "none"),
                ("Month now due", "none ($0.00)"),
                ("Standing", "cancelled from 2026-12"),
            ],
        )
        self.assert_block(
            out,
            "eta-not-started",
            [
                ("Repository", "eta/not-started"),
                ("First month seen", "2026-12"),
                ("Last report committed", "none"),
                ("Last month paid", "none"),
                ("Month now due", "2026-12 ($19.77)"),
                ("Standing", "not started"),
            ],
        )
        self.assert_block(
            out,
            "zeta-cancel-before-dues",
            [
                ("Repository", "zeta/cancel-before-dues"),
                ("First month seen", "2026-12"),
                ("Last report committed", "2026-12"),
                ("Last month paid", "2026-12 ($19.77)"),
                ("Month now due", "2026-12 ($0.00)"),
                ("Standing", "paid up"),
            ],
        )
        self.assertIn(
            "Totals:\n"
            "Customers: 7\n"
            "Active: 5\n"
            "Cancelled: 2\n"
            "Paid this month: 2\n"
            "Collected this month: $39.54\n"
            "Due this month: $59.31\n"
            "Behind from earlier months: $39.54",
            out,
        )

    def test_cancelled_before_later_month_dues_run(self):
        self.build_fixture()
        code, out, err = self.run_main(["--month", "2027-01"])
        self.assertEqual(code, 0, err)
        self.assert_block(
            out,
            "zeta-cancel-before-dues",
            [
                ("Repository", "zeta/cancel-before-dues"),
                ("First month seen", "2026-12"),
                ("Last report committed", "2026-12"),
                ("Last month paid", "2026-12 ($19.77)"),
                ("Month now due", "none ($0.00)"),
                ("Standing", "cancelled from 2027-01"),
            ],
        )
        self.assertIn("Standing: cancelled from 2026-12", out)
        self.assertIn("Customers: 7", out)
        self.assertIn("Active: 4", out)
        self.assertIn("Cancelled: 3", out)
        self.assertIn("Paid this month: 0", out)
        self.assertIn("Collected this month: $0.00", out)
        self.assertIn("Due this month: $79.08", out)
        self.assertIn("Behind from earlier months: $79.08", out)

    def test_totals_agree_with_money_summary_for_same_fixture(self):
        self.build_fixture()
        status = customer_status.collect_money_status(self.customers, MONTH)
        customers = owner_dues.list_customers(self.customers)
        facts = money_summary.collect_facts(
            self.customers, MONTH, customers, []
        )
        body = money_summary.render_body(MONTH, facts)
        totals = status["totals"]
        self.assertEqual(totals["active"], len(facts["customers"]))
        self.assertEqual(totals["paid_current_month"], len(facts["paid"]))
        self.assertEqual(
            totals["collected_current_month"], facts["collected"]
        )
        self.assertEqual(totals["due_current_month"], facts["still_due"])
        self.assertEqual(
            totals["behind_earlier_months"], facts["arrears_total"]
        )
        self.assertIn("Customers: %d." % totals["active"], body)
        self.assertIn(
            "Total collected for %s: %s."
            % (MONTH, totals["collected_current_month"]),
            body,
        )
        self.assertIn(
            "Total still due for %s: %s."
            % (MONTH, totals["due_current_month"]),
            body,
        )
        self.assertIn(
            "Total owed from earlier months by everyone: %s."
            % totals["behind_earlier_months"],
            body,
        )

    def test_json_shape_matches_printed_facts(self):
        self.build_fixture()
        code, out, err = self.run_main(["--month", MONTH, "--json"])
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(
            set(data), {"schema_version", "month", "customers", "totals"}
        )
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["month"], MONTH)
        self.assertEqual(
            [row["folder"] for row in data["customers"]],
            [
                "alpha-paid",
                "beta-due",
                "delta-cancel-paid",
                "epsilon-cancel-behind",
                "eta-not-started",
                "gamma-behind",
                "zeta-cancel-before-dues",
            ],
        )
        row_keys = {
            "folder",
            "repository",
            "first_month_seen",
            "last_report_committed",
            "last_month_paid",
            "last_paid_amount",
            "month_now_due",
            "amount_due",
            "standing",
        }
        for row in data["customers"]:
            self.assertEqual(set(row), row_keys)
        self.assertEqual(
            set(data["totals"]),
            {
                "customers",
                "active",
                "cancelled",
                "paid_current_month",
                "collected_current_month",
                "due_current_month",
                "behind_earlier_months",
            },
        )
        code, plain, err = self.run_main(["--month", MONTH])
        self.assertEqual(code, 0, err)
        for row in data["customers"]:
            self.assertIn("Folder: %s" % row["folder"], plain)
            self.assertIn("Repository: %s" % row["repository"], plain)
            self.assertIn("Standing: %s" % row["standing"], plain)
            self.assertIn("First month seen: %s" % (row["first_month_seen"] or "none"), plain)
            self.assertIn(
                "Last report committed: %s"
                % (row["last_report_committed"] or "none"),
                plain,
            )
            paid = "none"
            if row["last_month_paid"] is not None:
                paid = "%s (%s)" % (
                    row["last_month_paid"],
                    row["last_paid_amount"],
                )
            self.assertIn("Last month paid: %s" % paid, plain)
            due = "none (%s)" % row["amount_due"]
            if row["month_now_due"] is not None:
                due = "%s (%s)" % (row["month_now_due"], row["amount_due"])
            self.assertIn("Month now due: %s" % due, plain)
        totals = data["totals"]
        self.assertIn("Customers: %d" % totals["customers"], plain)
        self.assertIn("Active: %d" % totals["active"], plain)
        self.assertIn("Cancelled: %d" % totals["cancelled"], plain)
        self.assertIn(
            "Paid this month: %d" % totals["paid_current_month"], plain
        )
        self.assertIn(
            "Collected this month: %s" % totals["collected_current_month"],
            plain,
        )
        self.assertIn(
            "Due this month: %s" % totals["due_current_month"], plain
        )
        self.assertIn(
            "Behind from earlier months: %s"
            % totals["behind_earlier_months"],
            plain,
        )

    def test_customer_option_shows_one_and_refuses_unknown_and_example(self):
        self.build_fixture()
        code, out, err = self.run_main(
            ["--month", MONTH, "--customer", "beta-due"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("Folder: beta-due", out)
        self.assertNotIn("Folder: alpha-paid", out)
        self.assertIn("Customers: 1", out)
        self.assertIn("Active: 1", out)
        self.assertIn("Cancelled: 0", out)
        self.assertIn("Due this month: $19.77", out)
        self.assertIn("Behind from earlier months: $0.00", out)
        code, out, err = self.run_main(
            ["--month", MONTH, "--customer", "delta-cancel-paid"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Folder: delta-cancel-paid", out)
        self.assertIn("Active: 0", out)
        self.assertIn("Cancelled: 1", out)
        self.assertIn("Due this month: $0.00", out)
        for bad, needle in (
            ("ghost-customer", "unknown customer"),
            ("EXAMPLE-owner-repo", "example-"),
        ):
            with self.subTest(customer=bad):
                code, out, err = self.run_main(
                    ["--month", MONTH, "--customer", bad]
                )
                self.assertNotEqual(code, 0)
                text = out + err
                self.assertIn(needle, text.lower())
                self.assertNotIn("Traceback (most recent call last)", text)

    def test_corrupt_ledger_fails_with_file_name_and_no_traceback(self):
        self.build_fixture()
        path = os.path.join(
            self.customers, "alpha-paid", "payments", "2026-12.json"
        )
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        before = snapshot_tree(self.customers)
        code, out, err = self.run_main(["--month", MONTH])
        self.assertNotEqual(code, 0)
        text = out + err
        ledger_rel = "/".join(
            [CUSTOMERS_NAME, "alpha-paid", "payments", "2026-12.json"]
        )
        self.assertIn(ledger_rel, text)
        self.assertIn("corrupt", text.lower())
        self.assertNotIn("Traceback (most recent call last)", text)
        self.assertEqual(snapshot_tree(self.customers), before)

    def test_corrupt_cancel_file_fails_with_file_name_and_no_traceback(self):
        self.build_fixture()
        path = customer_cancel.cancel_path(self.customers, "alpha-paid")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        before = snapshot_tree(self.customers)
        code, out, err = self.run_main(["--month", MONTH])
        self.assertNotEqual(code, 0)
        text = out + err
        cancel_rel = "/".join(
            [CUSTOMERS_NAME, "alpha-paid", "cancel.json"]
        )
        self.assertIn(cancel_rel, text)
        self.assertIn("corrupt", text.lower())
        self.assertNotIn("Traceback (most recent call last)", text)
        self.assertEqual(snapshot_tree(self.customers), before)

    def test_missing_customers_folder_fails_with_path_and_no_traceback(self):
        missing = os.path.join(self.tmp.name, "missing-customers")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customer_status.main(
                ["--customers-dir", missing, "--month", MONTH]
            )
        self.assertNotEqual(code, 0)
        self.assertIn(missing, err.getvalue())
        self.assertNotIn(
            "Traceback (most recent call last)", out.getvalue() + err.getvalue()
        )

    def test_status_is_read_only(self):
        self.build_fixture()
        before_temp = snapshot_tree(self.tmp.name)
        before_repo = snapshot_tree(ROOT)
        code, out, err = self.run_main(["--month", MONTH])
        self.assertEqual(code, 0, err)
        self.assertEqual(snapshot_tree(self.tmp.name), before_temp)
        self.assertEqual(snapshot_tree(ROOT), before_repo)


if __name__ == "__main__":
    unittest.main()
