"""Tests for rule P66 (CI-GATE-TIMEOUT-AND-NESTED-E2E, K-86)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_gate_timeout as cgt  # noqa: E402

GATE_SOURCE = "DEFAULT_RULE_TIMEOUT = 300.0\nRULE_TIMEOUT = 900\n"

GATE_WORKFLOW = """\
name: pre-push audit
on: [push, pull_request]
permissions:
  contents: read
jobs:
  audit:
    runs-on: ubuntu-latest
    timeout-minutes: {timeout}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - name: Run audit gates
        run: bash hooks/pre-push-audit.sh --check
"""

STATUS_WORKFLOW = """\
name: status
on: [push]
permissions: {{}}
jobs:
  status:
    runs-on: ubuntu-latest
    timeout-minutes: {timeout}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - name: Write status
        env:
          STATUS_INCLUDE_TESTS: '1'
        run: python scripts/write_status.py
"""

E2E_TEST = """\
import os
import subprocess
import sys

def test_gate():
    subprocess.run([sys.executable, "scripts/check_all.py"], check=True)
"""

E2E_SKIP_TEST = """\
import os
import subprocess
import sys

def test_gate():
    env = dict(os.environ)
    env["CHECK_ALL_SKIP_TESTS"] = "1"
    subprocess.run([sys.executable, "scripts/check_all.py"], env=env, check=True)
"""


class GateTimeoutP66Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write("scripts/check_all.py", GATE_SOURCE)
        self.write("tests/test_first_issue_end_to_end.py", E2E_SKIP_TEST)
        self.write(".github/workflows/pre-push-audit.yml", GATE_WORKFLOW.format(timeout=20))

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_gate_timeout.py"),
                self.root,
                "--repo-name",
                "KingVacua/Test",
            ],
            capture_output=True,
            text=True,
        )

    def test_short_gate_job_timeout_fails_p66(self):
        self.write(".github/workflows/pre-push-audit.yml", GATE_WORKFLOW.format(timeout=10))
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P66")
        self.assertEqual(rel, "KingVacua/Test/.github/workflows/pre-push-audit.yml")
        self.assertEqual(line, 8)
        self.assertIn("audit", message)
        self.assertIn("timeout-minutes 10", message)
        self.assertIn("20-minute minimum", message)
        self.assertIn("K-86", message)

    def test_missing_gate_job_timeout_fails_p66(self):
        self.write(
            ".github/workflows/pre-push-audit.yml",
            GATE_WORKFLOW.format(timeout=20).replace("    timeout-minutes: 20\n", ""),
        )
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0][2], "P66")
        self.assertIn("has no timeout-minutes", findings[0][3])
        self.assertIn("K-86", findings[0][3])

    def test_timeout_not_bigger_than_gate_rule_timeout_fails_p66(self):
        self.write("scripts/check_all.py", "RULE_TIMEOUT = 1200\n")
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(len(findings), 1, findings)
        message = findings[0][3]
        self.assertEqual(findings[0][2], "P66")
        self.assertIn("gate rule timeout is 20 minutes", message)
        self.assertIn("K-86", message)

    def test_status_gate_job_with_include_tests_is_checked(self):
        self.write(".github/workflows/status.yml", STATUS_WORKFLOW.format(timeout=10))
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("status.yml", findings[0][0])
        self.assertIn("job 'status'", findings[0][3])

    def test_nested_end_to_end_without_skip_marker_fails_p66(self):
        self.write("tests/test_first_issue_end_to_end.py", E2E_TEST)
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P66")
        self.assertEqual(rel, "KingVacua/Test/tests/test_first_issue_end_to_end.py")
        self.assertEqual(line, 6)
        self.assertIn("CHECK_ALL_SKIP_TESTS=1", message)
        self.assertIn("repeats the full test suite", message)
        self.assertIn("K-86", message)

    def test_nested_end_to_end_and_short_hook_job_both_fail_p66(self):
        self.write("tests/test_first_issue_end_to_end.py", E2E_TEST)
        self.write(".github/workflows/pre-push-audit.yml", GATE_WORKFLOW.format(timeout=10))
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(len(findings), 2, findings)
        messages = " ".join(item[3] for item in findings)
        self.assertIn("CHECK_ALL_SKIP_TESTS=1", messages)
        self.assertIn("20-minute minimum", messages)

    def test_clean_gate_and_skipping_e2e_passes_p66(self):
        self.write("tests/test_first_issue_end_to_end.py", E2E_SKIP_TEST)
        findings = cgt.check_findings(self.root, "KingVacua/Test")
        self.assertEqual(findings, [])

    def test_clean_repo_without_gate_script_is_skipped(self):
        os.remove(os.path.join(self.root, "scripts", "check_all.py"))
        self.write("tests/test_first_issue_end_to_end.py", E2E_TEST)
        self.write(".github/workflows/pre-push-audit.yml", GATE_WORKFLOW.format(timeout=10))
        self.assertEqual(cgt.check_findings(self.root, "KingVacua/Test"), [])

    def test_cli_catches_bad_gate_file_and_prints_zero_on_clean(self):
        self.write(".github/workflows/pre-push-audit.yml", GATE_WORKFLOW.format(timeout=10))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P66 ", bad.stdout)
        self.assertIn("K-86", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(".github/workflows/pre-push-audit.yml", GATE_WORKFLOW.format(timeout=20))
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")


if __name__ == "__main__":
    unittest.main()
