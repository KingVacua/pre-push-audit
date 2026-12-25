"""Tests for rule P109: a redirected command must not hide its error under errexit."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "redirected_log")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_redirected_log_guard as guard  # noqa: E402

WORKFLOW = ".github/workflows/apply.yml"
PLAIN_WORKFLOW = ".github/workflows/build.yml"
REPO = "KingVacua/pre-push-audit"


class RedirectedLogP109Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.copy_from(os.path.join(FIXTURES, "correct_workflow.yml"), WORKFLOW)
        self.copy_from(os.path.join(FIXTURES, "plain_redirect.yml"), PLAIN_WORKFLOW)

    def copy_from(self, source, rel):
        target = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def use_workflow(self, name):
        self.copy_from(os.path.join(FIXTURES, name), WORKFLOW)

    def workflow_text(self):
        with open(os.path.join(self.root, *WORKFLOW.split("/")), encoding="utf-8") as handle:
            return handle.read()

    def write_workflow(self, text):
        path = os.path.join(self.root, *WORKFLOW.split("/"))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_redirected_log_guard.py"),
                self.root,
                "--repo-name",
                REPO,
            ],
            capture_output=True,
            text=True,
        )

    def test_correct_workflow_passes_p109(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])
        self.assertEqual(guard.check(self.root, REPO), [])

    def test_plain_redirect_without_capture_or_print_passes_p109(self):
        findings = guard.check_findings(self.root, REPO)
        self.assertFalse(
            any("build.yml" in item[0] for item in findings),
            findings,
        )

    def test_hidden_error_fixture_fails_p109(self):
        self.use_workflow("hidden_error.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P109")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("redirected command hides its error", message)
        self.assertIn("outer errexit", message)
        self.assertIn("set +e", message)
        self.assertIn("/tmp/apply.log", message)
        self.assertIn("K-64", message)

    def test_shell_without_errexit_passes_p109(self):
        self.use_workflow("hidden_error.yml")
        text = self.workflow_text().replace("shell: /usr/bin/bash -e {0}", "shell: bash {0}")
        self.write_workflow(text)
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_added_set_plus_e_passes_p109(self):
        self.use_workflow("hidden_error.yml")
        text = self.workflow_text().replace(
            "          set -uo pipefail\n",
            "          set -uo pipefail\n          set +e\n",
        )
        self.write_workflow(text)
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_missing_capture_fixture_fails_p109(self):
        self.use_workflow("missing_capture.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P109")
        self.assertIn("redirected command hides its error", message)
        self.assertIn("does not capture", message)
        self.assertIn("code=$?", message)
        self.assertIn("K-64", message)

    def test_missing_print_fixture_fails_p109(self):
        self.use_workflow("missing_print.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P109")
        self.assertIn("redirected command hides its error", message)
        self.assertIn("does not print the captured log", message)
        self.assertIn("/tmp/apply.log", message)
        self.assertIn("K-64", message)

    def test_print_after_exit_fixture_fails_p109(self):
        self.use_workflow("print_after_exit.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P109")
        self.assertIn("prints `/tmp/apply.log` after an exit", message)
        self.assertIn("K-64", message)

    def test_ignored_capture_fixture_fails_p109(self):
        self.use_workflow("ignored_capture.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P109")
        self.assertIn("captures `code` but never checks or returns it", message)
        self.assertIn("K-64", message)

    def test_unreadable_workflow_fails_loud_p109(self):
        path = os.path.join(self.root, *WORKFLOW.split("/"))
        with open(path, "wb") as handle:
            handle.write(b"\xff\xfe broken bytes")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P109")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertIn("cannot be checked", message)
        self.assertIn("K-64", message)

    def test_malformed_workflow_fails_loud_p109(self):
        self.write_workflow("name: fixture apply\non: [\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be parsed" in item[3] and "K-64" in item[3] for item in findings),
            findings,
        )

    def test_missing_steps_fails_loud_p109(self):
        self.write_workflow("name: fixture apply\non: push\njobs:\n  apply: {}\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be checked" in item[3] and "K-64" in item[3] for item in findings),
            findings,
        )

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        self.use_workflow("hidden_error.yml")
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P109 ", bad.stdout)
        self.assertIn("K-64", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.use_workflow("correct_workflow.yml")
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p109(self):
        self.assertIn(("P109", "check_redirected_log_guard.py"), check_all.RULE_SCRIPTS)
        self.use_workflow("hidden_error.yml")
        findings = check_all.check_repo(
            self.root,
            REPO,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P109" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
