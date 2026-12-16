"""Tests for scripts/operations_check.py and docs/OPERATIONS.md."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import operations_check  # noqa: E402

PAGE = """# Operations

- `.github/workflows/ci.yml`
- `scripts/check_all.py`
- `status/health.json`
"""


class OperationsCheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write(".github/workflows/ci.yml", "name: ci\non:\n  push:\n")
        self.write("scripts/check_all.py", "# check\n")
        self.write("status/health.json", "{}\n")
        self.write("docs/OPERATIONS.md", PAGE)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as handle:
            return handle.read()

    def run_script(self):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "operations_check.py"), "--root", self.root],
            capture_output=True,
            text=True,
        )

    def test_missing_workflow_fails(self):
        self.write("docs/OPERATIONS.md", PAGE.replace(".github/workflows/ci.yml", ".github/workflows/missing.yml"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("workflow `.github/workflows/missing.yml` does not exist", result.stdout)

    def test_stale_entry_fails(self):
        self.write(
            ".github/workflows/new.yml",
            "name: new\non:\n  schedule:\n    - cron: '0 0 * * *'\n",
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("scheduled workflow `.github/workflows/new.yml` is missing from the list", result.stdout)

    def test_missing_status_file_fails(self):
        os.remove(os.path.join(self.root, "status", "health.json"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("status file `status/health.json` does not exist", result.stdout)

    def test_missing_script_fails(self):
        os.remove(os.path.join(self.root, "scripts", "check_all.py"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("script `scripts/check_all.py` does not exist", result.stdout)

    def test_shipped_file_passes(self):
        result = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "operations_check.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Operations page matches the repository.", result.stdout)

    def test_checker_workflow_runs_the_operations_check(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/operations_check.py", workflow)
        self.assertLess(
            workflow.index("python3 scripts/runbook_check.py"),
            workflow.index("python3 scripts/operations_check.py"),
        )


if __name__ == "__main__":
    unittest.main()
