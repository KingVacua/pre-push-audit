#!/usr/bin/env python3
"""Tests for the payment ledger, record_payment, and ledger-aware money views."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_money_cycle  # noqa: E402
import customers_watch  # noqa: E402
import money_summary  # noqa: E402
import owner_dues  # noqa: E402
import payment_ledger  # noqa: E402
import record_payment  # noqa: E402

REPO = "KingVacua/pre-push-audit"
MONTH = "2026-12"


def repo_for(folder):
    return folder.replace("-", "/", 1) if "-" in folder else folder


def good_mail(folder, month=MONTH):
    return (
        "Status: ready to send. Not sent.\n"
        "Subject: Your monthly report for %s\n\n"
        "Hello,\n\n"
        "Your monthly report for %s is ready. The report is attached.\n\n"
        "%s\n\n"
        "To cancel, reply to this email before the 1st of next month.\n\n"
        "Thank you.\n"
    ) % (month, month, customers_watch.payment_line(month))


def due_issue(month, customers, number=50):
    lines = [
        "<!-- owner-dues:%s -->" % month,
        "# Collect $19.77 from each customer for %s" % month,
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
        "title": owner_dues.issue_title(month),
        "body": "\n".join(lines) + "\n",
        "state": "open",
        "assignees": [{"login": "KingVacua"}],
    }


class FakeClient:
    def __init__(self, issues=None):
        self.issues = list(issues or [])
        self.opened = []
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
        if len(parts) >= 6 and parts[5] == "comments":
            self.comments.append(payload)
            return {"id": len(self.comments), "body": payload.get("body", "")}
        issue = {
            "number": 100 + len(self.opened),
            "title": payload["title"],
            "body": payload["body"],
            "state": "open",
            "assignees": payload.get("assignees", []),
            "html_url": "https://github.com/%s/issues/%d"
            % (REPO, 100 + len(self.opened)),
        }
        self.opened.append(payload)
        self.issues.append(issue)
        return issue

    def patch(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        number = int(parts[4])
        self.patches.append((number, payload))
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return issue
        raise AssertionError("no issue #%s" % number)


class LedgerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    def add_customer(self, folder, month=MONTH, full=True):
        path = os.path.join(self.customers, folder)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: %s\n\n"
                "- Repository: https://github.com/%s\n"
                "- Start date: %s-01\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: 0\n"
                "- Last monthly report: %s-01\n"
                "- Fixed: 0\n"
                % (repo_for(folder), repo_for(folder), month, month)
            )
        if full:
            reports = os.path.join(path, "reports")
            os.makedirs(reports, exist_ok=True)
            with open(os.path.join(reports, month + ".md"), "w", encoding="utf-8") as handle:
                handle.write("# Monthly report\n")
            with open(os.path.join(reports, month + ".json"), "w", encoding="utf-8") as handle:
                handle.write('{"ok": true}\n')
            with open(os.path.join(reports, month + "-mail.txt"), "w", encoding="utf-8") as handle:
                handle.write(good_mail(folder, month))
        return path

    def write_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")

    def write_report(self, folder, month, text="# Monthly report\n"):
        reports = os.path.join(self.customers, folder, "reports")
        os.makedirs(reports, exist_ok=True)
        with open(
            os.path.join(reports, month + ".md"), "w", encoding="utf-8"
        ) as handle:
            handle.write(text)

    def set_start_month(self, folder, month):
        path = os.path.join(self.customers, folder, "README.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = re.sub(
            r"(?m)^- Start date: .*$",
            "- Start date: %s-01" % month,
            text,
        )
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def write_record(self, folder, month=MONTH, **overrides):
        data = payment_ledger.record_document(
            folder,
            month,
            payment_ledger.amount_text(),
            month + "-05",
            "payment link reference",
        )
        data.update(overrides)
        path = payment_ledger.ledger_path(self.customers, folder, month)
        self.write_json(path, data)
        return path

    def run_main(self, function, args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = function(list(args))
        return code, out.getvalue(), err.getvalue()


class RecordPaymentTest(LedgerTestBase):
    def record_args(self, folder="acme-widgets", **overrides):
        values = {
            "customer": folder,
            "month": MONTH,
            "amount": "19.77",
            "date": "2026-12-05",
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

    def test_success_writes_documented_shape_and_prints_one_line(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main, self.record_args()
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("acme-widgets", lines[0])
        self.assertIn("2026-12", lines[0])
        self.assertIn("$19.77", lines[0])
        self.assertNotIn("card", (out + err).lower())
        self.assertNotIn("bank", (out + err).lower())
        path = payment_ledger.ledger_path(
            self.customers, "acme-widgets", MONTH
        )
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(
            data,
            {
                "schema_version": 1,
                "customer": "acme-widgets",
                "month": "2026-12",
                "amount": "19.77",
                "date": "2026-12-05",
                "note": "payment link reference",
            },
        )

    def test_compact_date_is_normalized(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main, self.record_args(date="20261205")
        )
        self.assertEqual(code, 0, err)
        with open(
            payment_ledger.ledger_path(self.customers, "acme-widgets", MONTH),
            encoding="utf-8",
        ) as handle:
            self.assertEqual(json.load(handle)["date"], "2026-12-05")

    def test_unknown_customer_is_refused(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main, self.record_args(folder="other-customer")
        )
        self.assertNotEqual(code, 0)
        self.assertIn("unknown customer", err.lower())

    def test_example_customer_is_refused(self):
        os.makedirs(os.path.join(self.customers, "EXAMPLE-owner-repo"))
        code, out, err = self.run_main(
            record_payment.main, self.record_args(folder="EXAMPLE-owner-repo")
        )
        self.assertNotEqual(code, 0)
        self.assertIn("example-", err.lower())

    def test_bad_month_is_refused(self):
        self.add_customer("acme-widgets")
        for bad in ("2026-13", "2026-1", "2026-12-01", "nope"):
            with self.subTest(month=bad):
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(month=bad)
                )
                self.assertNotEqual(code, 0)
                self.assertIn("month must be yyyy-mm", err.lower())

    def test_bad_date_is_refused(self):
        self.add_customer("acme-widgets")
        for bad in ("2026-02-30", "not-a-date", "2026-1-5"):
            with self.subTest(date=bad):
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(date=bad)
                )
                self.assertNotEqual(code, 0)
                self.assertIn("date must be yyyy-mm-dd", err.lower())

    def test_amount_must_be_exactly_the_monthly_price(self):
        self.add_customer("acme-widgets")
        for bad in ("20.00", "19.70", "19.7", "19", "$19.770", "abc"):
            with self.subTest(amount=bad):
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(amount=bad)
                )
                self.assertNotEqual(code, 0)
                self.assertIn("amount", err.lower())

    def test_dollar_sign_amount_is_accepted(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main, self.record_args(amount="$19.77")
        )
        self.assertEqual(code, 0, err)

    def test_missing_required_fields_are_refused(self):
        self.add_customer("acme-widgets")
        for field in ("customer", "month", "amount", "date", "note"):
            with self.subTest(field=field):
                code, out, err = self.run_main(
                    record_payment.main, self.record_args(**{field: None})
                )
                self.assertNotEqual(code, 0)
                self.assertIn("missing required field --%s" % field, err.lower())
        code, out, err = self.run_main(
            record_payment.main, self.record_args(note="   ")
        )
        self.assertNotEqual(code, 0)
        self.assertIn("missing required field --note", err.lower())

    def test_duplicate_is_refused_without_replace(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main,
            self.record_args(note="second payment link"),
        )
        self.assertNotEqual(code, 0)
        self.assertIn("duplicate", err.lower())
        self.assertIn("--replace", err.lower())

    def test_replace_replaces_the_record(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main,
            self.record_args(note="corrected reference", replace=True),
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Replaced", out)
        with open(
            payment_ledger.ledger_path(self.customers, "acme-widgets", MONTH),
            encoding="utf-8",
        ) as handle:
            self.assertEqual(json.load(handle)["note"], "corrected reference")

    def test_dry_run_writes_nothing(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main,
            self.record_args(**{"dry-run": True}),
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Dry run", out)
        self.assertIn("acme-widgets", out)
        self.assertIn("$19.77", out)
        self.assertFalse(
            os.path.exists(
                payment_ledger.ledger_path(
                    self.customers, "acme-widgets", MONTH
                )
            )
        )

    def test_note_is_free_text_and_copies_whitespace(self):
        self.add_customer("acme-widgets")
        code, out, err = self.run_main(
            record_payment.main,
            self.record_args(note="  link ref   ABC-123  "),
        )
        self.assertEqual(code, 0, err)
        with open(
            payment_ledger.ledger_path(self.customers, "acme-widgets", MONTH),
            encoding="utf-8",
        ) as handle:
            self.assertEqual(json.load(handle)["note"], "link ref ABC-123")


class LedgerShapeTest(LedgerTestBase):
    def valid(self):
        return payment_ledger.record_document(
            "acme-widgets",
            MONTH,
            "19.77",
            "2026-12-05",
            "ref",
        )

    def test_valid_record_has_no_reasons(self):
        self.assertEqual(
            payment_ledger.validate_record(self.valid(), "acme-widgets", MONTH),
            [],
        )

    def test_each_missing_field_is_a_reason(self):
        for field in payment_ledger.FIELDS:
            with self.subTest(field=field):
                data = self.valid()
                del data[field]
                reasons = payment_ledger.validate_record(
                    data, "acme-widgets", MONTH
                )
                self.assertTrue(
                    any("missing field" in reason for reason in reasons),
                    reasons,
                )

    def test_unexpected_field_is_a_reason(self):
        data = self.valid()
        data["card_number"] = "0000"
        reasons = payment_ledger.validate_record(
            data, "acme-widgets", MONTH
        )
        self.assertTrue(any("unexpected field" in reason for reason in reasons))

    def test_wrong_field_values_are_reasons(self):
        cases = (
            ("schema_version", 2),
            ("schema_version", "1"),
            ("schema_version", True),
            ("customer", "other-customer"),
            ("month", "2026-13"),
            ("month", "2026-11"),
            ("amount", 19.77),
            ("amount", "19.7"),
            ("amount", "20.00"),
            ("date", "20261205"),
            ("date", "2026-02-30"),
            ("note", ""),
            ("note", "   "),
            ("note", 123),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                data = self.valid()
                data[field] = value
                reasons = payment_ledger.validate_record(
                    data, "acme-widgets", MONTH
                )
                self.assertTrue(reasons, (field, value))

    def test_non_object_json_is_a_reason(self):
        reasons = payment_ledger.validate_record([], "acme-widgets", MONTH)
        self.assertIn("ledger file must be a JSON object", reasons)

    def test_scan_reads_valid_record(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets")
        records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertEqual(findings, [])
        self.assertEqual(
            records["acme-widgets"][MONTH]["amount"], "19.77"
        )

    def test_corrupt_file_is_a_finding(self):
        self.add_customer("acme-widgets")
        path = payment_ledger.ledger_path(
            self.customers, "acme-widgets", MONTH
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        _records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertTrue(any("corrupt" in item for item in findings), findings)

    def test_ledger_for_another_customer_is_a_finding(self):
        self.add_customer("acme-widgets")
        self.add_customer("ghost-customer")
        self.write_record("ghost-customer", customer="acme-widgets")
        _records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertTrue(
            any("customer must be" in item for item in findings), findings
        )

    def test_non_json_file_and_bad_filename_are_findings(self):
        self.add_customer("acme-widgets")
        payments = os.path.join(self.customers, "acme-widgets", "payments")
        os.makedirs(payments, exist_ok=True)
        with open(os.path.join(payments, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("note")
        self.write_json(
            os.path.join(payments, "2026-12-copy.json"), self.valid()
        )
        _records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertTrue(any("notes.txt" in item for item in findings), findings)
        self.assertTrue(any("2026-12-copy.json" in item for item in findings), findings)

    def test_duplicate_month_is_a_finding(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets", note="first")
        payments = os.path.join(self.customers, "acme-widgets", "payments")
        self.write_json(
            os.path.join(payments, "2026-12-copy.json"),
            payment_ledger.record_document(
                "acme-widgets", MONTH, "19.77", "2026-12-06", "second"
            ),
        )
        _records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertTrue(
            any("duplicate ledger month" in item.lower() for item in findings),
            findings,
        )

    def test_example_and_dot_folders_are_skipped(self):
        for folder in ("EXAMPLE-owner-repo", ".hidden"):
            os.makedirs(
                os.path.join(self.customers, folder, "payments")
            )
            self.write_json(
                os.path.join(
                    self.customers, folder, "payments", MONTH + ".json"
                ),
                self.valid(),
            )
        _records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertEqual(findings, [])

    def test_top_level_payments_folder_is_misplaced(self):
        os.makedirs(os.path.join(self.customers, "payments"))
        self.write_json(
            os.path.join(self.customers, "payments", MONTH + ".json"),
            self.valid(),
        )
        _records, findings = payment_ledger.scan_ledgers(self.customers)
        self.assertTrue(any("misplaced" in item for item in findings), findings)


class ArrearsTest(LedgerTestBase):
    def test_customer_arrears_lists_earlier_unpaid_months_and_total(self):
        self.add_customer("acme-widgets", month="2026-10")
        self.write_report("acme-widgets", "2026-11")
        self.write_report("acme-widgets", "2026-12")
        result = payment_ledger.customer_arrears(
            self.customers, "acme-widgets", "2026-12"
        )
        self.assertEqual(result["months"], ["2026-10", "2026-11"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["total_text"], "$39.54")
        self.assertNotIn("2026-12", result["months"])

    def test_customer_arrears_skips_a_paid_earlier_month(self):
        self.add_customer("acme-widgets", month="2026-10")
        self.write_report("acme-widgets", "2026-11")
        self.write_report("acme-widgets", "2026-12")
        self.write_record("acme-widgets", month="2026-10")
        result = payment_ledger.customer_arrears(
            self.customers, "acme-widgets", "2026-12"
        )
        self.assertEqual(result["months"], ["2026-11"])
        self.assertEqual(result["total_text"], "$19.77")

    def test_customer_arrears_excludes_months_before_start_date(self):
        self.add_customer("late-start", month="2026-12")
        self.write_report("late-start", "2026-10")
        self.write_report("late-start", "2026-11")
        result = payment_ledger.customer_arrears(
            self.customers, "late-start", "2026-12"
        )
        self.assertEqual(result["months"], [])
        self.assertEqual(result["total_text"], "$0.00")

    def test_arrears_state_sums_every_customer(self):
        self.add_customer("acme-widgets", month="2026-10")
        self.write_report("acme-widgets", "2026-11")
        self.write_report("acme-widgets", "2026-12")
        self.add_customer("beta-tools", month="2026-12")
        state = payment_ledger.arrears_state(
            self.customers, "2026-12", ["acme-widgets", "beta-tools"]
        )
        self.assertEqual(state["total_text"], "$39.54")
        self.assertEqual(state["total_months"], 2)
        self.assertEqual(
            [row["folder"] for row in state["debtors"]], ["acme-widgets"]
        )


class MoneyViewsTest(LedgerTestBase):
    def run_summary(self, client, month=MONTH):
        args = [
            "--customers-dir",
            self.customers,
            "--repo",
            REPO,
            "--month",
            month,
        ]
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = money_summary.main(args, client=client)
        return code, out.getvalue(), err.getvalue()

    def run_cycle(self, client, month=MONTH, extra=None):
        args = [
            "--customers-dir",
            self.customers,
            "--repo",
            REPO,
            "--month",
            month,
        ]
        if extra:
            args.extend(extra)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_money_cycle.main(args, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_money_summary_shows_paid_and_unpaid_lines_and_totals(self):
        self.add_customer("acme-widgets")
        self.add_customer("beta-tools")
        self.write_record("acme-widgets")
        client = FakeClient(
            [
                due_issue(
                    MONTH, ["acme-widgets", "beta-tools"], number=50
                )
            ]
        )
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 0, err)
        body = client.opened[0]["body"]
        self.assertIn("- `acme-widgets`: paid for 2026-12 ($19.77 on 2026-12-05).", body)
        self.assertIn("- `beta-tools`: unpaid for 2026-12.", body)
        self.assertIn("Total collected for 2026-12: $19.77.", body)
        self.assertIn("Total still due for 2026-12: $19.77.", body)
        self.assertIn("An unpaid customer is not a gap.", body)

    def test_money_summary_unpaid_month_is_not_a_gap(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 0, err)
        body = client.opened[0]["body"]
        self.assertIn("- `acme-widgets`: unpaid for 2026-12.", body)
        self.assertIn("Total collected for 2026-12: $0.00.", body)
        self.assertIn("Total still due for 2026-12: $19.77.", body)
        self.assertIn("An unpaid customer is not a gap.", body)

    def test_money_summary_corrupt_ledger_is_a_gap(self):
        self.add_customer("acme-widgets")
        path = payment_ledger.ledger_path(
            self.customers, "acme-widgets", MONTH
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 1)
        self.assertIn("Ledger fail", client.opened[0]["body"])
        self.assertIn("corrupt", out.lower() + err.lower())

    def test_paid_month_clean_passes_check_money_cycle(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets")
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 0, err)
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 0, err + out)
        self.assertIn("is complete. No issue opened.", out)

    def test_paid_month_missing_summary_issue_fails_check_money_cycle(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets")
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        self.assertIn("paid month 2026-12 is missing the money summary issue", (out + err).lower())

    def test_paid_month_missing_dues_issue_fails_check_money_cycle(self):
        self.add_customer("acme-widgets")
        self.write_record("acme-widgets")
        client = FakeClient()
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 1)
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        self.assertIn("paid month 2026-12 is missing the owner dues issue", (out + err).lower())

    def test_paid_month_summary_must_match_payment_facts(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 0, err)
        self.write_record("acme-widgets")
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        self.assertIn("missing the paid line", (out + err).lower())
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 0, err)
        self.assertIn("Updated issue", out)
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 0, err + out)

    def test_corrupt_ledger_fails_check_money_cycle(self):
        self.add_customer("acme-widgets")
        path = payment_ledger.ledger_path(
            self.customers, "acme-widgets", MONTH
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        self.assertIn("corrupt", (out + err).lower())

    def test_misplaced_ledger_fails_check_money_cycle(self):
        self.add_customer("acme-widgets")
        os.makedirs(os.path.join(self.customers, "payments"))
        self.write_json(
            os.path.join(self.customers, "payments", MONTH + ".json"),
            payment_ledger.record_document(
                "acme-widgets", MONTH, "19.77", "2026-12-05", "ref"
            ),
        )
        client = FakeClient([due_issue(MONTH, ["acme-widgets"])])
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        self.assertIn("misplaced", (out + err).lower())

    def test_money_summary_and_owner_dues_show_earlier_debt_lines(self):
        self.add_customer("acme-widgets")
        self.set_start_month("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-11")
        self.write_record("acme-widgets")
        self.add_customer("beta-tools")
        self.write_report("beta-tools", "2026-11")
        client = FakeClient(
            [due_issue(MONTH, ["acme-widgets", "beta-tools"])]
        )
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 0, err)
        body = client.opened[0]["body"]
        self.assertIn(
            "- `acme-widgets`: paid for 2026-12 ($19.77 on 2026-12-05).",
            body,
        )
        self.assertIn("- `beta-tools`: unpaid for 2026-12.", body)
        self.assertIn(
            "- `acme-widgets`: owes for earlier months 2026-10, "
            "2026-11; total owed $39.54.",
            body,
        )
        self.assertIn(
            "- `beta-tools`: owes for earlier months none; total owed $0.00.",
            body,
        )
        self.assertIn(
            "Total owed from earlier months by everyone: $39.54.", body
        )
        self.assertIn("not counted as late", body)
        self.assertNotIn("beta-tools`: owes for earlier months 2026-11", body)

        due_body = owner_dues.render_body(
            ["acme-widgets", "beta-tools"], MONTH, self.customers
        )
        self.assertIn("Amount due: $19.77 a month per customer.", due_body)
        self.assertIn("Total due: $39.54 for 2026-12.", due_body)
        self.assertIn(
            "- `customers/acme-widgets/`: owes for earlier months 2026-10, "
            "2026-11; total owed $39.54.",
            due_body,
        )
        self.assertIn(
            "Total owed from earlier months by everyone: $39.54.", due_body
        )
        self.assertNotIn("- `customers/beta-tools/`: owes", due_body)
        self.assertIn("reports/2026-12-mail.txt", due_body)

    def test_owner_dues_arrears_line_passes_check_money_cycle(self):
        self.add_customer("acme-widgets")
        self.set_start_month("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-11")
        client = FakeClient()
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = owner_dues.main(
                [
                    "--customers-dir",
                    self.customers,
                    "--repo",
                    REPO,
                    "--date",
                    "2026-12-01",
                ],
                client=client,
            )
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn(
            "owes for earlier months 2026-10, 2026-11; total owed $39.54.",
            client.issues[0]["body"],
        )
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 0, out + err)
        self.assertIn("is complete. No issue opened.", out)

    def test_money_summary_flags_wrong_arrears_total_in_dues_issue(self):
        self.add_customer("acme-widgets")
        self.set_start_month("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-11")
        issue = due_issue(MONTH, ["acme-widgets"])
        issue["body"] += (
            "\n## Earlier unpaid months\n\n"
            "- `customers/acme-widgets/`: owes for earlier months "
            "2026-10, 2026-11; total owed $39.54.\n"
            "Total owed from earlier months by everyone: $0.01.\n"
        )
        client = FakeClient([issue])
        code, out, err = self.run_summary(client)
        self.assertEqual(code, 1)
        self.assertIn("wrong arrears total", (out + err).lower())

    def test_check_money_cycle_flags_wrong_arrears_totals(self):
        self.add_customer("acme-widgets")
        self.set_start_month("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-11")
        cases = (
            (
                "overall",
                "Total owed from earlier months by everyone: $0.01.",
                "wrong arrears total",
            ),
            (
                "customer",
                "- `customers/acme-widgets/`: owes for earlier months "
                "2026-10, 2026-11; total owed $19.77.\n"
                "Total owed from earlier months by everyone: $39.54.",
                "wrong total owed",
            ),
        )
        for label, section, needle in cases:
            with self.subTest(label=label):
                issue = due_issue(MONTH, ["acme-widgets"])
                if label == "overall":
                    issue["body"] += (
                        "\n- `customers/acme-widgets/`: owes for earlier "
                        "months 2026-10, 2026-11; total owed $39.54.\n"
                    )
                issue["body"] += "\n" + section + "\n"
                client = FakeClient([issue])
                code, out, err = self.run_cycle(client)
                self.assertEqual(code, 1)
                self.assertIn(needle, (out + err).lower())

    def test_check_money_cycle_checks_named_arrears_months(self):
        self.add_customer("acme-widgets")
        self.set_start_month("acme-widgets", "2026-10")
        self.write_report("acme-widgets", "2026-11")
        self.write_record("acme-widgets", month="2026-11")
        issue = due_issue(MONTH, ["acme-widgets"])
        issue["body"] += (
            "\n- `customers/acme-widgets/`: owes for earlier months "
            "2026-10, 2026-11; total owed $39.54.\n"
            "Total owed from earlier months by everyone: $0.00.\n"
        )
        client = FakeClient([issue])
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        text = (out + err).lower()
        self.assertIn("no customer report", text)
        self.assertIn("ledger record exists", text)

    def test_check_money_cycle_rejects_current_month_as_arrears(self):
        self.add_customer("acme-widgets")
        issue = due_issue(MONTH, ["acme-widgets"])
        issue["body"] += (
            "\n- `customers/acme-widgets/`: owes for earlier months "
            "2026-12; total owed $19.77.\n"
            "Total owed from earlier months by everyone: $0.00.\n"
        )
        client = FakeClient([issue])
        code, out, err = self.run_cycle(client)
        self.assertEqual(code, 1)
        self.assertIn("not before 2026-12", (out + err).lower())


if __name__ == "__main__":
    unittest.main()
