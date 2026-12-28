"""Tests for rule P114: workflow steps must not fail on wall-clock time alone."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_timing_failure_guard as guard  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
WORKFLOW = """
# Purpose: Test workflow.
# State: live
on: [push]
permissions: {contents: read}
jobs:
  timing:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@SHAHERE  # v4.2.2
        with:
          persist-credentials: false
      - name: Timing step
        run: |
          set -Eeuo pipefail
          start=$(date +%s)
          sleep 5
          elapsed=$(( $(date +%s) - start ))
          if [ "$elapsed" -gt 10 ]; then
            echo "runner was slow"
            exit 1
          fi
""".replace("SHAHERE", SHA)


class TimingFailureGuardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        os.makedirs(os.path.join(self.root, ".github", "workflows"))

    def tearDown(self):
        self.temp.cleanup()

    def write_workflow(self, text):
        path = os.path.join(self.root, ".github", "workflows", "ci.yml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def findings(self):
        return guard.check_findings(self.root, "KingVacua/Fixture")

    def test_timing_failure_fails_p114(self):
        self.write_workflow(WORKFLOW)
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        label, _line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/ci.yml")
        self.assertEqual(rule, "P114")
        self.assertIn("K-151", message)
        self.assertIn("runner was slow", message)

    def test_reviewed_marker_passes_p114(self):
        text = WORKFLOW.replace(
            'if [ "$elapsed" -gt 10 ]; then',
            'if [ "$elapsed" -gt 10 ]; then  # P114 allowed: reviewed soak budget',
        )
        self.write_workflow(text)
        self.assertEqual(self.findings(), [])

    def test_marker_without_reason_fails_p114(self):
        text = WORKFLOW.replace(
            'if [ "$elapsed" -gt 10 ]; then',
            'if [ "$elapsed" -gt 10 ]; then  # P114 allowed:',
        )
        self.write_workflow(text)
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("no reason", findings[0][3])

    def test_advisory_timing_log_passes_p114(self):
        self.write_workflow(
            WORKFLOW.replace(
                '          if [ "$elapsed" -gt 10 ]; then\n'
                '            echo "runner was slow"\n'
                "            exit 1\n          fi\n",
                '          echo "Start time: ${elapsed}s (advisory only)"\n',
            )
        )
        self.assertEqual(self.findings(), [])

    def test_python_timing_assert_fails_p114(self):
        self.write_workflow(
            WORKFLOW.replace(
                '          start=$(date +%s)\n'
                "          sleep 5\n"
                '          elapsed=$(( $(date +%s) - start ))\n'
                '          if [ "$elapsed" -gt 10 ]; then\n'
                '            echo "runner was slow"\n'
                "            exit 1\n          fi\n",
                "          python3 - <<'PY'\n"
                "          import time\n"
                "          start = time.monotonic()\n"
                "          elapsed = time.monotonic() - start\n"
                "          if elapsed > 10:\n"
                "              raise SystemExit(1)\n"
                "          PY\n",
            )
        )
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("K-151", findings[0][3])

    def test_plain_failure_without_timing_passes_p114(self):
        self.write_workflow(
            WORKFLOW.replace(
                '          start=$(date +%s)\n'
                "          sleep 5\n"
                '          elapsed=$(( $(date +%s) - start ))\n'
                '          if [ "$elapsed" -gt 10 ]; then\n'
                '            echo "runner was slow"\n'
                "            exit 1\n          fi\n",
                "          if [ ! -f pyproject.toml ]; then\n"
                '            echo "missing"\n'
                "            exit 1\n          fi\n",
            )
        )
        self.assertEqual(self.findings(), [])

    def test_canonical_workflows_pass_p114(self):
        self.assertEqual(guard.check_findings(ROOT, "KingVacua/pre-push-audit"), [])
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_timing_failure_guard.py"),
                ROOT,
                "--repo-name",
                "KingVacua/pre-push-audit",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)


if __name__ == "__main__":
    unittest.main()
