#!/usr/bin/env python3
"""Tests for scripts/intake_rehearsal.py."""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_site_payload  # noqa: E402
import intake_rehearsal  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "site_payload", "app_intake.py")
INTAKE = os.path.join(SCRIPTS, "add_customer_from_request.py")
RUNBOOK = os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md")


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


class IntakeRehearsalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with open(FIXTURE, "rb") as handle:
            self.site_bytes = handle.read()

    def run_main(self, args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = intake_rehearsal.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_pass_path_checks_intake_first_report_issue_and_repeat(self):
        before = snapshot(ROOT)
        with mock.patch.object(
            check_site_payload, "fetch_url", return_value=self.site_bytes
        ) as fetch:
            outcome = intake_rehearsal.rehearse(
                date="2026-12-18", keep=True
            )
        self.addCleanup(shutil.rmtree, outcome["temp_dir"], True)
        self.assertTrue(outcome["passed"], outcome["message"])
        self.assertEqual(
            outcome["message"],
            "intake rehearsal passed for service-request: acme/widgets.",
        )
        self.assertTrue(intake_rehearsal._is_plain_line(outcome["message"]))
        fetch.assert_called_once_with(
            "https://raw.githubusercontent.com/KingVacua/vacua-site/main/app/intake.py"
        )
        joined = "\n".join(outcome["lines"])
        for step in (
            "site_payload:",
            "intake:",
            "first_report:",
            "new_customer_issue:",
            "repeat:",
            "drift_renamed_key:",
            "drift_extra_key:",
            "drift_missing_key:",
        ):
            self.assertEqual(joined.count(step), 1, step)
        self.assertIn("Already onboarded:", joined)
        self.assertIn("Nothing to do.", joined)
        self.assertIn("missing key: email", joined)
        self.assertIn("extra key: email_address", joined)
        self.assertIn("extra key: phone", joined)
        self.assertIn("missing required key: note", joined)

        temp_dir = outcome["temp_dir"]
        customers = os.path.join(temp_dir, "customers")
        folder = os.path.join(customers, "acme-widgets")
        self.assertTrue(os.path.isdir(folder))
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "ready to send")
        self.assertTrue(os.path.isfile(os.path.join(folder, "FIRST-REPORT.md")))
        with open(os.path.join(folder, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("- Repository: https://github.com/acme/widgets", readme)
        self.assertIn("- Day 1 findings: 0 findings", readme)
        with open(os.path.join(temp_dir, "request.json"), encoding="utf-8") as handle:
            request = json.load(handle)
        self.assertEqual(
            set(request),
            {"name", "email", "repository", "note", "site_reference_id"},
        )
        with open(os.path.join(customers, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(len(index["customers"]), 1)
        self.assertEqual(index["customers"][0]["folder"], "acme-widgets")
        self.assertEqual(index["customers"][0]["state"], "ready to send")
        self.assertEqual(len(outcome["issue_client"].issues), 1)
        issue = outcome["issue_client"].issues[0]
        self.assertEqual(issue["title"], "New customer: acme/widgets")
        self.assertIn("new-customer:acme-widgets", issue["body"])
        self.assertIn("KingVacua", issue["assignees"])
        for drift in (
            "drift_renamed_key-customers",
            "drift_extra_key-customers",
            "drift_missing_key-customers",
        ):
            path = os.path.join(temp_dir, drift)
            if os.path.isdir(path):
                self.assertEqual(os.listdir(path), [], drift)
        self.assertEqual(snapshot(ROOT), before)

    def test_main_prints_plain_summary_and_cleans_temp_folder(self):
        before = snapshot(ROOT)
        with mock.patch.object(
            check_site_payload, "fetch_url", return_value=self.site_bytes
        ):
            code, out, err = self.run_main(["--date", "2026-12-18"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(
            lines[-1], "intake rehearsal passed for service-request: acme/widgets."
        )
        self.assertTrue(intake_rehearsal._is_plain_line(lines[-1]))
        self.assertNotIn("rehearsal folder:", out)
        self.assertEqual(snapshot(ROOT), before)

    def test_break_intake_script_stops_accepting_site_key_fails_rehearsal(self):
        with open(INTAKE, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace(
            'REQUEST_FIELDS = ("name", "email", "repository", "note")',
            'REQUEST_FIELDS = ("name", "repository", "note")',
        )
        self.assertNotEqual(broken, text)
        path = os.path.join(self.tmp.name, "broken_intake.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(broken)
        with mock.patch.object(
            check_site_payload, "fetch_url", return_value=self.site_bytes
        ):
            code, out, err = self.run_main(
                ["--intake-file", path, "--date", "2026-12-18"]
            )
        self.assertEqual(code, 1, out + err)
        self.assertIn("intake rehearsal failed at step site_payload", out + err)
        self.assertIn("email", out + err)
        self.assertNotIn("intake rehearsal passed", out + err)

    def test_runbook_has_exact_command(self):
        with open(RUNBOOK, encoding="utf-8") as handle:
            runbook = handle.read()
        self.assertIn("python3 scripts/intake_rehearsal.py", runbook)
        self.assertIn("Intake rehearsal", runbook)

    def test_check_all_runs_intake_rehearsal_offline(self):
        findings = check_all.check_intake_rehearsal(
            ROOT, "KingVacua/pre-push-audit"
        )
        self.assertEqual(findings, [])

    def test_check_all_source_calls_intake_rehearsal(self):
        with open(os.path.join(SCRIPTS, "check_all.py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("check_intake_rehearsal(root, repo_name)", source)
        self.assertIn("scripts/intake_rehearsal.py", source)

    def test_check_all_fails_on_broken_payload_key(self):
        temp_root = os.path.join(self.tmp.name, "repo-copy")
        shutil.copytree(
            ROOT,
            temp_root,
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
        )
        intake_path = os.path.join(
            temp_root, "scripts", "add_customer_from_request.py"
        )
        with open(intake_path, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace(
            'REQUEST_FIELDS = ("name", "email", "repository", "note")',
            'REQUEST_FIELDS = ("name", "repository", "note")',
        )
        self.assertNotEqual(broken, text)
        with open(intake_path, "w", encoding="utf-8") as handle:
            handle.write(broken)
        findings = check_all.check_repo(
            temp_root,
            "KingVacua/pre-push-audit",
            include_state=False,
            include_freshness=False,
        )
        rehearsal = [
            finding
            for finding in findings
            if finding[2] == "P1-P20"
            and "intake rehearsal failed" in finding[3]
        ]
        self.assertTrue(rehearsal, findings)
        self.assertEqual(rehearsal[0][0], "scripts/intake_rehearsal.py")
        self.assertIn("email", rehearsal[0][3])


if __name__ == "__main__":
    unittest.main()
