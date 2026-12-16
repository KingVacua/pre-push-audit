"""Tests for the generated runbook and its drift check."""

import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import make_runbook  # noqa: E402
import runbook_check  # noqa: E402

CAUSES = """# CI causes

## 2026-12-17 - a workflow stopped on a missing secret (K-18) - pre-push-audit

Cause (K-18): the workflow opened with a guard on `GH_TOKEN`.

Evidence: run 123456789 (workflow `workflow checker`, step `Check every repository`) failed with `::error title=GH_TOKEN missing::`.

Fix: change `scripts/repo_list.py` and `contract/contract.json`.

Rule (K-18): run `python3 scripts/check_all.py` before pushing.
"""

NEW_ENTRY = """
## 2026-12-18 - a new cause appeared (K-19) - pre-push-audit

Cause (K-19): the example check stopped.

Evidence: run 987654321 (workflow `workflow checker`, step `Check every repository`).

Fix: change `scripts/example.py`.

Rule (K-19): run `python3 scripts/check_all.py` before pushing.
"""


class RunbookTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.causes = os.path.join(self.root, "plans", "knowledge", "ci-causes.md")
        self.runbook = os.path.join(self.root, "docs", "RUNBOOK.md")
        self.write_causes(CAUSES)

    def tearDown(self):
        self.temp.cleanup()

    def write_causes(self, text):
        os.makedirs(os.path.dirname(self.causes), exist_ok=True)
        with open(self.causes, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_script(self, script, *extra):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, script), "--root", self.root, *extra],
            capture_output=True,
            text=True,
        )

    def read_runbook(self):
        with open(self.runbook, encoding="utf-8") as handle:
            return handle.read()

    def write_runbook(self, text):
        os.makedirs(os.path.dirname(self.runbook), exist_ok=True)
        with open(self.runbook, "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_new_k_entry_appears_after_regeneration(self):
        first = self.run_script("make_runbook.py")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("### K-18 -", self.read_runbook())
        self.assertNotIn("K-19", self.read_runbook())

        self.write_causes(CAUSES + NEW_ENTRY)
        second = self.run_script("make_runbook.py")
        self.assertEqual(second.returncode, 0, second.stderr)
        text = self.read_runbook()
        self.assertIn("### K-19 - a new cause appeared", text)
        self.assertIn("`scripts/example.py`", text)
        self.assertIn("### K-18 -", text)
        check = self.run_script("runbook_check.py")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_removing_an_entry_from_the_runbook_fails_the_check(self):
        self.assertEqual(self.run_script("make_runbook.py").returncode, 0)
        text = self.read_runbook()
        text = re.sub(r"(?ms)^### K-18 - .*?(?=^## |\Z)", "", text, count=1)
        self.write_runbook(text)
        result = self.run_script("runbook_check.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing K-18", result.stdout)

    def test_removing_an_entry_from_the_causes_fails_the_check(self):
        self.write_causes(CAUSES + NEW_ENTRY)
        self.assertEqual(self.run_script("make_runbook.py").returncode, 0)
        self.write_causes(CAUSES)
        result = self.run_script("runbook_check.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("K-19 is no longer in ci-causes.md", result.stdout)

    def test_a_blank_generated_line_fails_the_check(self):
        self.assertEqual(self.run_script("make_runbook.py").returncode, 0)
        text = re.sub(r"(?m)^- What you see: .*$", "- What you see: ", self.read_runbook(), count=1)
        self.write_runbook(text)
        result = self.run_script("runbook_check.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("generated line is blank", result.stdout)

    def test_check_reports_a_blank_field_from_the_generator(self):
        entries = make_runbook.load_entries(self.causes)
        original = make_runbook.entry_lines
        try:
            make_runbook.entry_lines = lambda entry: [("What you see", "")]
            findings = runbook_check.check(entries, make_runbook.render(entries))
        finally:
            make_runbook.entry_lines = original
        self.assertTrue(any("generated line" in finding and "blank" in finding for finding in findings))

    def test_shipped_runbook_matches_the_source(self):
        entries = make_runbook.load_entries(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"))
        with open(os.path.join(ROOT, "docs", "RUNBOOK.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(runbook_check.check(entries, text), [])
        ids = [entry["id"] for entry in entries]
        self.assertTrue(ids)
        for entry_id in ids:
            self.assertIn("### %s - " % entry_id, text)

    def test_runbook_has_the_three_groups_in_order(self):
        text = self.read_runbook() if os.path.exists(self.runbook) else ""
        if not text:
            self.assertEqual(self.run_script("make_runbook.py").returncode, 0)
            text = make_runbook.render(make_runbook.load_entries(self.causes))
        self.assertIn("## Fix it yourself in GitHub", text)
        self.assertIn("## Fixes that need a code change", text)
        self.assertIn("## Secrets or settings only you can create", text)
        self.assertLess(
            text.index("## Fix it yourself in GitHub"),
            text.index("## Fixes that need a code change"),
        )
        self.assertLess(
            text.index("## Fixes that need a code change"),
            text.index("## Secrets or settings only you can create"),
        )

    def test_checker_workflow_runs_the_runbook_check(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/runbook_check.py", workflow)


if __name__ == "__main__":
    unittest.main()
