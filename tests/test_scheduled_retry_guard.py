"""Tests for rule P111: the scheduled adaptive request keeps its schedule and avoids broad retries."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "scheduled_retry")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_scheduled_retry_guard as guard  # noqa: E402

WORKFLOW = ".github/workflows/book-vacua-adaptive.yml"
AUTOMATION = "projects/BOOK-VACUA/adaptive/automation.py"
OTHER_WORKFLOW = ".github/workflows/other.yml"
REPO = "KingVacua/VacuaInterval"


class ScheduledRetryP111Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.copy_from(os.path.join(FIXTURES, "correct_workflow.yml"), WORKFLOW)
        self.copy_from(os.path.join(FIXTURES, "correct_automation.py"), AUTOMATION)
        self.copy_from(os.path.join(FIXTURES, "plain_workflow.yml"), OTHER_WORKFLOW)

    def copy_from(self, source, rel):
        target = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def path_of(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def use_workflow(self, name):
        self.copy_from(os.path.join(FIXTURES, name), WORKFLOW)

    def use_automation(self, name):
        self.copy_from(os.path.join(FIXTURES, name), AUTOMATION)

    def write_automation(self, text):
        with open(self.path_of(AUTOMATION), "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_scheduled_retry_guard.py"),
                self.root,
                "--repo-name",
                REPO,
            ],
            capture_output=True,
            text=True,
        )

    def test_correct_workflow_passes_p111(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])
        self.assertEqual(guard.check(self.root, REPO), [])

    def test_narrow_transient_retry_passes_p111(self):
        self.use_automation("narrow_retry.py")
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_other_workflow_is_ignored_p111(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_missing_schedule_fixture_fails_p111(self):
        self.use_workflow("missing_schedule.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("no `schedule` trigger", message)
        self.assertIn("retryable", message)
        self.assertIn("K-62", message)

    def test_broad_http_retry_fixture_fails_p111(self):
        self.use_automation("broad_http_retry.py")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + AUTOMATION)
        self.assertGreater(line, 1)
        self.assertIn("broad retry on HTTP errors hides a real 4xx", message)
        self.assertIn("429/500/502/503/504", message)
        self.assertIn("K-62", message)

    def test_catch_all_retry_fixture_fails_p111(self):
        self.use_automation("catch_all_retry.py")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + AUTOMATION)
        self.assertGreater(line, 1)
        self.assertIn("broad retry via `except Exception` hides a real 4xx or test failure", message)
        self.assertIn("K-62", message)

    def test_swallow_test_failure_fixture_fails_p111(self):
        self.use_workflow("swallow_test_failure.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("hides a test failure with `|| true`", message)
        self.assertIn("K-62", message)

    def test_retry_test_loop_fixture_fails_p111(self):
        self.use_workflow("retry_test_loop.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("retries a test command", message)
        self.assertIn("do not retry a test failure", message)
        self.assertIn("K-62", message)

    def test_continue_on_error_fixture_fails_p111(self):
        self.use_workflow("continue_on_error.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("continue-on-error", message)
        self.assertIn("K-62", message)

    def test_unreadable_workflow_fails_loud_p111(self):
        with open(self.path_of(WORKFLOW), "wb") as handle:
            handle.write(b"\xff\xfe broken bytes")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertIn("cannot be checked", message)
        self.assertIn("K-62", message)

    def test_malformed_workflow_fails_loud_p111(self):
        with open(self.path_of(WORKFLOW), "w", encoding="utf-8") as handle:
            handle.write("name: fixture adaptive\non: [\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be parsed" in item[3] and "K-62" in item[3] for item in findings),
            findings,
        )

    def test_missing_steps_fails_loud_p111(self):
        with open(self.path_of(WORKFLOW), "w", encoding="utf-8") as handle:
            handle.write("name: fixture adaptive\non:\n  schedule: []\njobs:\n  adapt: {}\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be checked" in item[3] and "K-62" in item[3] for item in findings),
            findings,
        )

    def test_unreadable_automation_fails_loud_p111(self):
        with open(self.path_of(AUTOMATION), "wb") as handle:
            handle.write(b"\xff\xfe broken bytes")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P111")
        self.assertEqual(rel, REPO + "/" + AUTOMATION)
        self.assertIn("cannot be read", message)
        self.assertIn("K-62", message)

    def test_malformed_automation_fails_loud_p111(self):
        self.write_automation("def api(path:\n    return {}\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be parsed" in item[3] and "K-62" in item[3] for item in findings),
            findings,
        )

    def test_missing_workflow_on_canonical_fails_p111(self):
        os.remove(self.path_of(WORKFLOW))
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("workflow is missing", findings[0][3])
        self.assertIn("K-62", findings[0][3])

    def test_missing_automation_on_canonical_fails_p111(self):
        os.remove(self.path_of(AUTOMATION))
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("automation script is missing", findings[0][3])
        self.assertIn("K-62", findings[0][3])

    def test_other_repo_without_adaptive_files_is_skipped_p111(self):
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        self.assertEqual(guard.check_findings(empty, "KingVacua/other"), [])

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        self.use_automation("broad_http_retry.py")
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P111 ", bad.stdout)
        self.assertIn("K-62", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.use_automation("correct_automation.py")
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p111(self):
        self.assertIn(("P111", "check_scheduled_retry_guard.py"), check_all.RULE_SCRIPTS)
        self.use_automation("broad_http_retry.py")
        findings = check_all.check_repo(
            self.root,
            REPO,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P111" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
