#!/usr/bin/env python3
"""Adversarial tests for the money ledger and summary scripts.

All tests run in temporary folders with fake GitHub clients. No real customer
data, no network, no real mail and no real payment are used.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import cancel_customer  # noqa: E402
import check_money_cycle  # noqa: E402
import customer_cancel  # noqa: E402
import customer_dispatch  # noqa: E402
import customer_status  # noqa: E402
import customers_watch  # noqa: E402
import first_report  # noqa: E402
import money_summary  # noqa: E402
import new_customer_issue  # noqa: E402
import owner_dues  # noqa: E402
import payment_ledger  # noqa: E402
import record_payment  # noqa: E402

REPO = "KingVacua/pre-push-audit"
MONTH = "2026-12"
CUSTOMERS_NAME = "custom" + "ers"
SKIP_NAMES = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}


def good_mail(folder, month=MONTH):
    repository = folder.replace("-", "/", 1) if "-" in folder else folder
    return customers_watch.render_mail(
        {
            "repository": repository,
            "month": month,
            "payment_line": customers_watch.payment_line(month),
        }
    )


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


class FakeClient:
    """Fake GitHub issues client with no network access."""

    def __init__(self, issues=None):
        self.issues = list(issues or [])
        self.posts = []
        self.patches = []
        self.comments = []

    def get(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected GET path: %s" % path)
        return list(self.issues)

    def post(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected POST path: %s" % path)
        self.posts.append((path, payload))
        if len(parts) >= 6 and parts[5] == "comments":
            self.comments.append(payload)
            return {"id": len(self.comments), "body": payload.get("body", "")}
        issue = {
            "number": 100 + len(self.posts),
            "title": payload["title"],
            "body": payload["body"],
            "state": "open",
            "assignees": payload.get("assignees", []),
            "html_url": "https://github.com/%s/issues/%d"
            % (REPO, 100 + len(self.posts)),
        }
        self.issues.append(issue)
        return issue

    def patch(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 5 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected PATCH path: %s" % path)
        self.patches.append((path, payload))
        number = int(parts[4])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return issue
        raise AssertionError("no issue #%s to update" % number)


def due_issue(month, folders, state="open", number=50):
    title = owner_dues.issue_title(month)
    lines = [
        "<!-- owner-dues:%s -->" % month,
        "# %s" % title,
        "",
        "Amount due: %s per customer." % check_money_cycle.MONTHLY_PRICE,
        "Customers: %d." % len(folders),
        "Total due: %s for %s."
        % (
            owner_dues.format_amount(owner_dues.monthly_amount() * len(folders)),
            month,
        ),
        "",
        "## Customers",
        "",
    ]
    for folder in folders:
        lines.append(
            "- `customers/%s/` - %s."
            % (folder, check_money_cycle.MONTHLY_PRICE)
        )
    return {
        "number": number,
        "title": title,
        "body": "\n".join(lines) + "\n",
        "state": state,
        "assignees": [{"login": "KingVacua"}],
        "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
    }


class MoneyHardeningBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.case_number = 0
        self.new_customers_dir()

    def new_customers_dir(self):
        self.case_number += 1
        self.customers = os.path.join(
            self.tmp.name, "case-%d" % self.case_number, "customers"
        )
        os.makedirs(self.customers)
        return self.customers

    def add_customer(
        self,
        folder,
        start="2026-12-01",
        reports=(),
        report_json='{"ok": true}\n',
        mail=True,
    ):
        path = os.path.join(self.customers, folder)
        repository = folder.replace("-", "/", 1) if "-" in folder else folder
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: %s\n\n"
                "- Repository: https://github.com/%s\n"
                "- Start date: %s\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: 0\n"
                "- Last monthly report: %s\n"
                "- Fixed: 0\n"
                % (repository, repository, start, reports[-1] + "-01" if reports else "none")
            )
        if reports:
            reports_dir = os.path.join(path, "reports")
            os.makedirs(reports_dir, exist_ok=True)
            for month in reports:
                with open(
                    os.path.join(reports_dir, month + ".md"), "w", encoding="utf-8"
                ) as handle:
                    handle.write("# Monthly report for %s - %s\n" % (repository, month))
                with open(
                    os.path.join(reports_dir, month + ".json"), "w", encoding="utf-8"
                ) as handle:
                    handle.write(report_json)
                if mail:
                    with open(
                        os.path.join(reports_dir, month + "-mail.txt"),
                        "w",
                        encoding="utf-8",
                    ) as handle:
                        handle.write(good_mail(folder, month))
        return path

    def write_ledger(self, folder, month=MONTH, data=None, filename=None):
        payments = os.path.join(self.customers, folder, "payments")
        os.makedirs(payments, exist_ok=True)
        if data is None:
            data = payment_ledger.record_document(
                folder,
                month,
                "19.77",
                month + "-05",
                "payment link reference",
            )
        path = os.path.join(payments, filename or (month + ".json"))
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(data, str):
                handle.write(data)
            else:
                json.dump(data, handle, indent=2)
                handle.write("\n")
        return path

    def write_cancel(self, folder, month=MONTH, date=None, data=None):
        path = customer_cancel.cancel_path(self.customers, folder)
        if data is None:
            data = customer_cancel.record_document(
                folder,
                month,
                date or (month + "-05"),
                "customer asked to stop",
            )
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(data, str):
                handle.write(data)
            else:
                json.dump(data, handle, indent=2)
                handle.write("\n")
        return path

    def run_main(self, function, args, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = function(list(args), **kwargs)
        return code, out.getvalue(), err.getvalue()

    def _write_text(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def record_args(self, folder="acme-widgets", **overrides):
        values = {
            "customer": folder,
            "month": MONTH,
            "amount": "19.77",
            "date": MONTH + "-05",
            "note": "payment link reference",
        }
        values.update(overrides)
        args = ["--customers-dir", self.customers]
        for key in ("customer", "month", "amount", "date", "note"):
            if values[key] is not None:
                args.extend(["--" + key, values[key]])
        for key in ("replace", "dry-run"):
            if values.get(key):
                args.append("--" + key)
        return args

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
            if values[key] is not None:
                args.extend(["--" + key, values[key]])
        for key in ("dry-run", "undo"):
            if values.get(key):
                args.append("--" + key)
        return args


class TamperedLedgerTest(MoneyHardeningBase):
    def tamper_cases(self):
        return (
            ("wrong customer", "customer must be", lambda folder, month: {"customer": "other-co"}),
            ("month mismatch", "does not match file name", lambda folder, month: {"month": "2026-11"}),
            ("negative amount", "amount must be", lambda folder, month: {"amount": "-19.77"}),
            ("non-numeric amount", "amount must be", lambda folder, month: {"amount": "nineteen"}),
            ("missing field", "missing field `note`", lambda folder, month: {"__delete__": "note"}),
            ("unknown schema", "schema_version must be 1", lambda folder, month: {"schema_version": 2}),
        )

    def test_tampered_ledger_fails_loudly_and_never_counts_as_paid(self):
        for index, (label, needle, mutate) in enumerate(self.tamper_cases()):
            with self.subTest(case=label):
                self.new_customers_dir()
                self.add_customer("acme-widgets", reports=(MONTH,))
                self.add_customer("beta-tools", reports=(MONTH,))
                self.write_ledger("beta-tools", MONTH)
                data = payment_ledger.record_document(
                    "acme-widgets", MONTH, "19.77", MONTH + "-05", "ref"
                )
                changes = mutate("acme-widgets", MONTH)
                if "__delete__" in changes:
                    del data[changes["__delete__"]]
                else:
                    data.update(changes)
                rel = CUSTOMERS_NAME + "/acme-widgets/payments/2026-12.json"
                self.write_ledger("acme-widgets", MONTH, data=data)

                records, findings = payment_ledger.scan_ledgers(self.customers)
                self.assertTrue(findings, label)
                self.assertTrue(all("\n" not in line for line in findings))
                self.assertTrue(
                    any(rel in line and needle in line for line in findings),
                    findings,
                )
                self.assertIsNone(
                    (records.get("acme-widgets") or {}).get(MONTH), label
                )

                client = FakeClient([due_issue(MONTH, ["acme-widgets", "beta-tools"])])
                code, out, err = self.run_main(
                    money_summary.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
                    client=client,
                )
                self.assertEqual(code, 1, (label, out, err))
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertIn(rel, out)
                self.assertIn(needle, out)
                self.assertTrue(client.posts)
                body = client.posts[0][1]["body"]
                self.assertIn("- `acme-widgets`: unpaid for 2026-12.", body)
                self.assertNotIn("- `acme-widgets`: paid for 2026-12", body)
                self.assertIn("Total collected for 2026-12: $19.77.", body)
                self.assertIn("Total still due for 2026-12: $19.77.", body)

                client = FakeClient([due_issue(MONTH, ["acme-widgets", "beta-tools"])])
                code, out, err = self.run_main(
                    check_money_cycle.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
                    client=client,
                )
                self.assertEqual(code, 1, (label, out, err))
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertIn(rel, out + err)
                self.assertIn(needle, out + err)

                code, out, err = self.run_main(
                    customer_status.main,
                    ["--customers-dir", self.customers, "--month", MONTH],
                )
                self.assertNotEqual(code, 0, label)
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertIn(rel, out + err)
                self.assertIn(needle, out + err)
                self.assertIn("Totals:", out)
                self.assertIn("Paid this month: 1", out)
                self.assertIn("Collected this month: $19.77", out)
                self.assertIn("Due this month: $19.77", out)

                client = FakeClient()
                code, out, err = self.run_main(
                    owner_dues.main,
                    [
                        "--customers-dir",
                        self.customers,
                        "--repo",
                        REPO,
                        "--date",
                        MONTH + "-01",
                    ],
                    client=client,
                )
                self.assertNotEqual(code, 0, label)
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertEqual(
                    len(err.strip().splitlines()), 1, (label, out, err)
                )
                self.assertIn(rel, err)
                self.assertIn(needle, err)
                self.assertEqual(client.posts, [], label)

    def test_duplicate_month_is_a_gap_and_never_counts_as_paid(self):
        self.add_customer("acme-widgets", reports=(MONTH,))
        self.add_customer("beta-tools", reports=(MONTH,))
        self.write_ledger("beta-tools", MONTH)
        self.write_ledger("acme-widgets", MONTH)
        copy_path = self.write_ledger(
            "acme-widgets",
            MONTH,
            data=payment_ledger.record_document(
                "acme-widgets", MONTH, "19.77", MONTH + "-05", "second copy"
            ),
            filename=MONTH + "-copy.json",
        )
        rel = CUSTOMERS_NAME + "/acme-widgets/payments/2026-12-copy.json"
        records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertTrue(
            any(rel in line and "duplicate ledger month" in line.lower() for line in findings),
            findings,
        )
        self.assertIsNone((records.get("acme-widgets") or {}).get(MONTH))
        self.assertTrue(os.path.isfile(copy_path))

        client = FakeClient([due_issue(MONTH, ["acme-widgets", "beta-tools"])])
        code, out, err = self.run_main(
            money_summary.main,
            ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
            client=client,
        )
        self.assertEqual(code, 1, (out, err))
        self.assertIn(rel, out)
        body = client.posts[0][1]["body"]
        self.assertIn("- `acme-widgets`: unpaid for 2026-12.", body)
        self.assertNotIn("- `acme-widgets`: paid for 2026-12", body)
        self.assertIn("Total collected for 2026-12: $19.77.", body)
        self.assertIn("Total still due for 2026-12: $19.77.", body)


class MoneyMathTest(MoneyHardeningBase):
    def test_exact_cent_math_across_customers(self):
        self.assertEqual(payment_ledger.amount_text(), "19.77")
        self.assertEqual(owner_dues.monthly_amount(), Decimal("19.77"))
        self.assertEqual(
            owner_dues.format_amount(owner_dues.monthly_amount() * 3), "$59.31"
        )
        folders = []
        for index in range(20):
            folder = "acme-widgets" if index == 0 else "widgets-%02d" % index
            self.add_customer(folder, reports=(MONTH,))
            folders.append(folder)
        for folder in folders[:3]:
            self.write_ledger(folder, MONTH)
        client = FakeClient([due_issue(MONTH, folders)])
        code, out, err = self.run_main(
            money_summary.main,
            ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
            client=client,
        )
        self.assertEqual(code, 0, (out, err))
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 20.", body)
        self.assertIn("Total due for 2026-12: $395.40.", body)
        self.assertIn("Total collected for 2026-12: $59.31.", body)
        self.assertIn("Total still due for 2026-12: $336.09.", body)
        self.assertNotIn("$59.30999", body)
        self.assertNotIn("$336.09000", body)

    def test_amount_not_exactly_monthly_price_is_refused(self):
        self.add_customer("acme-widgets")
        ledger_path = payment_ledger.ledger_path(
            self.customers, "acme-widgets", MONTH
        )
        for bad in (
            "20.00",
            "19.70",
            "19.7",
            "19",
            "19.770",
            "019.77",
            "-19.77",
            "abc",
            "$19.78",
        ):
            with self.subTest(amount=bad):
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(amount=bad)
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("amount", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertFalse(os.path.exists(ledger_path))
        code, out, err = self.run_main(
            record_payment.main, self.record_args(amount="$19.77")
        )
        self.assertEqual(code, 0, err)
        with open(ledger_path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["amount"], "19.77")

    def test_ledger_rejects_negative_and_non_numeric_amounts(self):
        for bad in ("-19.77", "nineteen", "19.770", 19.77, None):
            with self.subTest(amount=bad):
                data = payment_ledger.record_document(
                    "acme-widgets", MONTH, bad, MONTH + "-05", "ref"
                )
                reasons = payment_ledger.validate_record(
                    data, "acme-widgets", MONTH
                )
                self.assertTrue(reasons, bad)


class DateMonthTest(MoneyHardeningBase):
    def clean_month_fixture(self):
        self.add_customer("acme-widgets", reports=(MONTH,))
        return FakeClient([due_issue(MONTH, ["acme-widgets"])])

    def test_malformed_months_and_empty_month_are_refused(self):
        for bad in ("2026-13", "2026-00", "2026-1", "2026/01", "", "0000-01"):
            with self.subTest(month=bad):
                self.new_customers_dir()
                client = self.clean_month_fixture()
                code, out, err = self.run_main(
                    check_money_cycle.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--month", bad],
                    client=client,
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("month", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertEqual(client.posts, [])

                client = self.clean_month_fixture()
                code, out, err = self.run_main(
                    money_summary.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--month", bad],
                    client=client,
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("month", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertEqual(client.posts, [])

                code, out, err = self.run_main(
                    customer_status.main,
                    ["--customers-dir", self.customers, "--month", bad],
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("month", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertNotIn("Totals:", out)

                code, out, err = self.run_main(
                    record_payment.main, self.record_args(month=bad)
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("month", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertFalse(
                    os.path.exists(
                        payment_ledger.ledger_path(
                            self.customers, "acme-widgets", MONTH
                        )
                    )
                )

                code, out, err = self.run_main(
                    cancel_customer.main, self.cancel_args(month=bad)
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("month", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertFalse(
                    os.path.exists(
                        customer_cancel.cancel_path(
                            self.customers, "acme-widgets"
                        )
                    )
                )

    def test_malformed_dates_and_empty_date_are_refused(self):
        bad_dates = (
            "2026-13-01",
            "2026-00-01",
            "2026-1-1",
            "2026/01/01",
            "2026-02-30",
            "not-a-date",
            "",
        )
        for bad in bad_dates:
            with self.subTest(date=bad):
                self.new_customers_dir()
                self.clean_month_fixture()
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(date=bad)
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("date", err.lower())
                self.assertFalse(
                    os.path.exists(
                        payment_ledger.ledger_path(
                            self.customers, "acme-widgets", MONTH
                        )
                    )
                )
                code, out, err = self.run_main(
                    cancel_customer.main, self.cancel_args(date=bad)
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("date", err.lower())
                self.assertFalse(
                    os.path.exists(
                        customer_cancel.cancel_path(
                            self.customers, "acme-widgets"
                        )
                    )
                )
                client = FakeClient()
                code, out, err = self.run_main(
                    owner_dues.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--date", bad],
                    client=client,
                )
                self.assertNotEqual(code, 0, (bad, out, err))
                self.assertIn("date", err.lower())
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertEqual(client.posts, [])

    def test_dates_and_months_outside_customer_lifetime_are_refused(self):
        self.new_customers_dir()
        self.add_customer("acme-widgets", start="2026-12-10", reports=(MONTH,))
        cases = (
            ("month before start", {"month": "2026-11", "date": "2026-11-05"}, "start"),
            ("date before start", {"month": MONTH, "date": "2026-12-01"}, "start"),
        )
        for label, overrides, needle in cases:
            with self.subTest(case=label):
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(**overrides)
                )
                self.assertNotEqual(code, 0, (label, out, err))
                self.assertIn(needle, err.lower())
                self.assertFalse(
                    os.path.exists(
                        payment_ledger.ledger_path(
                            self.customers, "acme-widgets", MONTH
                        )
                    )
                )
        code, out, err = self.run_main(
            cancel_customer.main,
            self.cancel_args(month=MONTH, date="2026-12-01"),
        )
        self.assertNotEqual(code, 0, (out, err))
        self.assertIn("start", err.lower())
        self.assertFalse(
            os.path.exists(customer_cancel.cancel_path(self.customers, "acme-widgets"))
        )
        code, out, err = self.run_main(
            cancel_customer.main, self.cancel_args(month="2026-11", date="2026-12-15")
        )
        self.assertNotEqual(code, 0, (out, err))
        self.assertIn("first recorded month", err.lower())

        code, out, err = self.run_main(
            cancel_customer.main,
            self.cancel_args(month="2027-01", date="2026-12-20"),
        )
        self.assertEqual(code, 0, (out, err))
        code, out, err = self.run_main(
            record_payment.main,
            self.record_args(month="2027-01", date="2027-01-05"),
        )
        self.assertNotEqual(code, 0, (out, err))
        self.assertIn("cancel", err.lower())
        self.assertFalse(
            os.path.exists(
                payment_ledger.ledger_path(
                    self.customers, "acme-widgets", "2027-01"
                )
            )
        )

    def test_cancelled_customer_never_gets_new_dues_at_or_after_stop(self):
        self.add_customer(
            "acme-widgets",
            start="2026-10-01",
            reports=("2026-10", "2026-11", MONTH),
        )
        self.add_customer("beta-tools", start="2026-10-01", reports=("2026-10", "2026-11", MONTH))
        self.write_cancel("acme-widgets", month=MONTH, date=MONTH + "-05")
        for date in ("2026-12-01", "2027-01-01", "2027-06-01"):
            with self.subTest(date=date):
                month = date[:7]
                client = FakeClient()
                code, out, err = self.run_main(
                    owner_dues.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--date", date],
                    client=client,
                )
                self.assertEqual(code, 0, (date, out, err))
                body = client.posts[0][1]["body"] if client.posts else ""
                self.assertNotIn("acme-widgets", body)
                self.assertIn("beta-tools", body)
                self.assertIn("Customers: 1.", body)
                self.assertIn("Total due: $19.77 for %s." % month, body)

        client = FakeClient([due_issue(MONTH, ["beta-tools"])])
        code, out, err = self.run_main(
            money_summary.main,
            ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
            client=client,
        )
        self.assertEqual(code, 0, (out, err))
        body = client.posts[0][1]["body"]
        self.assertNotIn("acme-widgets", body)
        self.assertIn("beta-tools", body)
        self.assertIn("Total due for 2026-12: $19.77.", body)
        code, out, err = self.run_main(
            customer_status.main,
            ["--customers-dir", self.customers, "--month", MONTH],
        )
        self.assertEqual(code, 0, (out, err))
        self.assertIn("Folder: acme-widgets", out)
        self.assertIn("Standing: cancelled from 2026-12", out)
        self.assertIn("Due this month: $19.77", out)


class BrokenFileTest(MoneyHardeningBase):
    def valid_pair(self):
        self.add_customer("alpha-paid", reports=(MONTH,))
        self.add_customer("beta-broken", reports=(MONTH,))
        self.write_ledger("alpha-paid", MONTH)
        return FakeClient([due_issue(MONTH, ["alpha-paid", "beta-broken"])])

    def test_truncated_files_name_the_file_and_keep_other_totals(self):
        cases = (
            (
                "ledger",
                lambda: self.write_ledger(
                    "beta-broken", MONTH, data='{"schema_version": 1,'
                ),
                lambda: CUSTOMERS_NAME + "/beta-broken/payments/2026-12.json",
                "Ledger fail",
                "corrupt",
            ),
            (
                "cancel",
                lambda: self.write_cancel("beta-broken", data="{not json"),
                lambda: CUSTOMERS_NAME + "/beta-broken/cancel.json",
                "Cancel fail",
                "corrupt",
            ),
            (
                "report json",
                lambda: self._write_text(
                    os.path.join(
                        self.customers, "beta-broken", "reports", "2026-12.json"
                    ),
                    '{"findings": [',
                ),
                lambda: CUSTOMERS_NAME + "/beta-broken/reports/2026-12.json",
                "Report JSON",
                "corrupt",
            ),
        )
        for label, break_file, rel_func, marker, needle in cases:
            with self.subTest(case=label):
                self.new_customers_dir()
                client = self.valid_pair()
                break_file()
                rel = rel_func()

                code, out, err = self.run_main(
                    money_summary.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
                    client=client,
                )
                self.assertEqual(code, 1, (label, out, err))
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertIn(rel, out + err)
                self.assertIn(needle, (out + err).lower())
                body = client.posts[0][1]["body"]
                self.assertIn(marker, body)
                self.assertIn("Total collected for 2026-12: $19.77.", body)
                self.assertIn("Total still due for 2026-12: $19.77.", body)

                client = FakeClient([due_issue(MONTH, ["alpha-paid", "beta-broken"])])
                code, out, err = self.run_main(
                    check_money_cycle.main,
                    ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
                    client=client,
                )
                self.assertEqual(code, 1, (label, out, err))
                self.assertNotIn("Traceback (most recent call last)", out + err)
                self.assertIn(rel, out + err)

                code, out, err = self.run_main(
                    customer_status.main,
                    ["--customers-dir", self.customers, "--month", MONTH],
                )
                self.assertNotIn("Traceback (most recent call last)", out + err)
                if label in ("ledger", "cancel"):
                    self.assertEqual(code, 1, (label, out, err))
                    self.assertIn(rel, out + err)
                    self.assertIn("Totals:", out)
                    self.assertIn("Paid this month: 1", out)
                    self.assertIn("Collected this month: $19.77", out)
                    self.assertIn("Due this month: $19.77", out)
                else:
                    self.assertEqual(code, 0, (label, out, err))
                    self.assertIn("Collected this month: $19.77", out)
                    self.assertIn("Due this month: $19.77", out)

                client = FakeClient()
                code, out, err = self.run_main(
                    owner_dues.main,
                    [
                        "--customers-dir",
                        self.customers,
                        "--repo",
                        REPO,
                        "--date",
                        MONTH + "-01",
                    ],
                    client=client,
                )
                self.assertNotIn("Traceback (most recent call last)", out + err)
                if label in ("ledger", "cancel"):
                    self.assertNotEqual(code, 0, (label, out, err))
                    self.assertIn(rel, err)
                    self.assertEqual(client.posts, [])
                else:
                    self.assertEqual(code, 0, (label, out, err))
                    self.assertIn("Total due: $39.54 for 2026-12.", client.posts[0][1]["body"])


class WriteSafetyTest(MoneyHardeningBase):
    def test_writes_stay_inside_temp_and_nothing_is_invented(self):
        self.add_customer("acme-widgets", reports=(MONTH,))
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        before_repo = snapshot_tree(ROOT)
        before_outside = snapshot_tree(outside)
        before_customers = snapshot_tree(self.customers)

        code, out, err = self.run_main(
            record_payment.main, self.record_args(**{"dry-run": True})
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(snapshot_tree(self.customers), before_customers)

        code, out, err = self.run_main(record_payment.main, self.record_args())
        self.assertEqual(code, 0, err)
        ledger_path = payment_ledger.ledger_path(
            self.customers, "acme-widgets", MONTH
        )
        with open(ledger_path, encoding="utf-8") as handle:
            recorded = handle.read()
        with open(ledger_path, "w", encoding="utf-8") as handle:
            handle.write(recorded)
        before_duplicate = snapshot_tree(self.customers)
        code, out, err = self.run_main(
            record_payment.main, self.record_args(note="second")
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(snapshot_tree(self.customers), before_duplicate)

        code, out, err = self.run_main(
            cancel_customer.main, self.cancel_args(**{"dry-run": True})
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            snapshot_tree(self.customers), before_duplicate
        )
        code, out, err = self.run_main(cancel_customer.main, self.cancel_args())
        self.assertEqual(code, 0, err)
        cancel_path = customer_cancel.cancel_path(self.customers, "acme-widgets")
        self.assertTrue(os.path.isfile(cancel_path))

        leftovers = []
        for base, _dirs, files in os.walk(self.customers):
            for name in files:
                if name.startswith(".") and name.endswith(".tmp"):
                    leftovers.append(os.path.join(base, name))
        self.assertEqual(leftovers, [])
        self.assertEqual(snapshot_tree(ROOT), before_repo)
        self.assertEqual(snapshot_tree(outside), before_outside)
        self.assertEqual(customers_watch.MONTHLY_PRICE, "$19.77 a month")
        self.assertEqual(owner_dues.MONTHLY_PRICE, customers_watch.MONTHLY_PRICE)
        self.assertEqual(payment_ledger.amount_text(), "19.77")

    def test_read_only_money_views_write_nothing(self):
        self.add_customer("acme-widgets", reports=(MONTH,))
        before_repo = snapshot_tree(ROOT)
        before_customers = snapshot_tree(self.customers)
        code, out, err = self.run_main(
            customer_status.main,
            ["--customers-dir", self.customers, "--month", MONTH],
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(snapshot_tree(self.customers), before_customers)
        self.assertEqual(snapshot_tree(ROOT), before_repo)


class SkippedFolderMoneyPathTest(MoneyHardeningBase):
    def setUp(self):
        super().setUp()
        self.outside = self.add_customer("acme-widgets", reports=(MONTH,))
        self.own = self.add_customer("KingVacua-own-repo", reports=(MONTH,))
        self.demo = self.add_customer("demo-widgets", reports=(MONTH,))
        index_path = os.path.join(self.customers, "index.json")
        with open(index_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "updated": "2027-01-01T00:00:00Z",
                    "customers": [
                        {
                            "folder": "demo-widgets",
                            "repository": "demo/widgets",
                            "state": "ready to send",
                            "demo": True,
                            "updated": "2027-01-01T00:00:00Z",
                        }
                    ],
                },
                handle,
                indent=2,
            )
            handle.write("\n")
        for folder in ("KingVacua-own-repo", "demo-widgets"):
            self.write_ledger(folder, MONTH)
            self.write_cancel(folder, MONTH)
        self.own_before = snapshot_tree(self.own)
        self.demo_before = snapshot_tree(self.demo)

    def test_shared_filter_skips_own_and_demo_everywhere(self):
        self.assertEqual(owner_dues.list_customers(self.customers), ["acme-widgets"])
        self.assertEqual(
            set(owner_dues.skipped_folders(self.customers)),
            {"KingVacua-own-repo", "demo-widgets"},
        )
        records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertEqual(records, {})
        self.assertEqual(findings, [])
        cancels, cancel_findings = customer_cancel.scan_cancels(self.customers)
        self.assertEqual(cancels, {})
        self.assertEqual(cancel_findings, [])
        self.assertFalse(
            owner_dues.is_skipped_folder(self.customers, "acme-widgets")
        )
        self.assertTrue(
            owner_dues.is_skipped_folder(self.customers, "demo-widgets")
        )
        self.assertTrue(
            owner_dues.is_skipped_folder(
                self.customers, "KingVacua-new-repo", "KingVacua/new-repo"
            )
        )

    def test_dues_summary_and_watchdog_bill_only_the_outside_customer(self):
        client = FakeClient()
        code, out, err = self.run_main(
            owner_dues.main,
            [
                "--customers-dir",
                self.customers,
                "--repo",
                REPO,
                "--date",
                MONTH + "-01",
            ],
            client=client,
        )
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Skipped entries: 2 (demo or own-repo, not billed).", body)
        self.assertIn("acme-widgets", body)
        self.assertNotIn("KingVacua-own-repo", body)
        self.assertNotIn("demo-widgets", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)

        due = due_issue(MONTH, ["acme-widgets"])
        client = FakeClient([due])
        code, out, err = self.run_main(
            money_summary.main,
            ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
            client=client,
        )
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("acme-widgets", body)
        self.assertNotIn("KingVacua-own-repo", body)
        self.assertNotIn("demo-widgets", body)

        client = FakeClient([due_issue(MONTH, ["acme-widgets"], number=51)])
        code, out, err = self.run_main(
            check_money_cycle.main,
            ["--customers-dir", self.customers, "--repo", REPO, "--month", MONTH],
            client=client,
        )
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(client.posts, [])
        self.assertNotIn("KingVacua-own-repo", out + err)
        self.assertNotIn("demo-widgets", out + err)

        code, out, err = self.run_main(
            customer_status.main,
            ["--customers-dir", self.customers, "--month", MONTH],
        )
        self.assertEqual(code, 0, (out, err))
        self.assertIn("Customers: 1", out)
        self.assertIn("acme-widgets", out)
        self.assertNotIn("KingVacua-own-repo", out + err)
        self.assertNotIn("demo-widgets", out + err)

    def test_watch_and_dispatch_write_no_report_for_own_or_demo(self):
        scans = []

        def scan_client(repository):
            scans.append(repository)
            return [], []

        outcome = customers_watch.watch_customers(
            self.customers, scan_client, date=MONTH + "-01"
        )
        self.assertFalse(outcome["failed"], outcome)
        self.assertEqual(scans, ["acme/widgets"])
        self.assertEqual([row["folder"] for row in outcome["outcomes"]], ["acme-widgets"])
        self.assertEqual(snapshot_tree(self.own), self.own_before)
        self.assertEqual(snapshot_tree(self.demo), self.demo_before)

        class DispatchClient:
            def __init__(self):
                self.paths = []

            def get(self, path):
                self.paths.append(path)
                if path.endswith("/contents/.github/workflows"):
                    return []
                if "/contents/" in path:
                    return {}
                return {"private": False}

        dispatch_client = DispatchClient()
        dispatch = customer_dispatch.monthly_pass(
            self.customers,
            dispatch_client,
            MONTH + "-01",
            runner=type("Runner", (), {"run": lambda self, *a, **k: None})(),
        )
        self.assertFalse(dispatch["failed"], dispatch)
        self.assertEqual(len(dispatch["lines"]), 1)
        self.assertIn("acme/widgets", dispatch["lines"][0])
        self.assertTrue(dispatch_client.paths)
        self.assertTrue(
            all("acme/widgets" in path for path in dispatch_client.paths),
            dispatch_client.paths,
        )
        self.assertEqual(snapshot_tree(self.own), self.own_before)
        self.assertEqual(snapshot_tree(self.demo), self.demo_before)

    def test_payment_and_onboarding_money_paths_skip_own_and_demo(self):
        for folder in ("KingVacua-own-repo", "demo-widgets"):
            with self.subTest(folder=folder):
                folder_path = os.path.join(self.customers, folder)
                before = snapshot_tree(folder_path)
                code, out, err = self.run_main(
                    record_payment.main,
                    self.record_args(folder=folder),
                )
                self.assertNotEqual(code, 0)
                self.assertIn("not a real customer", err)
                self.assertEqual(snapshot_tree(folder_path), before)
                client = FakeClient()
                outcome = new_customer_issue.open_new_customer_issue(
                    "KingVacua/own-repo" if folder == "KingVacua-own-repo" else "demo/widgets",
                    folder,
                    "first-report.md",
                    REPO,
                    client=client,
                    customers_dir=self.customers,
                )
                self.assertEqual(outcome["action"], "none")
                self.assertEqual(client.posts, [])
                self.assertIn("no issue opened", outcome["line"])
                with self.assertRaises(first_report.FirstReportError):
                    first_report.run_first_report(
                        folder_path,
                        lambda repository: ([], []),
                        date=MONTH + "-01",
                        customers_dir=self.customers,
                    )
                self.assertEqual(snapshot_tree(folder_path), before)

        client = FakeClient()
        opened = new_customer_issue.open_new_customer_issue(
            "acme/widgets",
            "acme-widgets",
            "first-report.md",
            REPO,
            client=client,
            customers_dir=self.customers,
        )
        self.assertEqual(opened["action"], "opened")
        self.assertEqual(len(client.posts), 1)
        self.assertIn("Amount: $19.77 a month", client.posts[0][1]["body"])
        report = first_report.run_first_report(
            self.outside,
            lambda repository: ([], []),
            date=MONTH + "-01",
            customers_dir=self.customers,
        )
        self.assertTrue(os.path.isfile(report["report_path"]))

    def test_same_month_twice_opens_one_dues_issue_with_marker(self):
        client = FakeClient()
        args = [
            "--customers-dir",
            self.customers,
            "--repo",
            REPO,
            "--date",
            MONTH + "-01",
        ]
        first_code, first_out, first_err = self.run_main(owner_dues.main, args, client=client)
        self.assertEqual(first_code, 0, (first_out, first_err))
        self.assertEqual(len(client.posts), 1)
        first = client.posts[0][1]["body"]
        self.assertIn("<!-- owner-dues:2026-12 -->", first)
        self.assertNotIn("KingVacua-own-repo", first)
        self.assertNotIn("demo-widgets", first)
        second_code, second_out, second_err = self.run_main(owner_dues.main, args, client=client)
        self.assertEqual(second_code, 0, (second_out, second_err))
        self.assertEqual(len(client.posts), 1)
        self.assertIn("already exists; no new issue opened", second_out)
        self.assertEqual(len(client.issues), 1)
        self.assertEqual(client.issues[0]["title"], owner_dues.issue_title(MONTH))
        self.assertIn("<!-- owner-dues:2026-12 -->", client.issues[0]["body"])

        client.issues[0]["state"] = "closed"
        third_code, third_out, third_err = self.run_main(owner_dues.main, args, client=client)
        self.assertEqual(third_code, 0, (third_out, third_err))
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(len(client.issues), 1)
        self.assertIn("already exists; no new issue opened", third_out)


if __name__ == "__main__":
    unittest.main()
