"""Tests for rule P122: owner_dues must treat closed month issues as existing (K-205)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_owner_dues_issue_guard as guard  # noqa: E402
import knowledge_check  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "owner_dues_issue_guard")
REPO = "KingVacua/example"


def fixture(name):
    return os.path.join(FIXTURES, name)


class OwnerDuesIssueGuardP122Test(unittest.TestCase):
    def test_open_only_query_fails_with_p122_and_k205(self):
        findings = guard.check_findings(fixture("open_only"), REPO)
        self.assertTrue(findings)
        for label, line, rule, message in findings:
            self.assertEqual(rule, "P122")
            self.assertIn("K-205", message)
            self.assertEqual(label, REPO + "/scripts/owner_dues.py")
            self.assertGreaterEqual(line, 1)
        expected = [item for item in findings if "state=all" in item[3]]
        self.assertTrue(expected, "\n".join(item[3] for item in findings))

    def test_closed_state_skip_fails_with_p122_and_k205(self):
        findings = guard.check_findings(fixture("closed_skip"), REPO)
        self.assertTrue(findings)
        for label, line, rule, message in findings:
            self.assertEqual(rule, "P122")
            self.assertIn("K-205", message)
            self.assertEqual(label, REPO + "/scripts/owner_dues.py")
            self.assertGreaterEqual(line, 1)
        expected = [
            item for item in findings if "filters issues by state" in item[3]
        ]
        self.assertTrue(expected, "\n".join(item[3] for item in findings))

    def test_clean_fixture_and_repo_without_owner_dues_pass(self):
        self.assertEqual(guard.check_findings(fixture("clean"), REPO), [])
        self.assertEqual(guard.check_findings(fixture("no_owner_dues"), REPO), [])

    def test_this_repo_has_zero_findings(self):
        findings = guard.check_findings(ROOT, "KingVacua/pre-push-audit")
        self.assertEqual(findings, [], "\n".join(item[3] for item in findings))

    def test_cli_reports_file_line_and_summary(self):
        bad = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_owner_dues_issue_guard.py"),
                fixture("open_only"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        lines = bad.stdout.strip().splitlines()
        self.assertIn("P122", lines[0])
        self.assertIn("K-205", lines[0])
        self.assertIn("scripts/owner_dues.py:", lines[0])
        self.assertTrue(lines[-1].endswith(" findings"), lines[-1])
        good = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_owner_dues_issue_guard.py"),
                fixture("clean"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.strip(), "0 findings")

    def test_break_state_filter_in_real_owner_dues_fails(self):
        source = os.path.join(ROOT, "scripts", "owner_dues.py")
        with open(source, encoding="utf-8") as handle:
            original = handle.read()
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            copied = os.path.join(scripts, "owner_dues.py")
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(original)
            self.assertEqual(guard.check_findings(target, REPO), [])

            needle = '        if str(issue.get("title") or "") == title:\n'
            self.assertIn(needle, original)
            broken = original.replace(
                needle,
                '        if str(issue.get("state") or "") == "closed":\n'
                "            continue\n" + needle,
                1,
            )
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P122"
                and "K-205" in item[3]
                and item[0] == REPO + "/scripts/owner_dues.py"
                and "filters issues by state" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            query_needle = '"state": "all",'
            self.assertIn(query_needle, original)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(original.replace(query_needle, '"state": "open",', 1))
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P122"
                and "K-205" in item[3]
                and item[0] == REPO + "/scripts/owner_dues.py"
                and "state=all" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_wired_into_check_all_knowledge_workflow_readme_and_docs(self):
        self.assertIn(
            ("P122", "check_owner_dues_issue_guard.py"), check_all.RULE_SCRIPTS
        )
        self.assertEqual(
            knowledge_check.RULE_SCRIPT_DEFAULTS.get(122),
            "check_owner_dues_issue_guard",
        )
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("| P122 |", readme)
        self.assertIn("scripts/check_owner_dues_issue_guard.py", readme)
        with open(
            os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"),
            encoding="utf-8",
        ) as handle:
            audit = handle.read()
        self.assertIn("scripts/check_owner_dues_issue_guard.py", audit)
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            checker = handle.read()
        self.assertIn("scripts/check_owner_dues_issue_guard.py", checker)
        with open(os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8") as handle:
            operations = handle.read()
        self.assertIn("check_owner_dues_issue_guard.py", operations)
        with open(
            os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"), encoding="utf-8"
        ) as handle:
            runbook = handle.read()
        self.assertIn("check_owner_dues_issue_guard.py", runbook)
        with open(
            os.path.join(ROOT, "reports", "guard-breaks-2026-12-17.md"),
            encoding="utf-8",
        ) as handle:
            breaks = handle.read()
        self.assertIn("| P122 |", breaks)
        with open(
            os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"),
            encoding="utf-8",
        ) as handle:
            causes = handle.read()
        self.assertIn("(K-205)", causes)


if __name__ == "__main__":
    unittest.main()
