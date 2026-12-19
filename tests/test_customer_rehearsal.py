#!/usr/bin/env python3
"""Tests for scripts/customer_rehearsal.py."""

import contextlib
import datetime as dt
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import add_customer_from_request as onboarding  # noqa: E402
import customer_rehearsal  # noqa: E402
import operations_check  # noqa: E402


def snapshot(root, skip_dirs=(".git", "__pycache__", ".pytest_cache")):
    found = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in skip_dirs)
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                with open(path, "rb") as handle:
                    found[rel] = handle.read()
            except OSError:
                found[rel] = b"<unreadable>"
    return found


class CustomerRehearsalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_main(self, args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customer_rehearsal.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def run_add(self, args, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = onboarding.main(list(args), **kwargs)
        return code, out.getvalue(), err.getvalue()

    def write_request(self, name, repository):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                '{"name": "Sam", "email": "sam@example.com", '
                '"repository": "%s", "note": "check"}\n' % repository
            )
        return path

    def test_pass_path_for_2026_12(self):
        code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(lines[-1], "customer rehearsal passed for 2026-12")
        for step in (
            "add_customer_from_request",
            "customer_trial",
            "customer_scan",
            "first_report",
            "customer_dispatch",
            "arrears_history",
            "customers_watch",
            "owner_dues",
            "check_money_cycle",
            "money_summary",
            "payment_ledger",
            "idempotent",
            "example_folder",
            "bad_request",
            "no_actions",
            "no_tests",
            "compact_date_and_odd_name",
            "already_indexed",
        ):
            self.assertEqual(out.count(step + ":"), 1, step)
        for scenario in (
            "cancel_after_paying:",
            "cancel_while_owing:",
            "cancel_before_dues:",
            "bad_cancel_file:",
            "cancel_undo:",
        ):
            self.assertEqual(out.count(scenario), 1, scenario)
        self.assertIn("EXAMPLE-owner-repo", out)
        self.assertIn("odd-owner/my.odd_repo-2", out)
        self.assertIn("20261201", out)
        self.assertIn("covered unpaid month 2026-12", out)
        self.assertIn("covered paid month 2026-12", out)
        self.assertIn("wrong arrears total was a finding", out)
        self.assertIn("later-active customer owes nothing", out)

    def test_pass_path_for_2027_01(self):
        code, out, err = self.run_main(["--month", "2027-01"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out.splitlines()[-1], "customer rehearsal passed for 2027-01"
        )
        self.assertIn("20270101", out)

    def test_default_month_is_next_utc_month(self):
        self.assertEqual(
            customer_rehearsal.default_month(
                dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.timezone.utc)
            ),
            "2027-01",
        )
        self.assertEqual(
            customer_rehearsal.default_month(
                dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.timezone.utc)
            ),
            "2027-01",
        )
        self.assertEqual(customer_rehearsal.next_month("2026-12"), "2027-01")
        self.assertEqual(customer_rehearsal.next_month("2027-12"), "2028-01")
        self.assertEqual(customer_rehearsal.next_month("2026-01"), "2026-02")
        code, out, err = self.run_main(["--month", "2026-1"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("YYYY-MM", err)
        self.assertTrue(err.startswith("Error:"), err)

    def test_bad_request_is_refused_and_creates_nothing(self):
        request = self.write_request("bad.json", "https://gitlab.com/acme/widgets")
        customers = os.path.join(self.tmp.name, "bad-request-customers")
        code, out, err = self.run_add(
            [
                "--request",
                request,
                "--customers-dir",
                customers,
                "--date",
                "2026-12-01",
            ]
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused:", err)
        self.assertFalse(os.path.exists(customers))

    def test_repo_with_no_actions_is_refused_without_a_folder(self):
        request = self.write_request(
            "no-actions.json", "https://github.com/acme/no-actions"
        )
        customers = os.path.join(self.tmp.name, "no-actions-customers")
        client = customer_rehearsal.FakeRepoClient(
            {
                "acme/no-actions": {
                    "workflows": {},
                    "tests": ["tests/test_app.py"],
                    "has_actions": False,
                }
            }
        )
        code, out, err = self.run_add(
            [
                "--request",
                request,
                "--customers-dir",
                customers,
                "--date",
                "2026-12-01",
                "--validate-repository",
            ],
            client=client,
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused:", err)
        self.assertIn("Actions", err)
        self.assertFalse(os.path.exists(customers))

    def test_repo_with_no_test_suite_is_refused_without_a_folder(self):
        request = self.write_request(
            "no-tests.json", "https://github.com/acme/no-tests"
        )
        customers = os.path.join(self.tmp.name, "no-tests-customers")
        client = customer_rehearsal.FakeRepoClient(
            {
                "acme/no-tests": {
                    "workflows": {
                        ".github/workflows/ci.yml": (
                            customer_rehearsal.CLEAN_WORKFLOW
                        )
                    },
                    "tests": [],
                }
            }
        )
        code, out, err = self.run_add(
            [
                "--request",
                request,
                "--customers-dir",
                customers,
                "--date",
                "2026-12-01",
                "--validate-repository",
            ],
            client=client,
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused:", err)
        self.assertIn("test suite", err)
        self.assertFalse(os.path.exists(customers))

    def test_repo_already_in_index_is_refused_and_unchanged(self):
        repository = "acme/widgets"
        request = self.write_request(
            "duplicate.json", "https://github.com/%s" % repository
        )
        customers = os.path.join(self.tmp.name, "customers")
        client = customer_rehearsal.FakeRepoClient(
            customer_rehearsal._fake_repositories()
        )
        code, out, err = self.run_add(
            [
                "--request",
                request,
                "--customers-dir",
                customers,
                "--date",
                "2026-12-01",
                "--validate-repository",
            ],
            client=client,
        )
        self.assertEqual(code, 0, out + err)
        before = snapshot(customers)
        code, out, err = self.run_add(
            [
                "--request",
                request,
                "--customers-dir",
                customers,
                "--date",
                "2026-12-01",
                "--validate-repository",
                "--refuse-existing",
            ],
            client=client,
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused:", err)
        self.assertIn("already", err.lower())
        self.assertEqual(snapshot(customers), before)

    def test_compact_date_and_odd_valid_repo_name_work(self):
        repository = "odd-owner/my.odd_repo-2"
        request = self.write_request(
            "odd.json", "https://github.com/%s.git" % repository
        )
        customers = os.path.join(self.tmp.name, "customers")
        client = customer_rehearsal.FakeRepoClient(
            customer_rehearsal._fake_repositories()
        )
        code, out, err = self.run_add(
            [
                "--request",
                request,
                "--customers-dir",
                customers,
                "--date",
                "20261201",
                "--validate-repository",
            ],
            client=client,
        )
        self.assertEqual(code, 0, out + err)
        folder = os.path.join(customers, "odd-owner-my.odd_repo-2")
        self.assertTrue(os.path.isdir(folder))
        with open(os.path.join(folder, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("- Start date: 2026-12-01", readme)
        self.assertNotIn("20261201", readme)
        with open(os.path.join(customers, "index.json"), encoding="utf-8") as handle:
            index = handle.read()
        self.assertIn(repository, index)

    def test_second_run_must_be_idempotent(self):
        calls = {"count": 0}
        real = customer_rehearsal.customer_dispatch.main

        def dispatch(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                return 1, "", "forced second-run failure"
            return real(*args, **kwargs)

        with mock.patch.object(
            customer_rehearsal.customer_dispatch, "main", side_effect=dispatch
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step idempotent", out + err)
        self.assertIn("forced second-run failure", out + err)

    def test_broken_steps_are_named(self):
        cases = (
            ("add_customer_from_request", "add_customer_from_request"),
            ("customer_trial", "customer_trial"),
            ("customer_scan", "customer_scan"),
            ("first_report", "first_report"),
            ("customer_dispatch", "customer_dispatch"),
            ("customers_watch", "customers_watch"),
            ("owner_dues", "owner_dues"),
            ("check_money_cycle", "check_money_cycle"),
            ("money_summary", "money_summary"),
            ("record_payment", "payment_ledger"),
        )
        for module_name, step in cases:
            with self.subTest(step=step):
                module = getattr(customer_rehearsal, module_name)
                with mock.patch.object(
                    module, "main", return_value=(1, "", "forced failure")
                ):
                    code, out, err = self.run_main(["--month", "2026-12"])
                self.assertEqual(code, 1)
                self.assertIn(
                    "customer rehearsal failed at step %s" % step, out + err
                )

    def test_broken_cancel_scenario_is_named(self):
        with mock.patch.object(
            customer_rehearsal.cancel_rehearsal,
            "run_scenario",
            side_effect=RuntimeError("forced cancel failure"),
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step cancel_after_paying", out + err)
        self.assertIn("forced cancel failure", out + err)

    def test_missing_mail_body_fails_customers_watch_step(self):
        with mock.patch.object(
            customer_rehearsal.customers_watch, "render_mail", return_value=""
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step customers_watch", out + err)
        self.assertIn("mail body", out + err)

    def test_keep_leaves_temp_folder_and_default_cleans_it(self):
        kept_path = os.path.join(self.tmp.name, "kept-rehearsal")
        with mock.patch.object(
            customer_rehearsal, "_make_temp_dir", return_value=kept_path
        ):
            code, out, err = self.run_main(["--month", "2026-12", "--keep"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        match = re.search(r"(?m)^rehearsal folder: (.+)$", out)
        self.assertIsNotNone(match, out)
        path = match.group(1).strip()
        self.assertEqual(path, kept_path)
        self.assertTrue(os.path.isdir(path))
        reports = os.path.join(path, "customers", "acme-widgets", "reports")
        for name in (
            "acme-widgets-2026-12-01.md",
            "acme-widgets-2026-12-01.json",
            "acme-widgets-2026-12-01-mail.txt",
            "2026-12.md",
            "2026-12.json",
            "2026-12-mail.txt",
        ):
            self.assertTrue(os.path.isfile(os.path.join(reports, name)), name)
        self.assertTrue(
            os.path.isfile(
                os.path.join(
                    path,
                    "customers",
                    "acme-widgets",
                    "payments",
                    "2026-12.json",
                )
            )
        )
        self.assertFalse(
            os.path.exists(os.path.join(path, "customers", "EXAMPLE-owner-repo", "reports"))
        )
        self.assertEqual(
            out.splitlines()[-1], "customer rehearsal passed for 2026-12"
        )
        shutil.rmtree(path, ignore_errors=True)

        cleaned_path = os.path.join(self.tmp.name, "cleaned-rehearsal")
        with mock.patch.object(
            customer_rehearsal, "_make_temp_dir", return_value=cleaned_path
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(cleaned_path))
        self.assertNotIn("rehearsal folder:", out)

    def test_rehearsal_does_not_write_outside_the_temp_folder(self):
        repo_before = snapshot(ROOT)
        temp_path = os.path.join(self.tmp.name, "rehearsal-only")
        with mock.patch.object(
            customer_rehearsal, "_make_temp_dir", return_value=temp_path
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(snapshot(ROOT), repo_before)
        self.assertFalse(os.path.exists(temp_path))

    def test_runbook_and_operations_check_require_the_rehearsal(self):
        with open(
            os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"), encoding="utf-8"
        ) as handle:
            runbook = handle.read()
        self.assertIn("scripts/customer_rehearsal.py", runbook)
        self.assertIn("--keep", runbook)
        self.assertIn("Customer onboarding rehearsal", runbook)

        root = os.path.join(self.tmp.name, "checker-root")
        os.makedirs(os.path.join(root, "scripts"))
        os.makedirs(os.path.join(root, "docs"))
        with open(
            os.path.join(root, "scripts", "customer_rehearsal.py"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# rehearsal\n")
        with open(
            os.path.join(root, "docs", "OPERATIONS.md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Operations\n")
        with open(
            os.path.join(root, "docs", "SERVICE-RUNBOOK.md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Service runbook\n")
        findings = operations_check.check(root)
        self.assertTrue(
            any(
                "required customer rehearsal path" in item
                and "scripts/customer_rehearsal.py" in item
                for item in findings
            ),
            findings,
        )
        with open(
            os.path.join(root, "docs", "SERVICE-RUNBOOK.md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(
                "# Service runbook\nRun `scripts/customer_rehearsal.py --keep`.\n"
            )
        self.assertEqual(operations_check.check(root), [])


if __name__ == "__main__":
    unittest.main()
