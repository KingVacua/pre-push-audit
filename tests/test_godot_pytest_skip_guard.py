"""Tests for rule P113: the pre-push hook skips pytest exit 5 as no Python tests."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
HOOK = os.path.join(ROOT, "hooks", "pre-push-audit.sh")
REPO = "KingVacua/pre-push-audit"

sys.path.insert(0, SCRIPTS)
import check_godot_pytest_skip_guard as guard  # noqa: E402


def read_hook():
    with open(HOOK, encoding="utf-8") as handle:
        return handle.read()


class GodotPytestSkipP113Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        os.makedirs(os.path.join(self.root, "hooks"), exist_ok=True)
        self.hook_path = os.path.join(self.root, "hooks", "pre-push-audit.sh")

    def write_hook(self, text):
        with open(self.hook_path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_cli(self):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "check_godot_pytest_skip_guard.py"), self.root, "--repo-name", REPO],
            capture_output=True,
            text=True,
        )

    def test_correct_hook_passes_p113(self):
        self.write_hook(read_hook())
        self.assertEqual(guard.check_findings(self.root, REPO), [])
        self.assertEqual(guard.check(self.root, REPO), [])

    def test_missing_skip_fails_p113(self):
        text = read_hook().replace(
            '  if [ "$label" = "pytest" ] && [ "$STEP_STATUS" -eq 5 ]; then\n'
            '    record SKIP "tests" "skipped — pytest found no tests"\n'
            '    warn "no Python tests were found (pytest exit 5) — tests gate skipped"\n'
            '    return 0\n'
            '  fi\n\n',
            "",
        )
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_skip_on_exit_1_fails_p113(self):
        text = read_hook().replace("[ \"$STEP_STATUS\" -eq 5 ]", "[ \"$STEP_STATUS\" -eq 1 ]")
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_skip_for_any_runner_fails_p113(self):
        text = read_hook().replace('if [ "$label" = "pytest" ] && [ "$STEP_STATUS" -eq 5 ]; then',
                                   'if [ "$STEP_STATUS" -eq 5 ]; then')
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_no_visible_line_fails_p113(self):
        text = read_hook().replace('    warn "no Python tests were found (pytest exit 5) — tests gate skipped"\n', "")
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_silent_skip_fails_p113(self):
        text = read_hook().replace('    record SKIP "tests" "skipped — pytest found no tests"\n', "")
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_no_failure_path_fails_p113(self):
        text = read_hook().replace('    record FAIL "tests" "$label exited $STEP_STATUS"\n', "")
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_no_show_failures_fails_p113(self):
        text = read_hook().replace('    show_failures "$STEP_OUT" 20\n', "")
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_no_unittest_fallback_fails_p113(self):
        text = read_hook().replace('  elif [ -d tests ] && compgen -G "tests/test_*.py" >/dev/null 2>&1', '  elif false')
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_skip_after_failure_fails_p113(self):
        # move skip block to after failure path by removing original and appending before final fi in check_tests? 
        # Simpler: place skip condition after show_failures by swapping: remove original, insert after a show_failures line.
        text = read_hook()
        block = ('  if [ "$label" = "pytest" ] && [ "$STEP_STATUS" -eq 5 ]; then\n'
                 '    record SKIP "tests" "skipped — pytest found no tests"\n'
                 '    warn "no Python tests were found (pytest exit 5) — tests gate skipped"\n'
                 '    return 0\n'
                 '  fi\n\n')
        text = text.replace(block, "")
        text = text.replace('    show_failures "$STEP_OUT" 20\n  fi\n', '    show_failures "$STEP_OUT" 20\n  fi\n\n' + block, 1)
        self.write_hook(text)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_truncated_hook_fails_p113(self):
        self.write_hook(read_hook()[:200])
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)

    def test_unreadable_not_applicable(self):
        # non-canonical repo without hook is skipped
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        self.assertEqual(guard.check_findings(empty, "KingVacua/other"), [])

    def test_cli_prints_zero_on_clean(self):
        self.write_hook(read_hook())
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)


if __name__ == "__main__":
    unittest.main()
