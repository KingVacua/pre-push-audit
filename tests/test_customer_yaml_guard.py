"""Tests for rule P124: customer workflow YAML must stay strict and accept valid forms (K-207)."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_customer_yaml_guard as guard  # noqa: E402
import knowledge_check  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "customer_yaml_guard")
REPO = "KingVacua/example"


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


class CustomerYamlGuardP124Test(unittest.TestCase):
    def assert_finding(self, findings, rel, needle):
        matching = [
            item
            for item in findings
            if item[2] == "P124"
            and "K-207" in item[3]
            and item[0] == REPO + "/" + rel
            and item[1] >= 1
            and needle.lower() in item[3].lower()
        ]
        self.assertTrue(matching, "\n".join(item[3] for item in findings))
        for _label, _line, rule, message in findings:
            self.assertEqual(rule, "P124")
            self.assertIn("K-207", message)

    def test_flow_join_removed_fixture_fails_with_p124_and_k207(self):
        findings = guard.check_findings(fixture("flow_join_removed"), REPO)
        self.assert_finding(findings, "scripts/workflow_text.py", "_flow_tail")

    def test_strict_removed_fixture_fails_with_p124_and_k207(self):
        findings = guard.check_findings(fixture("strict_removed"), REPO)
        self.assert_finding(findings, "scripts/check_workflow_state.py", "strict=True")

    def test_fallback_removed_fixture_fails_with_p124_and_k207(self):
        findings = guard.check_findings(fixture("fallback_removed"), REPO)
        self.assert_finding(findings, "scripts/customer_scan.py", "Medium fallback")

    def test_repo_without_customer_yaml_files_passes(self):
        self.assertEqual(guard.check_findings(fixture("no_relevant_files"), REPO), [])

    def test_this_repo_has_zero_findings(self):
        findings = guard.check_findings(ROOT, "KingVacua/pre-push-audit")
        self.assertEqual(findings, [], "\n".join(item[3] for item in findings))

    def test_cli_reports_file_line_and_summary(self):
        bad = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_customer_yaml_guard.py"),
                fixture("strict_removed"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        lines = bad.stdout.strip().splitlines()
        self.assertIn("P124", lines[0])
        self.assertIn("K-207", lines[0])
        self.assertIn("scripts/check_workflow_state.py:", lines[0])
        self.assertTrue(lines[-1].endswith(" findings"), lines[-1])
        good = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_customer_yaml_guard.py"),
                fixture("no_relevant_files"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.strip(), "0 findings")

    def test_break_yaml_parser_checks_on_real_workflow_text_fails(self):
        original = read(os.path.join(ROOT, "scripts", "workflow_text.py"))
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            copied = os.path.join(scripts, "workflow_text.py")
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(original)
            self.assertEqual(guard.check_findings(target, REPO), [])

            flow_line = "        tail = _flow_tail(content)"
            self.assertIn(flow_line, original)
            broken = original.replace(flow_line, '        tail = ""', 1)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, "def load_yaml(")
            matching = [
                item
                for item in findings
                if item[2] == "P124"
                and item[0] == REPO + "/scripts/workflow_text.py"
                and item[1] == expected_line
                and "_flow_tail" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            flow_validate = "    _validate_flow(t, line, strict)"
            self.assertIn(flow_validate, original)
            broken = original.replace(flow_validate, "", 1)
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P124"
                and item[0] == REPO + "/scripts/workflow_text.py"
                and "_validate_flow" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            anchor_line = "            r\":\\s*(?:&([A-Za-z0-9_.-]+)\\s+)?([|>])(?:[+-]?[1-9]|[1-9][+-]?|[+-])?\\s*$\","
            self.assertIn(anchor_line, original)
            anchor_list_line = "                r\"^-[ ]*(?:&([A-Za-z0-9_.-]+)\\s+)?([|>])(?:[+-]?[1-9]|[1-9][+-]?|[+-])?\\s*$\","
            self.assertIn(anchor_list_line, original)
            broken = original.replace(
                anchor_line,
                "            r\":\\s*([|>])(?:[+-]?[1-9]|[1-9][+-]?|[+-])?\\s*$\",",
                1,
            ).replace(
                anchor_list_line,
                "                r\"^-[ ]*([|>])(?:[+-]?[1-9]|[1-9][+-]?|[+-])?\\s*$\",",
                1,
            )
            with open(copied, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P124"
                and item[0] == REPO + "/scripts/workflow_text.py"
                and "anchored block scalar regexes" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_break_strict_parse_paths_on_real_state_and_customer_scan_fails(self):
        state_original = read(os.path.join(ROOT, "scripts", "check_workflow_state.py"))
        scan_original = read(os.path.join(ROOT, "scripts", "customer_scan.py"))
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            scripts = os.path.join(target, "scripts")
            os.makedirs(scripts)
            state_path = os.path.join(scripts, "check_workflow_state.py")
            scan_path = os.path.join(scripts, "customer_scan.py")
            with open(state_path, "w", encoding="utf-8") as handle:
                handle.write(state_original)
            with open(scan_path, "w", encoding="utf-8") as handle:
                handle.write(scan_original)
            self.assertEqual(guard.check_findings(target, REPO), [])

            strict_line = "            doc = check_workflows.load_yaml(text, strict=True)"
            self.assertIn(strict_line, state_original)
            broken = state_original.replace(
                strict_line,
                "            doc = check_workflows.load_yaml(text, strict=False)",
                1,
            )
            with open(state_path, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, "load_yaml(text, strict=False)")
            matching = [
                item
                for item in findings
                if item[2] == "P124"
                and item[0] == REPO + "/scripts/check_workflow_state.py"
                and item[1] == expected_line
                and "strict=True" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            raw_line = '        raw = check_workflow_state.check_findings(root, "")'
            self.assertIn(raw_line, scan_original)
            broken = scan_original.replace(raw_line, "        raw = []", 1)
            with open(scan_path, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            expected_line = line_of(broken, "def _state_findings(")
            matching = [
                item
                for item in findings
                if item[2] == "P124"
                and item[0] == REPO + "/scripts/customer_scan.py"
                and item[1] == expected_line
                and "check_workflow_state.check_findings" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

            fallback_line = '        "medium",\n        "Workflow state needs attention",'
            self.assertIn(fallback_line, scan_original)
            broken = scan_original.replace(
                fallback_line,
                '        "low",\n        "Workflow state needs attention",',
                1,
            )
            with open(scan_path, "w", encoding="utf-8") as handle:
                handle.write(broken)
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P124"
                and item[0] == REPO + "/scripts/customer_scan.py"
                and "Medium fallback" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_wired_into_check_all_knowledge_workflow_readme_and_docs(self):
        self.assertIn(
            ("P124", "check_customer_yaml_guard.py"), check_all.RULE_SCRIPTS
        )
        self.assertEqual(
            knowledge_check.RULE_SCRIPT_DEFAULTS.get(124),
            "check_customer_yaml_guard",
        )
        readme = read(os.path.join(ROOT, "README.md"))
        self.assertIn("| P124 |", readme)
        self.assertIn("scripts/check_customer_yaml_guard.py", readme)
        audit = read(os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"))
        self.assertIn("scripts/check_customer_yaml_guard.py", audit)
        checker = read(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"))
        self.assertIn("scripts/check_customer_yaml_guard.py", checker)
        operations = read(os.path.join(ROOT, "docs", "OPERATIONS.md"))
        self.assertIn("check_customer_yaml_guard.py", operations)
        runbook = read(os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"))
        self.assertIn("check_customer_yaml_guard.py", runbook)
        breaks = read(os.path.join(ROOT, "reports", "guard-breaks-2026-12-17.md"))
        self.assertIn("| P124 |", breaks)
        causes = read(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"))
        self.assertIn("Guard: P124", causes)
        self.assertIn("(K-207)", causes)
        report = read(os.path.join(ROOT, "reports", "no-automated-guard.md"))
        self.assertNotIn(
            "K-201 - customer trial turned valid workflow YAML into Medium findings",
            report,
        )


if __name__ == "__main__":
    unittest.main()
