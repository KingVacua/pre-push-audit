"""Tests for rule P118: dead or silently non-working workflow files (K-197)."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_liveness as guard  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "workflow_liveness")
REPO = "KingVacua/pre-push-audit"
NOW = "2026-12-31T00:00:00Z"

FAULT_FIXTURES = {
    "bad_yaml": "does not parse as YAML",
    "missing_trigger": "no `on:` trigger",
    "bad_trigger": "trigger key 'schedul'",
    "bad_schedule_child": "unknown key(s) 'crons'",
    "bad_cron_fields": "needs a five-field string",
    "impossible_cron": "can never fire",
    "out_of_range_cron": "outside 0-59",
    "past_once_marker": "Once: 2020-01-01",
    "past_once_tracker": "once time 2020-01-01T00:00:00Z",
    "missing_local_workflow": "does not exist in the repository",
    "missing_local_action": "local action directory",
    "unknown_reusable_input": "passes input 'surprise'",
    "missing_required_input": "leaves required input 'name'",
    "undefined_step_output": "never defines a step with id 'ghost'",
    "undefined_needs_output": "never defines that output",
    "missing_needs": "`needs: nope`",
    "empty_permissions": "permissions block is present and empty",
}


def fixture(name):
    return os.path.join(FIXTURES, name)


class WorkflowLivenessP118Test(unittest.TestCase):
    def test_good_fixture_passes(self):
        report = guard.check_report(fixture("good"), REPO, NOW)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["workflows"], 1)

    def test_unusual_legal_cron_passes(self):
        report = guard.check_report(fixture("unusual_cron"), REPO, NOW)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["workflows"], 1)

    def test_every_fault_fixture_fails_with_its_reason(self):
        for name, expected in FAULT_FIXTURES.items():
            with self.subTest(fixture=name):
                report = guard.check_report(fixture(name), REPO, NOW)
                self.assertTrue(report["findings"], "%s must fail" % name)
                self.assertGreaterEqual(report["workflows"], 1)
                joined = "\n".join(item[3] for item in report["findings"])
                self.assertIn(expected, joined)
                for label, line, rule, message in report["findings"]:
                    self.assertTrue(label.startswith(REPO + "/.github/workflows/"), label)
                    self.assertGreaterEqual(line, 1)
                    self.assertEqual(rule, "P118")
                    self.assertIn("K-197", message)

    def test_runner_typo_is_only_a_warning(self):
        report = guard.check_report(fixture("runner_typo"), REPO, NOW)
        self.assertEqual(report["findings"], [])
        self.assertEqual(len(report["warnings"]), 1)
        label, line, rule, message = report["warnings"][0]
        self.assertTrue(label.startswith(REPO + "/"))
        self.assertGreaterEqual(line, 1)
        self.assertEqual(rule, "P118")
        self.assertIn("ubuntu-latestt", message)
        self.assertIn("typo of 'ubuntu-latest'", message)
        self.assertIn("warning only", message)
        self.assertIn("K-197", message)

    def test_cli_check_flag_fails_on_a_fault(self):
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_workflow_liveness.py"),
                fixture("impossible_cron"),
                "--repo-name",
                REPO,
                "--check",
                "--now",
                NOW,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("P118", result.stdout)
        self.assertIn("can never fire", result.stdout)
        self.assertIn("1 findings", result.stdout)

    def test_cli_check_flag_passes_good_and_typo_warning_exit_zero(self):
        for name in ("good", "unusual_cron"):
            with self.subTest(fixture=name):
                result = subprocess.run(
                    [
                        sys.executable,
                        os.path.join(ROOT, "scripts", "check_workflow_liveness.py"),
                        fixture(name),
                        "--repo-name",
                        REPO,
                        "--check",
                        "--now",
                        NOW,
                    ],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0)
                self.assertIn("0 findings", result.stdout)
        warning = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_workflow_liveness.py"),
                fixture("runner_typo"),
                "--repo-name",
                REPO,
                "--check",
                "--now",
                NOW,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(warning.returncode, 0)
        self.assertIn("WARNING:", warning.stdout)
        self.assertIn("0 findings", warning.stdout)
        self.assertTrue(
            all(
                line.startswith("WARNING:")
                for line in warning.stdout.splitlines()
                if "P118" in line
            )
        )

    def test_runner_label_used_elsewhere_does_not_warn(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = os.path.join(tmp, ".github", "workflows")
            os.makedirs(workflows)
            for name in ("one.yml", "two.yml"):
                with open(os.path.join(workflows, name), "w", encoding="utf-8") as handle:
                    handle.write(
                        "name: %s\non: push\npermissions:\n  contents: read\n"
                        "jobs:\n  test:\n    runs-on: ubuntu-latestt\n"
                        "    steps:\n      - run: echo hi\n" % name
                    )
            report = guard.check_report(tmp, REPO, NOW)
            self.assertEqual(report["warnings"], [])

    def test_local_action_with_action_yml_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = os.path.join(tmp, ".github", "workflows")
            action = os.path.join(tmp, ".github", "actions", "hello")
            os.makedirs(workflows)
            os.makedirs(action)
            with open(os.path.join(action, "action.yml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: hello\nruns:\n  using: composite\n  steps:\n"
                    "    - run: echo hi\n"
                )
            with open(os.path.join(workflows, "ci.yml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: local action\non: push\npermissions:\n  contents: read\n"
                    "jobs:\n  test:\n    runs-on: ubuntu-latest\n"
                    "    steps:\n      - uses: ./.github/actions/hello\n"
                )
            report = guard.check_report(tmp, REPO, NOW)
            self.assertEqual(report["findings"], [])

    def test_empty_workflow_call_trigger_is_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflows = os.path.join(tmp, ".github", "workflows")
            os.makedirs(workflows)
            with open(os.path.join(workflows, "callee.yml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: callee\non:\n  workflow_call:\njobs:\n  run:\n"
                    "    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
                )
            with open(os.path.join(workflows, "caller.yml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: caller\non: push\npermissions:\n  contents: read\n"
                    "jobs:\n  call:\n    uses: ./.github/workflows/callee.yml\n"
                )
            report = guard.check_report(tmp, REPO, NOW)
            self.assertEqual(report["findings"], [], "\n".join(x[3] for x in report["findings"]))

    def test_wired_into_check_all_and_knowledge(self):
        self.assertIn(("P118", "check_workflow_liveness.py"), check_all.RULE_SCRIPTS)
        with open(os.path.join(ROOT, "scripts", "knowledge_check.py"), encoding="utf-8") as handle:
            self.assertIn('118: "check_workflow_liveness"', handle.read())
        with open(
            os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"), encoding="utf-8"
        ) as handle:
            text = handle.read()
        entry = text[text.find("K-197"):]
        self.assertIn("K-197", text)
        self.assertIn("P118", entry)
        self.assertIn("check_workflow_liveness.py", entry)

    def test_this_repo_is_clean(self):
        report = guard.check_report(ROOT, REPO, NOW)
        self.assertEqual(report["findings"], [], "\n".join(x[3] for x in report["findings"]))
        self.assertEqual(
            report["warnings"], [], "\n".join(x[3] for x in report["warnings"])
        )
        self.assertGreaterEqual(report["workflows"], 30)


if __name__ == "__main__":
    unittest.main()
