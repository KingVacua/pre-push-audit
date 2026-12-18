#!/usr/bin/env python3
"""Tests for scripts/check_site_payload.py and its pinned site fixture."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURE = os.path.join(HERE, "fixtures", "site_payload", "app_intake.py")
INTAKE = os.path.join(SCRIPTS, "add_customer_from_request.py")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")


class SitePayloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        with open(FIXTURE, encoding="utf-8") as handle:
            self.site_text = handle.read()
        with open(INTAKE, encoding="utf-8") as handle:
            self.intake_text = handle.read()

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_check(self, *args):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "check_site_payload.py"), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def test_matching_payload_passes_with_one_plain_line(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn("Site payload matches customer intake", lines[0])
        for key in ("name", "email", "repository", "note", "site_reference_id"):
            self.assertIn(key, lines[0])

    def test_renamed_site_key_fails_and_names_both_sides(self):
        broken = self.site_text.replace('"email": email,', '"email_address": email,')
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("renamed.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("missing key: email", result.stdout)
        self.assertIn("extra key: email_address", result.stdout)
        self.assertNotIn("matches", result.stdout)

    def test_removed_site_key_fails(self):
        broken = self.site_text.replace('        "note": note,\n', "")
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("removed.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("missing key: note", result.stdout)
        self.assertNotIn("extra key", result.stdout)
        self.assertNotIn("matches", result.stdout)

    def test_extra_site_key_is_reported_as_extra(self):
        broken = self.site_text.replace(
            '        "note": note,\n',
            '        "note": note,\n        "phone": "",\n',
        )
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("extra.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("extra key: phone", result.stdout)
        self.assertNotIn("missing key", result.stdout)
        self.assertNotIn("matches", result.stdout)

    def test_renamed_intake_field_fails(self):
        broken = self.intake_text.replace(
            'REQUEST_FIELDS = ("name", "email", "repository", "note")',
            'REQUEST_FIELDS = ("name", "email_address", "repository", "note")',
        )
        self.assertNotEqual(broken, self.intake_text)
        result = self.run_check("--intake-file", self.write("intake.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("missing key: email_address", result.stdout)
        self.assertIn("extra key: email", result.stdout)

    def test_break_check_never_passes_on_mismatch(self):
        broken = self.site_text.replace('"email": email,', '"email_address": email,')
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("break.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Site payload mismatch", result.stdout)
        self.assertNotIn("Site payload matches", result.stdout)

    def test_workflow_checker_runs_the_payload_check(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_site_payload.py", workflow)


if __name__ == "__main__":
    unittest.main()
