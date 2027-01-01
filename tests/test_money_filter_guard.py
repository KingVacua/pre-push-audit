"""Tests for rule P121: reject copied money filters and EXAMPLE- checks (K-204)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_money_filter_guard as guard  # noqa: E402
import knowledge_check  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "money_filter_guard")
REPO = "KingVacua/example"


def fixture(name):
    return os.path.join(FIXTURES, name)


class MoneyFilterGuardP121Test(unittest.TestCase):
    def test_copied_filter_fails_with_p121_and_k204(self):
        findings = guard.check_findings(fixture("copied"), REPO)
        self.assertTrue(findings)
        for label, line, rule, message in findings:
            self.assertEqual(rule, "P121")
            self.assertIn("K-204", message)
            self.assertEqual(label, REPO + "/scripts/billing.py")
            self.assertGreaterEqual(line, 1)
        expected = [
            item for item in findings if "EXAMPLE-" in item[3]
        ]
        self.assertTrue(expected, "\n".join(item[3] for item in findings))

    def test_helper_calling_fixture_passes(self):
        self.assertEqual(guard.check_findings(fixture("helper_calls"), REPO), [])
        self.assertEqual(guard.check_findings(fixture("helper"), REPO), [])

    def test_helper_file_and_allow_listed_file_not_flagged(self):
        helper = guard.check_findings(fixture("helper"), REPO)
        self.assertEqual(helper, [])
        allowed = guard.check_findings(fixture("allow_listed"), REPO)
        self.assertEqual(allowed, [])
        self.assertIn("scripts/owner_dues.py", guard.ALLOWED_FILES)
        self.assertIn("scripts/add_customer_from_request.py", guard.ALLOWED_FILES)
        self.assertIn("app/customers.py", guard.ALLOWED_FILES)
        self.assertIn("scripts/link_check.py", guard.ALLOWED_FILES)
        for rel, reason in guard.ALLOWED_FILES.items():
            self.assertTrue(rel.endswith(".py"), rel)
            self.assertTrue(str(reason).strip(), rel)
            self.assertNotIn("\n", reason)

    def test_this_repo_has_zero_findings(self):
        findings = guard.check_findings(ROOT, "KingVacua/pre-push-audit")
        self.assertEqual(findings, [], "\n".join(item[3] for item in findings))

    def test_cli_reports_file_line_and_summary(self):
        bad = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_money_filter_guard.py"),
                fixture("copied"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        lines = bad.stdout.strip().splitlines()
        self.assertIn("P121", lines[0])
        self.assertIn("K-204", lines[0])
        self.assertIn("scripts/billing.py:", lines[0])
        self.assertTrue(lines[-1].endswith(" findings"), lines[-1])
        good = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_money_filter_guard.py"),
                fixture("helper_calls"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.strip(), "0 findings")

    def test_break_copied_filter_in_real_money_script_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            source = os.path.join(ROOT, "scripts", "money_summary.py")
            copied = os.path.join(scripts, "money_summary.py")
            shutil.copy(source, copied)
            self.assertEqual(guard.check_findings(target, REPO), [])
            with open(copied, encoding="utf-8") as handle:
                text = handle.read()
            needle = "    customers = owner_dues.list_customers(customers_dir)"
            self.assertIn(needle, text)
            replacement = (
                "    customers = [\n"
                "        name\n"
                "        for name in sorted(os.listdir(customers_dir))\n"
                "        if not name.upper().startswith(\"EXAMPLE-\")\n"
                "        and not name.casefold().startswith(\"kingvacua-\")\n"
                "    ]"
            )
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(text.replace(needle, replacement))
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P121"
                and "K-204" in item[3]
                and item[0] == REPO + "/scripts/money_summary.py"
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))
            self.assertTrue(
                any("EXAMPLE-" in item[3] for item in matching),
                "\n".join(item[3] for item in matching),
            )

    def test_wired_into_check_all_knowledge_workflow_readme_and_docs(self):
        self.assertIn(("P121", "check_money_filter_guard.py"), check_all.RULE_SCRIPTS)
        self.assertEqual(
            knowledge_check.RULE_SCRIPT_DEFAULTS.get(121),
            "check_money_filter_guard",
        )
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("| P121 |", readme)
        self.assertIn("scripts/check_money_filter_guard.py", readme)
        with open(
            os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"),
            encoding="utf-8",
        ) as handle:
            audit = handle.read()
        self.assertIn("scripts/check_money_filter_guard.py", audit)
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            checker = handle.read()
        self.assertIn("scripts/check_money_filter_guard.py", checker)
        with open(os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8") as handle:
            operations = handle.read()
        self.assertIn("check_money_filter_guard.py", operations)
        with open(
            os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"), encoding="utf-8"
        ) as handle:
            runbook = handle.read()
        self.assertIn("check_money_filter_guard.py", runbook)
        with open(
            os.path.join(ROOT, "reports", "guard-breaks-2026-12-17.md"),
            encoding="utf-8",
        ) as handle:
            breaks = handle.read()
        self.assertIn("| P121 |", breaks)


if __name__ == "__main__":
    unittest.main()
