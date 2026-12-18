#!/usr/bin/env python3
"""Adversarial lifecycle hardening tests for cancellation, status and watch."""

import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import cancel_customer  # noqa: E402
import customer_cancel  # noqa: E402
import customer_status  # noqa: E402
import customers_watch  # noqa: E402
import payment_ledger  # noqa: E402

MONTH = "2026-12"
SKIP_NAMES = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}


def snapshot(root):
    """Map every file under root to its bytes, without following symlinks."""
    items = {}
    if not os.path.isdir(root):
        return items
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_NAMES)
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if os.path.islink(path):
                items[rel] = ("link", os.readlink(path))
                continue
            with open(path, "rb") as handle:
                items[rel] = handle.read()
    return items


def mail_for(month):
    return customers_watch.render_mail(
        {"month": month, "payment_line": customers_watch.payment_line(month)}
    )


class FakeScanClient:
    def __init__(self):
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        return [], []


class LifecycleHardeningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.customers = os.path.join(self.root, "customers")
        os.makedirs(self.customers)

    def add_customer(
        self,
        folder,
        start="2026-10",
        reports=("2026-12",),
        payments=(),
        full=True,
        create_reports=True,
    ):
        path = os.path.join(self.customers, folder)
        os.makedirs(path, exist_ok=True)
        if not full:
            return path
        repository = folder.replace("-", "/", 1) if "-" in folder else folder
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
                % (repository, repository, start, last_report)
            )
        reports_dir = os.path.join(path, "reports")
        if create_reports:
            os.makedirs(reports_dir, exist_ok=True)
            for month in reports:
                with open(
                    os.path.join(reports_dir, month + ".md"), "w", encoding="utf-8"
                ) as handle:
                    handle.write("# Monthly report for %s - %s\n" % (repository, month))
                with open(
                    os.path.join(reports_dir, month + ".json"), "w", encoding="utf-8"
                ) as handle:
                    handle.write('{"findings": []}\n')
                with open(
                    os.path.join(reports_dir, month + "-mail.txt"),
                    "w",
                    encoding="utf-8",
                ) as handle:
                    handle.write(mail_for(month))
        for month in payments:
            self.write_payment(folder, month)
        return path

    def write_json(self, path, data, raw=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            if raw is not None:
                handle.write(raw)
            else:
                json.dump(data, handle, indent=2)
                handle.write("\n")

    def write_payment(self, folder, month, amount=None, raw=None):
        path = payment_ledger.ledger_path(self.customers, folder, month)
        if raw is not None:
            self.write_json(path, None, raw=raw)
            return path
        data = payment_ledger.record_document(
            folder,
            month,
            payment_ledger.amount_text() if amount is None else amount,
            month + "-05",
            "payment link reference",
        )
        self.write_json(path, data)
        return path

    def run_cli(self, function, args, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = function(list(args), **kwargs)
            except SystemExit as error:
                code = error.code if isinstance(error.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def status(self, extra=()):
        return self.run_cli(
            customer_status.main,
            ["--customers-dir", self.customers, "--month", MONTH] + list(extra),
        )

    def cancel(self, folder="acme-widgets", month=MONTH, date=None, note="asked to stop", extra=()):
        args = [
            "--customers-dir",
            self.customers,
            "--customer",
            folder,
            "--month",
            month,
            "--date",
            date if date is not None else month + "-05",
            "--note",
            note,
        ]
        return self.run_cli(cancel_customer.main, args + list(extra))

    def watch(self, date="2026-12-01", client=None, extra=()):
        return self.run_cli(
            customers_watch.main,
            ["--customers-dir", self.customers, "--date", date] + list(extra),
            client=client or FakeScanClient(),
        )

    def assert_plain_error(self, result, needle=None):
        code, out, err = result
        self.assertNotEqual(code, 0, out + err)
        self.assertEqual(out, "", out)
        self.assertNotIn("Traceback (most recent call last)", out + err)
        self.assertNotIn("usage:", (out + err).lower())
        self.assertNotIn("usage:", (out + err).lower())
        lines = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        if needle is not None:
            self.assertIn(needle.lower(), lines[0].lower())
        return lines[0]

    def test_bad_customer_names_refused_without_listing_or_writes(self):
        self.add_customer("good-co")
        self.add_customer("naïve customer")
        os.makedirs(os.path.join(self.root, "escape"), exist_ok=True)
        before = snapshot(self.root)
        names = ["", "../escape", "a/b", "..", "naïve customer", "space customer", "ghost-co"]
        for name in names:
            with self.subTest(command="cancel", name=name):
                self.assert_plain_error(self.cancel(folder=name))
                self.assertEqual(snapshot(self.root), before)
            with self.subTest(command="status", name=name):
                args = [
                    "--customers-dir",
                    self.customers,
                    "--month",
                    MONTH,
                    "--customer",
                    name,
                ]
                self.assert_plain_error(
                    self.run_cli(customer_status.main, args)
                )
                self.assertEqual(snapshot(self.root), before)

    @mock.patch("urllib.request.urlopen", side_effect=AssertionError("network call"))
    @mock.patch("socket.create_connection", side_effect=AssertionError("network call"))
    def test_symlink_outside_customers_is_not_followed(self, *_network):
        self.add_customer("good-co")
        outside = os.path.join(self.root, "outside")
        os.makedirs(os.path.join(outside, "reports"))
        with open(os.path.join(outside, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: outside/repo\n\n"
                "- Repository: https://github.com/outside/repo\n"
                "- Start date: 2026-12-01\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: 0\n"
                "- Last monthly report: none\n"
                "- Fixed: 0\n"
            )
        link = os.path.join(self.customers, "escape-link")
        os.symlink(outside, link)
        before_outside = snapshot(outside)
        before_all = snapshot(self.root)

        code, out, err = self.status()
        self.assertNotEqual(code, 0, out + err)
        self.assertNotIn("Traceback (most recent call last)", out + err)
        self.assertIn("Folder: good-co", out)
        self.assertIn("escape-link", err)
        self.assertIn("Error:", err)
        self.assertEqual(snapshot(outside), before_outside)
        self.assertEqual(snapshot(self.root), before_all)

        self.assert_plain_error(self.cancel(folder="escape-link"))
        self.assertEqual(snapshot(outside), before_outside)
        self.assertEqual(snapshot(self.root), before_all)

        self.assert_plain_error(
            self.status(extra=["--customer", "escape-link"])
        )
        self.assertEqual(snapshot(outside), before_outside)

        code, out, err = self.watch()
        self.assertNotEqual(code, 0, out + err)
        self.assertNotIn("Traceback (most recent call last)", out + err)
        self.assertIn("Error:", err)
        self.assertIn("escape-link", err)
        self.assertTrue(
            os.path.isfile(
                os.path.join(
                    self.customers, "good-co", "reports", "2026-12.md"
                )
            )
        )
        self.assertEqual(snapshot(outside), before_outside)

    def _make_bad_ledger_case(self, case):
        self.add_customer("good-co", start=MONTH, reports=(MONTH,))
        folder = "bad-co"
        self.add_customer(folder, start=MONTH, reports=(MONTH,))
        payments = os.path.join(self.customers, folder, "payments")
        if case == "empty":
            self.write_payment(folder, MONTH, raw="")
        elif case == "corrupt":
            self.write_payment(folder, MONTH, raw="{not json\n")
        elif case == "non-map":
            self.write_payment(folder, MONTH, raw="[]\n")
        elif case == "missing-ledger":
            os.makedirs(payments, exist_ok=True)
            os.symlink(
                os.path.join(self.root, "missing-target.json"),
                os.path.join(payments, MONTH + ".json"),
            )
        elif case == "payment-directory":
            os.makedirs(os.path.join(payments, MONTH + ".json"), exist_ok=True)
        elif case == "half-made":
            os.remove(os.path.join(self.customers, folder, "README.md"))
        elif case == "missing-payments":
            pass
        else:
            raise AssertionError(case)

    def test_bad_ledgers_and_half_made_folders_do_not_stop_other_customers(self):
        cases = (
            "empty",
            "corrupt",
            "non-map",
            "missing-ledger",
            "payment-directory",
            "half-made",
            "missing-payments",
        )
        for case in cases:
            with self.subTest(case=case):
                with tempfile.TemporaryDirectory() as temp:
                    self.root = temp
                    self.customers = os.path.join(temp, "customers")
                    os.makedirs(self.customers)
                    self._make_bad_ledger_case(case)
                    before = snapshot(self.customers)
                    code, out, err = self.status()
                    self.assertNotIn(
                        "Traceback (most recent call last)", out + err
                    )
                    self.assertIn("Folder: good-co", out)
                    self.assertEqual(snapshot(self.customers), before)
                    if case == "missing-payments":
                        self.assertEqual(code, 0, out + err)
                        self.assertIn("Folder: bad-co", out)
                    else:
                        self.assertNotEqual(code, 0, out + err)
                        self.assertIn("Error:", err)
                        self.assertIn("bad-co", out + err)
                    code, out, err = self.watch()
                    self.assertNotIn(
                        "Traceback (most recent call last)", out + err
                    )
                    self.assertTrue(
                        os.path.isfile(
                            os.path.join(
                                self.customers, "good-co", "reports", "2026-12.md"
                            )
                        )
                    )
                    if case == "missing-payments":
                        self.assertEqual(code, 0, out + err)
                    else:
                        self.assertNotEqual(code, 0, out + err)
                        lines = [
                            line
                            for line in err.splitlines()
                            if line.startswith("Error:")
                        ]
                        self.assertTrue(lines, err)
                        self.assertIn("bad-co", "\n".join(lines))

    def test_cancel_refusals_and_valid_cancel_lifecycle(self):
        folder = "acme-widgets"
        self.add_customer(
            folder,
            start="2026-10",
            reports=("2026-10", "2026-11", "2026-12"),
            payments=("2026-11",),
        )
        before = snapshot(self.customers)
        refusals = [
            ("unknown", self.cancel(folder="ghost-co"), "unknown"),
            ("month 13", self.cancel(month="2026-13"), "month"),
            ("month 0000", self.cancel(month="0000-01"), "month"),
            ("month abc", self.cancel(month="abc"), "month"),
            (
                "before first payment",
                self.cancel(month="2026-10", date="2026-10-05"),
                "payment",
            ),
            (
                "date before start",
                self.cancel(month="2026-12", date="2026-09-30"),
                "start",
            ),
            (
                "date outside lifetime",
                self.cancel(month="2026-12", date="2020-01-01"),
                "start",
            ),
        ]
        for label, result, needle in refusals:
            with self.subTest(case=label):
                self.assert_plain_error(result, needle)
                self.assertEqual(snapshot(self.customers), before)
        cancel_path = customer_cancel.cancel_path(self.customers, folder)
        payment_path = payment_ledger.ledger_path(self.customers, folder, "2026-11")
        with open(payment_path, "rb") as handle:
            payment_before = handle.read()
        result = self.cancel(note="customer asked to stop")
        code, out, err = result
        self.assertEqual(code, 0, err)
        self.assertIn(folder, out)
        with open(cancel_path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(
            data,
            {
                "schema_version": 1,
                "customer": folder,
                "month": MONTH,
                "date": "2026-12-05",
                "note": "customer asked to stop",
            },
        )
        with open(payment_path, "rb") as handle:
            self.assertEqual(handle.read(), payment_before)
        after_cancel = snapshot(self.customers)
        duplicate = self.cancel(note="second try")
        self.assert_plain_error(duplicate, "already cancelled")
        self.assertEqual(snapshot(self.customers), after_cancel)

        code, out, err = self.status(extra=["--customer", folder])
        self.assertEqual(code, 0, err)
        self.assertIn("Standing: cancelled from 2026-12", out)
        self.assertIn("Month now due: none ($0.00)", out)
        args = [
            "--customers-dir",
            self.customers,
            "--month",
            "2027-01",
        ]
        code, out, err = self.run_cli(customer_status.main, args)
        self.assertEqual(code, 0, err)
        self.assertIn("Standing: cancelled from 2026-12", out)
        self.assertIn("Month now due: none ($0.00)", out)
        self.assertIn("Due this month: $0.00", out)
        state = payment_ledger.month_state(
            self.customers, "2027-01", [folder]
        )
        self.assertEqual(state["customers"], [])
        self.assertEqual(state["still_due_text"], "$0.00")
        code, out, err = self.watch(date="2027-01-01")
        self.assertEqual(code, 0, err)
        self.assertIn("cancelled from 2026-12", out)
        self.assertFalse(
            os.path.exists(
                os.path.join(
                    self.customers, folder, "reports", "2027-01.md"
                )
            )
        )

    def test_status_bad_months_and_amounts_reported_good_totals_exact(self):
        self.add_customer(
            "alpha-paid", start=MONTH, reports=(MONTH,), payments=(MONTH,)
        )
        self.add_customer(
            "beta-paid", start=MONTH, reports=(MONTH,), payments=(MONTH,)
        )
        self.add_customer("dup-co", start=MONTH, reports=(MONTH,))
        self.write_payment("dup-co", MONTH)
        duplicate = payment_ledger.ledger_path(self.customers, "dup-co", MONTH).replace(
            ".json", "-copy.json"
        )
        self.write_json(
            duplicate,
            payment_ledger.record_document(
                "dup-co", MONTH, "19.77", MONTH + "-06", "second copy"
            ),
        )
        self.add_customer("corrupt-co", start=MONTH, reports=(MONTH,))
        self.write_payment("corrupt-co", MONTH, raw="{not json\n")
        self.add_customer("decimal-co", start=MONTH, reports=(MONTH,))
        self.write_payment("decimal-co", MONTH, amount="19.770")
        self.add_customer("string-co", start=MONTH, reports=(MONTH,))
        self.write_payment("string-co", MONTH, amount="not-a-number")
        self.add_customer("empty-co", start=MONTH, reports=())
        os.makedirs(os.path.join(self.customers, "empty-co", "payments"))
        before = snapshot(self.customers)
        code, out, err = self.status()
        self.assertNotEqual(code, 0, out + err)
        self.assertNotIn("Traceback (most recent call last)", out + err)
        self.assertEqual(snapshot(self.customers), before)
        for folder in ("dup-co", "corrupt-co", "decimal-co", "string-co"):
            lines = [
                line
                for line in err.splitlines()
                if line.startswith("Error:") and folder in line
            ]
            self.assertTrue(lines, "%s missing from %r" % (folder, err))
        self.assertIn("duplicate", err.lower())
        self.assertIn("corrupt", err.lower())
        self.assertIn("amount", err.lower())
        self.assertIn("Folder: empty-co", out)
        self.assertIn("Standing: not started", out)
        self.assertIn("Paid this month: 2", out)
        self.assertIn("Collected this month: $39.54", out)
        self.assertIn("Standing: paid up", out)
        code, out_json, err = self.status(extra=["--json"])
        self.assertNotEqual(code, 0, out_json + err)
        data = json.loads(out_json)
        self.assertEqual(data["totals"]["paid_current_month"], 2)
        self.assertEqual(data["totals"]["collected_current_month"], "$39.54")
        self.assertEqual(snapshot(self.customers), before)

    def test_bad_flags_give_one_error_line_without_usage_or_json(self):
        self.add_customer("acme-widgets")
        long_value = "x" * 100000
        cancel_cases = (
            ["--bogus"],
            ["--customer", "acme-widgets", "--month"],
            ["--customer", "acme-widgets", "--month", "2026-13", "--date", MONTH + "-05", "--note", "r"],
            ["--customer", "acme-widgets", "--month", "0000-01", "--date", MONTH + "-05", "--note", "r"],
            ["--customer", "acme-widgets", "--month", "abc", "--date", MONTH + "-05", "--note", "r"],
            ["--customer", "acme-widgets", "--month", MONTH, "--date", "2026-13-01", "--note", "r"],
            ["--customer", "acme-widgets", "--month", MONTH, "--date", MONTH + "-05", "--note", long_value],
            ["--customer", long_value, "--month", MONTH, "--date", MONTH + "-05", "--note", "r"],
        )
        status_cases = (
            ["--bogus"],
            ["--month"],
            ["--month", "2026-13"],
            ["--month", "0000-01"],
            ["--month", "abc"],
            ["--month", long_value, "--json"],
            ["--customer", long_value, "--json"],
            ["--customer", "../escape", "--json"],
            ["--reports", "--today", "abc"],
            ["--reports", "--today", long_value],
        )
        watch_cases = (
            ["--bogus"],
            ["--date"],
            ["--date", "2026-13-01"],
            ["--date", "abc"],
            ["--date", long_value],
        )
        for args in cancel_cases:
            with self.subTest(command="cancel", args=args[-1][:20]):
                result = self.run_cli(
                    cancel_customer.main,
                    ["--customers-dir", self.customers] + args,
                )
                self.assert_plain_error(result)
                self.assertLess(len(result[2].strip()), 500)
        for args in status_cases:
            with self.subTest(command="status", args=args[-1][:20]):
                result = self.run_cli(
                    customer_status.main,
                    ["--customers-dir", self.customers] + args,
                )
                self.assert_plain_error(result)
                self.assertLess(len(result[2].strip()), 500)
        for args in watch_cases:
            with self.subTest(command="watch", args=args[-1][:20]):
                result = self.run_cli(
                    customers_watch.main,
                    ["--customers-dir", self.customers] + args,
                    client=FakeScanClient(),
                )
                self.assert_plain_error(result)
                self.assertLess(len(result[2].strip()), 500)

    @mock.patch("urllib.request.urlopen", side_effect=AssertionError("network call"))
    @mock.patch("socket.create_connection", side_effect=AssertionError("network call"))
    @mock.patch("smtplib.SMTP", side_effect=AssertionError("mail call"))
    def test_repeat_runs_identical_no_network_and_scoped_writes(self, *_blocked):
        folder = "acme-widgets"
        self.add_customer(
            folder,
            start="2026-10",
            reports=("2026-10", "2026-11"),
        )
        before_status = snapshot(self.root)
        code1, out1, err1 = self.status()
        code2, out2, err2 = self.status()
        json_code1, json1, errj1 = self.status(extra=["--json"])
        json_code2, json2, errj2 = self.status(extra=["--json"])
        self.assertEqual((code1, code2, json_code1, json_code2), (0, 0, 0, 0), err1 + errj1)
        self.assertEqual(out1, out2)
        self.assertEqual(err1, err2)
        self.assertEqual(json1, json2)
        self.assertEqual(errj1, errj2)
        json.loads(json1)
        self.assertEqual(snapshot(self.root), before_status)

        before_watch = snapshot(self.root)
        watch1 = self.watch(date="2026-12-01")
        first_tree = snapshot(self.root)
        watch2 = self.watch(date="2026-12-01")
        second_tree = snapshot(self.root)
        self.assertEqual(watch1, watch2)
        self.assertEqual(watch1[0], 0, watch1[2])
        self.assertEqual(first_tree, second_tree)
        base = os.path.basename(self.customers) + "/"
        changed = sorted(
            path[len(base):] if path.startswith(base) else path
            for path in set(before_watch) | set(first_tree)
            if before_watch.get(path) != first_tree.get(path)
        )
        self.assertEqual(
            changed,
            [
                "acme-widgets/reports/2026-12-mail.txt",
                "acme-widgets/reports/2026-12.json",
                "acme-widgets/reports/2026-12.md",
            ],
        )
        before_cancel = snapshot(self.root)
        result = self.cancel(note="stop")
        self.assertEqual(result[0], 0, result[2])
        after_cancel = snapshot(self.root)
        changed_cancel = sorted(
            path[len(base):] if path.startswith(base) else path
            for path in set(before_cancel) | set(after_cancel)
            if before_cancel.get(path) != after_cancel.get(path)
        )
        self.assertEqual(
            changed_cancel, ["acme-widgets/cancel.json"]
        )
        self.assert_plain_error(self.cancel(note="again"), "already cancelled")
        self.assertEqual(snapshot(self.root), after_cancel)


if __name__ == "__main__":
    unittest.main()
