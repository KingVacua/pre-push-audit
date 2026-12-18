#!/usr/bin/env python3
"""Tests for scripts/customer_status.py and customer folder ignores."""

import contextlib
import datetime as dt
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_scan  # noqa: E402
import customer_status  # noqa: E402
import customer_trial  # noqa: E402


def readme(
    folder="acme/widgets",
    start="2026-12-16",
    price="$19.77 per month",
    findings="1 finding (1 Low)",
    last="2026-12-16",
    fixed=(),
):
    lines = [
        "# Customer: %s" % folder,
        "",
        "- Repository: https://github.com/%s" % folder,
        "- Start date: %s" % start,
        "- Price: %s" % price,
        "- Day 1 findings: %s" % findings,
        "- Last monthly report: %s" % last,
        "",
        "## Fixed",
        "",
    ]
    for item in fixed:
        lines.append("- %s" % item)
    return "\n".join(lines) + "\n"


class CustomerStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write_customer(self, folder, text=None):
        path = os.path.join(self.tmp.name, folder, "README.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(readme(folder) if text is None else text)

    def run_main(self, *args, today=None):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customer_status.main(
                ["--customers-dir", self.tmp.name, "--reports"] + list(args),
                today=today,
            )
        return code, out.getvalue(), err.getvalue()

    def test_example_customer_parses(self):
        example_root = os.path.join(self.tmp.name, "example-only")
        os.makedirs(example_root)
        shutil.copytree(
            os.path.join(ROOT, "customers", "EXAMPLE-owner-repo"),
            os.path.join(example_root, "EXAMPLE-owner-repo"),
        )
        records, errors = customer_status.load_customers(example_root)
        self.assertEqual(errors, [])
        examples = [record for record in records if record["folder"] == "EXAMPLE-owner-repo"]
        self.assertEqual(len(examples), 1)
        record = examples[0]
        self.assertEqual(record["repository"], "https://github.com/example-owner/example-repo")
        self.assertEqual(record["start_date"], dt.date(2026, 12, 16))
        self.assertEqual(record["price"], "$19.77 per month")
        self.assertEqual(record["fixes"], 2)
        self.assertEqual(record["last_report"], dt.date(2026, 12, 16))
        self.assertTrue(customer_status.is_example_folder(record["folder"]))

    def test_example_customer_is_not_in_status_or_count(self):
        self.write_customer(
            "EXAMPLE-owner-repo",
            readme("example-owner/example-repo", last="2026-01-01"),
        )
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertNotIn("EXAMPLE-owner-repo", out)
        self.assertIn("No customer folders.", out)

    def test_customer_with_no_report_is_flagged(self):
        self.write_customer("acme-no-report", readme("acme/no-report", last="none"))
        code, out, err = self.run_main(today=dt.date(2026, 12, 16))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn(
            "acme-no-report: start 2026-12-16, fixes 0, last report none (OVERDUE: no report)",
            out,
        )
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 1)
        self.assertIn("OVERDUE: no report", out)

    def test_customer_with_previous_month_report_is_noted_for_current_month(self):
        self.write_customer("acme-last-month", readme("acme/last-month", last="2026-11-14"))
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("acme-last-month: start 2026-12-16, fixes 0, last report 2026-11-14", out)
        self.assertIn("NO REPORT FOR 2026-12", out)
        self.assertNotIn("OVERDUE", out)

    def test_customer_with_current_month_report_is_not_flagged(self):
        self.write_customer("acme-current", readme("acme/current", last="2026-12-01"))
        reports = os.path.join(self.tmp.name, "acme-current", "reports")
        os.makedirs(reports)
        with open(os.path.join(reports, "2026-12.md"), "w", encoding="utf-8") as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("acme-current: start 2026-12-16, fixes 0, last report 2026-12-01", out)
        self.assertNotIn("NO REPORT FOR 2026-12", out)
        self.assertNotIn("OVERDUE", out)

    def test_report_file_newer_than_readme_is_not_overdue(self):
        self.write_customer("acme-new-file", readme("acme/new-file", last="2026-11-01"))
        reports = os.path.join(self.tmp.name, "acme-new-file", "reports")
        os.makedirs(reports)
        with open(os.path.join(reports, "2026-12.md"), "w", encoding="utf-8") as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("last report 2026-12-01", out)
        self.assertNotIn("OVERDUE", out)

    def test_customer_with_only_last_month_report_file_is_noted(self):
        self.write_customer("acme-old-file", readme("acme/old-file", last="2026-12-01"))
        reports = os.path.join(self.tmp.name, "acme-old-file", "reports")
        os.makedirs(reports)
        with open(os.path.join(reports, "2026-11.md"), "w", encoding="utf-8") as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("NO REPORT FOR 2026-12", out)

    def test_customer_more_than_32_days_is_flagged(self):
        self.write_customer("acme-old", readme("acme/old", last="2026-11-13"))
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 1)
        self.assertIn("OVERDUE: 33 days", out)

    def test_dotfile_report_is_not_a_monthly_report(self):
        self.write_customer("acme-dotfile", readme("acme/dotfile", last="none"))
        reports = os.path.join(self.tmp.name, "acme-dotfile", "reports")
        os.makedirs(reports)
        with open(os.path.join(reports, ".2026-12.md"), "w", encoding="utf-8") as handle:
            handle.write("# Hidden report\n")
        code, out, err = self.run_main("--strict", today=dt.date(2026, 12, 16))
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn("NO REPORT FOR 2026-12", out)

    def test_missing_field_fails_with_folder_name(self):
        text = readme("acme/missing-price").replace("- Price: $19.77 per month\n", "")
        self.write_customer("acme-missing-price", text)
        code, out, err = self.run_main(today=dt.date(2026, 12, 16))
        self.assertEqual(code, 2)
        self.assertIn("acme-missing-price", err)
        self.assertIn("missing field: Price", err)

    def test_customer_folder_never_appears_in_scan_or_trial(self):
        customer_file = {
            "path": "customers/EXAMPLE-owner-repo/README.md",
            "text": "# Customer: example-owner/example-repo\n",
        }
        result = customer_scan.analyze_repository(
            "acme/widgets", [customer_file], [], date="2026-12-16"
        )
        self.assertEqual(result["summary"]["files_read"], 0)
        self.assertEqual(result["files"], [])
        self.assertNotIn("EXAMPLE-owner-repo", customer_scan.render_markdown(result))
        self.assertNotIn("EXAMPLE-owner-repo", customer_scan.render_json(result))

        def client(repo):
            return ([customer_file], [])

        counts = customer_trial.scan_repository("acme/widgets", client, date="2026-12-16")
        self.assertEqual(counts, {"findings": 0, "high": 0, "medium": 0, "low": 0})


if __name__ == "__main__":
    unittest.main()
