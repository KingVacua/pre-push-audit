"""Tests for rule P123: owner_dues must never bill demo or KingVacua own repos (K-206)."""

import os
import tempfile
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_owner_dues_billing_guard as guard  # noqa: E402
import knowledge_check  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "owner_dues_billing_guard")
REPO = "KingVacua/example"
CUSTOMERS_DIR_NAME = "custom" + "ers"


def fixture(name):
    return os.path.join(FIXTURES, name)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def line_of(text, needle):
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    raise AssertionError("missing line: %r" % needle)


class OwnerDuesBillingGuardP123Test(unittest.TestCase):
    def assert_owner_finding(self, findings, needle):
        self.assertTrue(findings)
        matching = [
            item
            for item in findings
            if item[2] == "P123"
            and "K-206" in item[3]
            and item[0] == REPO + "/scripts/owner_dues.py"
            and item[1] >= 1
            and needle.lower() in item[3].lower()
        ]
        self.assertTrue(matching, "\n".join(item[3] for item in findings))
        for label, line, rule, message in findings:
            self.assertEqual(rule, "P123")
            self.assertIn("K-206", message)
            self.assertEqual(label, REPO + "/scripts/owner_dues.py")
            self.assertGreaterEqual(line, 1)

    def test_demo_billed_fixture_fails_with_p123_and_k206(self):
        findings = guard.check_findings(fixture("demo_billed"), REPO)
        self.assert_owner_finding(findings, "demo")

    def test_owner_billed_fixture_fails_with_p123_and_k206(self):
        findings = guard.check_findings(fixture("owner_billed"), REPO)
        self.assert_owner_finding(findings, "OWN_OWNER")

    def test_missing_skipped_count_fails_with_p123_and_k206(self):
        findings = guard.check_findings(fixture("no_skipped_count"), REPO)
        self.assert_owner_finding(findings, "Skipped entries")

    def test_marker_dropped_fixture_fails_with_p123_and_k206(self):
        findings = guard.check_findings(fixture("marker_dropped"), REPO)
        self.assertTrue(findings)
        matching = [
            item
            for item in findings
            if item[2] == "P123"
            and "K-206" in item[3]
            and item[0] == REPO + "/scripts/add_customer_from_request.py"
            and item[1] >= 1
            and "demo" in item[3].lower()
        ]
        self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_unmarked_index_entry_fails_with_p123_and_k206(self):
        findings = guard.check_findings(fixture("index_unmarked"), REPO)
        self.assertTrue(findings)
        matching = [
            item
            for item in findings
            if item[2] == "P123"
            and "K-206" in item[3]
            and item[0] == REPO + "/" + CUSTOMERS_DIR_NAME + "/index.json"
            and item[1] >= 1
            and "demo" in item[3].lower()
        ]
        self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_clean_fixture_and_repo_without_money_files_pass(self):
        self.assertEqual(guard.check_findings(fixture("clean"), REPO), [])
        self.assertEqual(guard.check_findings(fixture("no_relevant_files"), REPO), [])

    def test_this_repo_has_zero_findings(self):
        findings = guard.check_findings(ROOT, "KingVacua/pre-push-audit")
        self.assertEqual(findings, [], "\n".join(item[3] for item in findings))

    def test_cli_reports_file_line_and_summary(self):
        bad = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_owner_dues_billing_guard.py"),
                fixture("demo_billed"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        lines = bad.stdout.strip().splitlines()
        self.assertIn("P123", lines[0])
        self.assertIn("K-206", lines[0])
        self.assertIn("scripts/owner_dues.py:", lines[0])
        self.assertTrue(lines[-1].endswith(" findings"), lines[-1])
        good = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_owner_dues_billing_guard.py"),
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

    def test_break_demo_owner_and_count_in_real_owner_dues_fails(self):
        original = read(os.path.join(ROOT, "scripts", "owner_dues.py"))
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            copied = os.path.join(scripts, "owner_dues.py")
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(original)
            self.assertEqual(guard.check_findings(target, REPO), [])

            demo_line = '    if entry.get("demo") is True:'
            self.assertIn(demo_line, original)
            broken = original.replace(demo_line, '    if entry.get("demo") is False:', 1)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, 'if entry.get("demo") is False:')
            matching = [
                item
                for item in findings
                if item[2] == "P123"
                and "K-206" in item[3]
                and item[0] == REPO + "/scripts/owner_dues.py"
                and item[1] == expected_line
                and "demo" in item[3].lower()
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            owner_line = (
                "    return _repository_owner(folder, customers_dir, entry, repository) == OWN_OWNER"
            )
            self.assertIn(owner_line, original)
            broken = original.replace(owner_line, "    return False", 1)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, "def _is_skipped(")
            matching = [
                item
                for item in findings
                if item[2] == "P123"
                and "K-206" in item[3]
                and item[0] == REPO + "/scripts/owner_dues.py"
                and item[1] == expected_line
                and "OWN_OWNER" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            skipped_line = (
                '        "Skipped entries: %d (demo or own-repo, not billed)." % len(skipped),\n'
            )
            self.assertIn(skipped_line, original)
            broken = original.replace(skipped_line, "", 1)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, "def render_body(")
            matching = [
                item
                for item in findings
                if item[2] == "P123"
                and "K-206" in item[3]
                and item[0] == REPO + "/scripts/owner_dues.py"
                and item[1] == expected_line
                and "Skipped entries" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_break_marker_and_index_in_real_files_fails(self):
        original = read(os.path.join(ROOT, "scripts", "add_customer_from_request.py"))
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            copied = os.path.join(scripts, "add_customer_from_request.py")
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(original)
            self.assertEqual(guard.check_findings(target, REPO), [])

            block = (
                '            if old.get("demo") is True:\n'
                '                entry["demo"] = True\n'
            )
            self.assertIn(block, original)
            broken = original.replace(block, "", 1)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, "def refresh_index(")
            matching = [
                item
                for item in findings
                if item[2] == "P123"
                and "K-206" in item[3]
                and item[0] == REPO + "/scripts/add_customer_from_request.py"
                and item[1] == expected_line
                and "demo" in item[3].lower()
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            os.remove(copied)
            customers = os.path.join(target, "customers")
            os.makedirs(customers)
            index = os.path.join(customers, "index.json")
            original_index = read(os.path.join(ROOT, CUSTOMERS_DIR_NAME, "index.json"))
            with open(index, "w", encoding="utf-8") as handle:
                handle.write(original_index)
            self.assertEqual(guard.check_findings(target, REPO), [])

            broken_index = original_index.replace('"demo": true', '"demo": false', 1)
            self.assertNotEqual(broken_index, original_index)
            with open(index, "w", encoding="utf-8") as handle:
                handle.write(broken_index)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken_index, '"folder": "KingVacua-pre-push-audit"')
            matching = [
                item
                for item in findings
                if item[2] == "P123"
                and "K-206" in item[3]
                and item[0] == REPO + "/" + CUSTOMERS_DIR_NAME + "/index.json"
                and item[1] == expected_line
                and "demo" in item[3].lower()
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_wired_into_check_all_knowledge_workflow_readme_and_docs(self):
        self.assertIn(
            ("P123", "check_owner_dues_billing_guard.py"), check_all.RULE_SCRIPTS
        )
        self.assertEqual(
            knowledge_check.RULE_SCRIPT_DEFAULTS.get(123),
            "check_owner_dues_billing_guard",
        )
        readme = read(os.path.join(ROOT, "README.md"))
        self.assertIn("| P123 |", readme)
        self.assertIn("scripts/check_owner_dues_billing_guard.py", readme)
        audit = read(os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"))
        self.assertIn("scripts/check_owner_dues_billing_guard.py", audit)
        checker = read(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"))
        self.assertIn("scripts/check_owner_dues_billing_guard.py", checker)
        operations = read(os.path.join(ROOT, "docs", "OPERATIONS.md"))
        self.assertIn("check_owner_dues_billing_guard.py", operations)
        runbook = read(os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"))
        self.assertIn("check_owner_dues_billing_guard.py", runbook)
        breaks = read(os.path.join(ROOT, "reports", "guard-breaks-2026-12-17.md"))
        self.assertIn("| P123 |", breaks)
        causes = read(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"))
        self.assertIn("Guard: P123", causes)
        self.assertIn("(K-206)", causes)
        report = read(os.path.join(ROOT, "reports", "no-automated-guard.md"))
        self.assertNotIn("K-202 - owner dues billed a KingVacua demo repository", report)


if __name__ == "__main__":
    unittest.main()
