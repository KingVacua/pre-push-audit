#!/usr/bin/env python3
"""Audit strict request key checks on the customer intake path."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import add_customer_from_request  # noqa: E402
import first_report  # noqa: E402
import intake_rehearsal  # noqa: E402


class IntakeKeyAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.customers = os.path.join(self.root, "customers")
        self.request_path = os.path.join(self.root, "request.json")
        self.repo_client = intake_rehearsal.FakeRepoClient()

    def write_request(self, payload):
        with open(self.request_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

    def call(self, function, args, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        saved_output = os.environ.pop("GITHUB_OUTPUT", None)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = function(list(args), **kwargs)
        finally:
            if saved_output is not None:
                os.environ["GITHUB_OUTPUT"] = saved_output
        return code, out.getvalue(), err.getvalue()

    def run_add(self):
        return self.call(
            add_customer_from_request.main,
            [
                "--request",
                self.request_path,
                "--customers-dir",
                self.customers,
                "--date",
                "2026-12-18",
                "--refuse-existing",
            ],
        )

    def run_first_report(self):
        return self.call(
            first_report.main,
            [
                "--repository",
                "acme/widgets",
                "--customers-dir",
                self.customers,
                "--date",
                "2026-12-18",
            ],
            client=self.repo_client,
        )

    def assert_folder_and_report(self):
        folder = os.path.join(self.customers, "acme-widgets")
        self.assertTrue(os.path.isdir(folder), folder)
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "ready to send")
        report = os.path.join(folder, "FIRST-REPORT.md")
        self.assertTrue(os.path.isfile(report), report)
        with open(report, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("# First report for acme/widgets", text)
        self.assertIn("No findings were found.", text)

    def test_only_required_keys_email_and_repository_are_accepted(self):
        self.write_request(
            {"email": "sam@example.com", "repository": "acme/widgets"}
        )
        code, out, err = self.run_add()
        self.assertEqual(code, 0, out + err)
        code, out, err = self.run_first_report()
        self.assertEqual(code, 0, out + err)
        self.assert_folder_and_report()

    def test_optional_keys_present_but_empty_are_accepted(self):
        self.write_request(
            {
                "name": "",
                "email": "sam@example.com",
                "repository": "acme/widgets",
                "note": "",
                "site_reference_id": "",
            }
        )
        code, out, err = self.run_add()
        self.assertEqual(code, 0, out + err)
        code, out, err = self.run_first_report()
        self.assertEqual(code, 0, out + err)
        self.assert_folder_and_report()

    def test_unknown_extra_key_is_refused_with_plain_line_and_no_folder(self):
        self.write_request(
            {
                "name": "Sam",
                "email": "sam@example.com",
                "repository": "acme/widgets",
                "note": "Please check this.",
                "phone": "555-0100",
            }
        )
        code, out, err = self.run_add()
        self.assertEqual(code, 2, out + err)
        lines = err.strip().splitlines()
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("Refused: "), lines[0])
        self.assertIn("phone", lines[0])
        self.assertFalse(
            os.path.exists(os.path.join(self.customers, "acme-widgets"))
        )
        if os.path.isdir(self.customers):
            self.assertEqual(os.listdir(self.customers), [])

    def test_missing_required_email_or_repository_is_refused(self):
        cases = (
            ("email", {"repository": "acme/widgets"}),
            ("repository", {"email": "sam@example.com"}),
        )
        for key, payload in cases:
            with self.subTest(key=key):
                if os.path.isdir(self.customers):
                    for name in os.listdir(self.customers):
                        path = os.path.join(self.customers, name)
                        if os.path.isdir(path):
                            import shutil

                            shutil.rmtree(path)
                        else:
                            os.remove(path)
                self.write_request(payload)
                code, out, err = self.run_add()
                self.assertEqual(code, 2, out + err)
                lines = err.strip().splitlines()
                self.assertEqual(len(lines), 1, err)
                self.assertTrue(lines[0].startswith("Refused: "), lines[0])
                self.assertIn(key, lines[0])
                self.assertFalse(
                    os.path.exists(os.path.join(self.customers, "acme-widgets"))
                )


if __name__ == "__main__":
    unittest.main()
