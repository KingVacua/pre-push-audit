"""Tests for rule P33: the VacuaInterval K-19 registry baseline guard exists."""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import hardening_rules as hr  # noqa: E402

TARGET = "KingVacua/VacuaInterval"
WORKFLOW = ".github/workflows/book-vacua-registry-baseline.yml"
TEST_FILE = "projects/BOOK-VACUA/adaptive/review_watch/test_refresh_registry.py"


class CrossRepoGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.write(WORKFLOW, "steps:\n  - run: python3 projects/BOOK-VACUA/adaptive/review_watch/refresh_registry.py --check\n")
        self.write(TEST_FILE, "def test_stale_source_commit_fails_even_when_sources_match_head():\n    pass\n")

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def remove(self, rel):
        os.remove(os.path.join(self.tmp, rel.replace("/", os.sep)))

    def p33(self, repo_name=TARGET):
        return [f for f in hr.check_repo(self.tmp, repo_name) if f[2] == "P33"]

    def test_clean_vacuainterval_passes(self):
        self.assertEqual(self.p33(), [])

    def test_other_repo_is_skipped(self):
        self.remove(WORKFLOW)
        self.assertEqual(self.p33("KingVacua/pre-push-audit"), [])

    def test_missing_workflow_fails_with_k19(self):
        self.remove(WORKFLOW)
        found = self.p33()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][2], "P33")
        self.assertIn("K-19", found[0][3])

    def test_workflow_without_check_command_fails(self):
        self.write(WORKFLOW, "steps:\n  - run: echo ok\n")
        found = self.p33()
        self.assertEqual(len(found), 1)
        self.assertIn("refresh_registry.py --check", found[0][3])

    def test_missing_test_file_fails_with_k19(self):
        self.remove(TEST_FILE)
        found = self.p33()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][2], "P33")
        self.assertIn("K-19", found[0][3])

    def test_missing_test_case_fails(self):
        self.write(TEST_FILE, "def test_something_else():\n    pass\n")
        found = self.p33()
        self.assertEqual(len(found), 1)
        self.assertIn("test_stale_source_commit_fails_even_when_sources_match_head", found[0][3])

    def test_check_all_includes_p33(self):
        self.remove(WORKFLOW)
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, TARGET)}
        self.assertIn("P33", rules)


if __name__ == "__main__":
    unittest.main()
