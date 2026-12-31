"""Tests for rule P117: free run cap numbers stay in line with the config (K-196)."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_caps_drift as guard  # noqa: E402

CONFIG = {
    "daily_cap": 10,
    "account_daily_cap": 2,
    "family_weekly_cap": 15,
    "account_weekly_cap": 6,
}
REPO = "KingVacua/pre-push-audit"


class CapsDriftP117Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.write(
            "config/free-owner-run.json",
            json.dumps(dict(CONFIG, schema_version=1), indent=2) + "\n",
        )
        self.write(
            "README.md",
            "- `daily_cap`: 10 free runs per Minneapolis day.\n"
            "- `account_daily_cap`: 2 free runs per GitHub account per Minneapolis day.\n"
            "- `family_weekly_cap`: 15 allowed free runs per repository family.\n"
            "- `account_weekly_cap`: 6 allowed free runs per GitHub account.\n",
        )
        self.write(
            "docs/OPERATIONS.md",
            "- Daily cap for free runs is 10; the 10-run daily cap still applies.\n",
        )
        self.write(
            "docs/SERVICE-RUNBOOK.md",
            "- Limits: `daily_cap` 10, `account_daily_cap` 2, "
            "`family_weekly_cap` 15, `account_weekly_cap` 6.\n",
        )
        self.write(
            "docs/CI-KNOWLEDGE.md",
            "Current free run caps: `daily_cap`: 10 and `family_weekly_cap`: 15.\n",
        )
        self.write(
            "docs/free-owner-run.md",
            "| `daily_cap` | 10 | Free runs per day. |\n"
            "| `account_daily_cap` | 2 | Free runs per account. |\n"
            "| `family_weekly_cap` | 15 | Allowed family runs. |\n"
            "| `account_weekly_cap` | 6 | Allowed account runs. |\n"
            "- The daily per-account cap stays 2.\n"
            "- Jermont set the rolling weekly caps to 15 for a family and 6 for an account.\n",
        )
        self.write(
            "tests/test_free_owner_run.py",
            "def make_config(folder, daily_cap=10, account_daily_cap=2, "
            "family_weekly_cap=15, account_weekly_cap=6):\n"
            "    return folder\n"
            "def gate_settings():\n"
            "    settings = {\n"
            '        "daily_cap": 10,\n'
            '        "account_daily_cap": 2,\n'
            '        "family_weekly_cap": 15,\n'
            '        "account_weekly_cap": 6,\n'
            "    }\n"
            "    return settings\n",
        )
        self.write(
            "scripts/free_owner_run.py",
            "# daily_cap stays in config/free-owner-run.json\n"
            "DEFAULT_DAILY_CAP = 10\n"
            "DEFAULT_ACCOUNT_DAILY_CAP = 2\n"
            "DEFAULT_FAMILY_WEEKLY_CAP = 15\n"
            "DEFAULT_ACCOUNT_WEEKLY_CAP = 6\n",
        )

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self, *extra):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "check_caps_drift.py"), self.root, *extra],
            capture_output=True,
            text=True,
        )

    def test_correct_docs_pass_p117(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])
        result = self.run_cli("--repo-name", REPO)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)

    def test_stale_doc_number_fails_p117(self):
        self.write(
            "README.md",
            "- `daily_cap`: 11 free runs per Minneapolis day.\n",
        )
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, REPO + "/README.md")
        self.assertEqual(line, 1)
        self.assertEqual(rule, "P117")
        self.assertIn("daily_cap", message)
        self.assertIn("11", message)
        self.assertIn("10", message)
        self.assertIn("K-196", message)
        result = self.run_cli("--repo-name", REPO)
        self.assertEqual(result.returncode, 1)
        self.assertIn("README.md:1: P117", result.stdout)

    def test_stale_service_and_operations_and_knowledge_fail_p117(self):
        self.write(
            "docs/SERVICE-RUNBOOK.md",
            "- Limits: `daily_cap` 10, `account_daily_cap` 2, "
            "`family_weekly_cap` 12, `account_weekly_cap` 6.\n",
        )
        self.write(
            "docs/OPERATIONS.md",
            "- The 9-run daily cap still applies to all accounts together.\n",
        )
        self.write(
            "docs/CI-KNOWLEDGE.md",
            "Current free run caps: `daily_cap`: 9 and `account_weekly_cap`: 6.\n",
        )
        findings = guard.check_findings(self.root, REPO)
        labels = {(item[0], item[3].split()[1]) for item in findings}
        self.assertIn((REPO + "/docs/SERVICE-RUNBOOK.md", "family_weekly_cap"), labels)
        self.assertIn((REPO + "/docs/CI-KNOWLEDGE.md", "daily_cap"), labels)
        operation_findings = [
            item for item in findings
            if item[0] == REPO + "/docs/OPERATIONS.md"
        ]
        self.assertTrue(operation_findings)
        self.assertTrue(any("daily_cap" in item[3] and "9" in item[3] for item in operation_findings))

    def test_stale_table_and_phrase_lines_fail_p117(self):
        self.write(
            "docs/free-owner-run.md",
            "| `account_weekly_cap` | 7 | Allowed account runs. |\n"
            "- The daily per-account cap stays 3.\n"
            "- Jermont set the rolling weekly caps to 14 for a family and 8 for an account.\n",
        )
        self.write(
            "README.md",
            "- `daily_cap`: 10 free runs per Minneapolis day.\n"
            "- 9-run daily cap still applies.\n",
        )
        findings = guard.check_findings(self.root, REPO)
        messages = [item[3] for item in findings]
        self.assertTrue(any("account_weekly_cap" in text and "7" in text for text in messages))
        self.assertTrue(any("daily_cap" in text and "9" in text for text in messages))
        self.assertTrue(any("account_daily_cap" in text and "3" in text for text in messages))
        self.assertTrue(any("family_weekly_cap" in text and "14" in text for text in messages))
        self.assertTrue(any("account_weekly_cap" in text and "8" in text for text in messages))

    def test_missing_config_plain_line_names_file(self):
        os.remove(os.path.join(self.root, "config", "free-owner-run.json"))
        out = io.StringIO()
        with redirect_stdout(out):
            code = guard.main([self.root])
        self.assertEqual(code, 1)
        text = out.getvalue()
        self.assertIn("config/free-owner-run.json", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(len(text.strip().splitlines()), 1)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("config/free-owner-run.json", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_bad_config_names_file(self):
        self.write("config/free-owner-run.json", "{not json")
        with self.assertRaises(guard.CapsConfigError) as caught:
            guard.check_findings(self.root, REPO)
        self.assertIn("config/free-owner-run.json", str(caught.exception))

    def test_history_examples_and_placeholders_are_skipped(self):
        self.write(
            "README.md",
            "Merged head 3dab1e55 kept the old `daily_cap`: 99 for reference.\n"
            "Run 52984913878 used `family_weekly_cap`: 42 in the old run.\n"
            "Example line: `account_daily_cap`: 77 is only an example.\n"
            "Placeholder: `daily_cap`: <number>.\n"
            "```\n`daily_cap`: 500\n```\n",
        )
        self.write(
            "docs/RUNBOOK.md",
            "### K-194 - old entry\n"
            "Fixed by: added `family_weekly_cap`: 88 and `account_weekly_cap`: 9.\n",
        )
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_stale_test_assertion_fails_p117(self):
        self.write(
            "tests/test_free_owner_run.py",
            "def make_config(folder, daily_cap=10, account_daily_cap=2, "
            "family_weekly_cap=15, account_weekly_cap=6):\n"
            "    return folder\n"
            "def gate_settings():\n"
            "    settings = {\n"
            '        "daily_cap": 10,\n'
            '        "account_daily_cap": 2,\n'
            '        "family_weekly_cap": 14,\n'
            '        "account_weekly_cap": 6,\n'
            "    }\n"
            "    return settings\n",
        )
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, REPO + "/tests/test_free_owner_run.py")
        self.assertEqual(rule, "P117")
        self.assertEqual(line, 7)
        self.assertIn("family_weekly_cap", message)
        self.assertIn("14", message)
        self.assertIn("15", message)

    def test_stale_code_default_and_comment_fail_p117(self):
        self.write(
            "scripts/free_owner_run.py",
            "# daily_cap: 12 in a stale comment\n"
            "DEFAULT_DAILY_CAP = 11\n"
            "DEFAULT_ACCOUNT_DAILY_CAP = 2\n"
            "DEFAULT_FAMILY_WEEKLY_CAP = 15\n"
            "DEFAULT_ACCOUNT_WEEKLY_CAP = 6\n",
        )
        findings = guard.check_findings(self.root, REPO)
        messages = [item[3] for item in findings]
        self.assertTrue(any("daily_cap" in text and "12" in text for text in messages))
        self.assertTrue(any("daily_cap" in text and "11" in text for text in messages))

    def test_check_all_runs_p117_and_skips_other_repos_without_feature(self):
        self.write("README.md", "- `daily_cap`: 11 free runs per Minneapolis day.\n")
        findings = check_all.check_repo(self.root, REPO)
        self.assertIn("P117", {item[2] for item in findings})
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        os.makedirs(os.path.join(empty.name, ".github", "workflows"))
        with open(os.path.join(empty.name, ".github", "workflows", "ci.yml"), "w", encoding="utf-8") as handle:
            handle.write("on: [push]\njobs: {}\n")
        sparse = check_all.check_repo(empty.name, "KingVacua/Orca")
        self.assertNotIn("P117", {item[2] for item in sparse})

    def test_check_all_reports_missing_config_for_canonical_feature_checkout(self):
        os.remove(os.path.join(self.root, "config", "free-owner-run.json"))
        findings = check_all.check_repo(self.root, REPO)
        p117 = [item for item in findings if item[2] == "P117"]
        self.assertTrue(p117)
        self.assertIn("config/free-owner-run.json", p117[0][3])

    def test_check_all_imports_the_checker(self):
        with mock.patch.object(check_all, "check_caps_drift", guard):
            self.assertTrue(callable(check_all.check_caps_drift.check_findings))


if __name__ == "__main__":
    unittest.main()
