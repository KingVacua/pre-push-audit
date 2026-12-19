#!/usr/bin/env python3
"""Tests for scripts/month_rehearsal.py."""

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

import check_money_cycle  # noqa: E402
import money_summary  # noqa: E402
import month_rehearsal  # noqa: E402
import owner_dues  # noqa: E402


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


class MonthRehearsalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_main(self, args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = month_rehearsal.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_rehearsal_passes_for_2026_12(self):
        code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(lines[-1], "rehearsal passed for 2026-12")
        self.assertEqual(out.count("customers_watch:"), 2, out)
        self.assertEqual(out.count("owner_dues:"), 2, out)
        self.assertEqual(out.count("check_money_cycle:"), 2, out)
        self.assertEqual(out.count("money_summary:"), 2, out)
        self.assertEqual(out.count("record_payment:"), 2, out)
        self.assertEqual(out.count("payment ledger pass"), 2, out)
        self.assertIn("arrears_history:", out)
        for scenario in (
            "cancel_after_paying:",
            "cancel_while_owing:",
            "cancel_before_dues:",
            "bad_cancel_file:",
            "cancel_undo:",
        ):
            self.assertEqual(out.count(scenario), 1, scenario)
        self.assertIn("record_payment: recorded $19.77 for acme-widgets for 2026-12", out)
        self.assertIn("record_payment: recorded $19.77 for acme-widgets for 2027-01", out)
        self.assertIn("2026-12", out)
        self.assertIn("2027-01", out)

    def test_rehearsal_passes_for_2027_01(self):
        code, out, err = self.run_main(["--month", "2027-01"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(lines[-1], "rehearsal passed for 2027-01")
        self.assertIn("2027-02", out)

    def test_year_rollover_month_computes_the_right_next_month(self):
        self.assertEqual(month_rehearsal.next_month("2026-12"), "2027-01")
        self.assertEqual(month_rehearsal.next_month("2027-12"), "2028-01")
        self.assertEqual(month_rehearsal.next_month("2026-01"), "2026-02")
        self.assertEqual(
            month_rehearsal.default_month(
                dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.timezone.utc)
            ),
            "2027-01",
        )
        self.assertEqual(
            month_rehearsal.default_month(
                dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.timezone.utc)
            ),
            "2027-01",
        )
        for bad in ("2026-1", "2026-12-01", "2026-120"):
            with self.subTest(month=bad):
                with self.assertRaises(ValueError):
                    month_rehearsal.next_month(bad)
        code, out, err = self.run_main(["--month", "2026-1"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("YYYY-MM", err)
        self.assertTrue(err.startswith("Error:"), err)

    def test_empty_mail_body_fails_with_customers_watch_step(self):
        with mock.patch.object(
            month_rehearsal.customers_watch, "render_mail", return_value=""
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step customers_watch", out + err)
        self.assertIn("mail body", out + err)

    def test_missing_dues_marker_fails_with_owner_dues_step(self):
        original = month_rehearsal.owner_dues.render_body

        def without_marker(customers, month, customers_dir="customers"):
            text = original(customers, month, customers_dir)
            marker = month_rehearsal.owner_dues.MARKER % month
            return text.replace("<!-- %s -->" % marker, "marker removed")

        with mock.patch.object(
            month_rehearsal.owner_dues, "render_body", side_effect=without_marker
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step owner_dues", out + err)
        self.assertIn("marker", out + err)

    def test_broken_money_cycle_step_is_named(self):
        broken = {
            "month": "2026-12",
            "customers": [],
            "gaps": ["forced gap"],
            "action": "opened",
            "line": "Opened issue #999 for 2026-12 with 1 gap.",
        }
        with mock.patch.object(
            month_rehearsal.check_money_cycle, "check_month", return_value=broken
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step check_money_cycle", out + err)

    def test_broken_money_summary_step_is_named(self):
        with mock.patch.object(
            month_rehearsal.money_summary, "render_body", return_value="broken summary"
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step money_summary", out + err)

    def test_broken_cancel_scenario_is_named(self):
        with mock.patch.object(
            month_rehearsal.cancel_rehearsal,
            "run_scenario",
            side_effect=RuntimeError("forced cancel failure"),
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step cancel_after_paying", out + err)
        self.assertIn("forced cancel failure", out + err)

    def test_broken_record_payment_step_is_named(self):
        with mock.patch.object(
            month_rehearsal.record_payment,
            "main",
            return_value=(1, "", "forced failure"),
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 1)
        self.assertIn("failed at step record_payment", out + err)

    def test_keep_leaves_temp_folder_and_default_cleans_it(self):
        kept_path = os.path.join(self.tmp.name, "kept-rehearsal")
        with mock.patch.object(
            month_rehearsal, "_make_temp_dir", return_value=kept_path
        ):
            code, out, err = self.run_main(["--month", "2026-12", "--keep"])
        self.assertEqual(code, 0, out + err)
        match = re.search(r"(?m)^rehearsal folder: (.+)$", out)
        self.assertIsNotNone(match, out)
        path = match.group(1).strip()
        self.assertEqual(path, kept_path)
        self.assertTrue(os.path.isdir(path))
        reports = os.path.join(path, "customers", "acme-widgets", "reports")
        for month in ("2026-12", "2027-01"):
            for suffix in (".md", ".json", "-mail.txt"):
                self.assertTrue(
                    os.path.isfile(os.path.join(reports, month + suffix)),
                    month + suffix,
                )
        payments = os.path.join(path, "customers", "acme-widgets", "payments")
        self.assertTrue(os.path.isfile(os.path.join(payments, "2026-12.json")))
        self.assertTrue(os.path.isfile(os.path.join(payments, "2027-01.json")))
        self.assertEqual(out.splitlines()[-1], "rehearsal passed for 2026-12")
        shutil.rmtree(path, ignore_errors=True)

        cleaned_path = os.path.join(self.tmp.name, "cleaned-rehearsal")
        with mock.patch.object(
            month_rehearsal, "_make_temp_dir", return_value=cleaned_path
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(cleaned_path))
        self.assertNotIn("rehearsal folder:", out)

    def test_rehearsal_does_not_write_outside_the_temp_folder(self):
        repo_before = snapshot(ROOT)
        temp_path = os.path.join(self.tmp.name, "rehearsal-only")
        with mock.patch.object(
            month_rehearsal, "_make_temp_dir", return_value=temp_path
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(snapshot(ROOT), repo_before)
        self.assertFalse(os.path.exists(temp_path))

    def test_real_markers_treat_month_variants_and_longer_months_as_distinct(self):
        body = "<!-- owner-dues:2026-12 -->"
        self.assertTrue(owner_dues.body_has_marker(body, "owner-dues:2026-12"))
        self.assertFalse(owner_dues.body_has_marker(body, "owner-dues:2026-1"))
        self.assertFalse(owner_dues.body_has_marker(body, "owner-dues:2026-12-01"))
        self.assertFalse(owner_dues.body_has_marker(body, "owner-dues:2026-120"))
        self.assertFalse(
            owner_dues.body_has_marker(
                "<!-- owner-dues:2026-120 -->", "owner-dues:2026-12"
            )
        )
        self.assertFalse(
            owner_dues.body_has_marker(
                "<!-- owner-dues:2026-12-01 -->", "owner-dues:2026-12"
            )
        )
        self.assertFalse(
            owner_dues.body_has_marker(
                "<!-- owner-dues:2026-1 -->", "owner-dues:2026-12"
            )
        )
        self.assertFalse(
            owner_dues.body_has_marker(
                "mentions owner-dues:2026-12 in prose", "owner-dues:2026-12"
            )
        )
        self.assertEqual(check_money_cycle.parse_month("2026-12"), "2026-12")
        for bad in ("2026-1", "2026-12-01", "2026-120"):
            with self.subTest(month=bad):
                with self.assertRaises(ValueError):
                    check_money_cycle.parse_month(bad)
        for prefix in (
            owner_dues.MARKER,
            check_money_cycle.MARKER,
            money_summary.MARKER,
        ):
            marker = prefix % "2026-12"
            for variant in ("2026-1", "2026-12-01", "2026-120"):
                other = prefix % variant
                with self.subTest(marker=marker, variant=variant):
                    self.assertIsNone(
                        check_money_cycle.find_marker_issue(
                            [{"body": "<!-- %s -->" % other}], marker
                        )
                    )
                    self.assertIsNone(
                        check_money_cycle.find_marker_issue(
                            [{"body": "<!-- %s -->" % marker}], other
                        )
                    )
                    self.assertIsNone(
                        owner_dues.find_existing_issue(
                            [
                                {
                                    "title": "Unrelated",
                                    "body": "<!-- %s -->" % other,
                                }
                            ],
                            "2026-12",
                            owner_dues.issue_title("2026-12"),
                        )
                    )
            for longer in (marker + "0", marker + "-01"):
                with self.subTest(marker=marker, longer=longer):
                    self.assertFalse(
                        owner_dues.body_has_marker(
                            "<!-- %s -->" % longer, marker
                        )
                    )
                    self.assertIsNone(
                        check_money_cycle.find_marker_issue(
                            [{"body": "<!-- %s -->" % longer}], marker
                        )
                    )
        prose = "<!-- money-summary:2026-12 -->\n- mentions owner-dues:2027-01 and money-watchdog:2027-01"
        self.assertIsNone(
            check_money_cycle.find_marker_issue(
                [{"body": prose}], money_summary.issue_marker("2027-01")
            )
        )
        self.assertIsNone(
            check_money_cycle.find_marker_issue(
                [{"body": prose}], owner_dues.MARKER % "2027-01"
            )
        )

    def test_runbook_names_the_rehearsal_script(self):
        with open(
            os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"), encoding="utf-8"
        ) as handle:
            runbook = handle.read()
        self.assertIn("scripts/month_rehearsal.py", runbook)
        self.assertIn("--keep", runbook)
        with open(
            os.path.join(ROOT, "scripts", "operations_check.py"), encoding="utf-8"
        ) as handle:
            checker = handle.read()
        self.assertIn("scripts/month_rehearsal.py", checker)

    def test_operations_check_flags_missing_month_rehearsal_path(self):
        import operations_check

        root = os.path.join(self.tmp.name, "checker-root")
        os.makedirs(os.path.join(root, "scripts"))
        os.makedirs(os.path.join(root, "docs"))
        with open(
            os.path.join(root, "scripts", "month_rehearsal.py"),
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
                "required month rehearsal path" in item
                and "scripts/month_rehearsal.py" in item
                for item in findings
            ),
            findings,
        )
        with open(
            os.path.join(root, "docs", "SERVICE-RUNBOOK.md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Service runbook\nRun `scripts/month_rehearsal.py --keep`.\n")
        self.assertEqual(operations_check.check(root), [])


if __name__ == "__main__":
    unittest.main()
