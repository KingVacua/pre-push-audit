"""Tests for rule P70 (report and issue hardening guard, K-69)."""

import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_report_guard as crg  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"
ALL_SCRIPT_MARKERS = tuple(
    dict.fromkeys(
        list(crg.COMMON_SCRIPT_MARKERS)
        + list(crg.READ_MARKERS)
        + [
            marker
            for _, markers in crg.REPORT_SCRIPTS
            for marker in markers
        ]
    )
)


def safety_text(skip=None):
    lines = []
    for name in crg.REQUIRED_SAFETY_CLASSES:
        if name == skip:
            continue
        lines.extend(("class %s:" % name, "    pass", ""))
    for name in crg.REQUIRED_SAFETY_DEFS:
        if name == skip:
            continue
        lines.extend(("def %s(*args):" % name, "    return None", ""))
    return "\n".join(lines)


def hardening_test_text(skip=None):
    lines = []
    for name in crg.REQUIRED_TEST_CLASSES:
        if name == skip:
            continue
        lines.extend(("class %s:" % name, "    pass", ""))
    for name in crg.REQUIRED_HARDENING_TESTS:
        if name == skip:
            continue
        lines.extend(("    def %s(self):" % name, "        pass", ""))
    return "\n".join(lines)


def script_text(rel, skip=None, import_safety=True):
    lines = ["#!/usr/bin/env python3", "import sys"]
    if import_safety:
        lines.append("import report_safety as safety")
    lines.append("")
    for marker in ALL_SCRIPT_MARKERS:
        if marker == skip:
            continue
        if marker == "safety.PlainArgumentParser":
            lines.append("parser = safety.PlainArgumentParser()")
        elif marker == "safety.read_text":
            lines.append("data = safety.read_text('input')")
        elif marker == "safety.read_json":
            lines.append("doc = safety.read_json('input')")
        elif marker == "safety.safe_text":
            lines.append("text = safety.safe_text(data)")
        else:
            lines.append("value = %s" % marker)
    lines.append("")
    lines.append("def run():")
    lines.append("    return 0")
    return "\n".join(lines) + "\n"


class ReportGuardP70Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write("contract/contract.json", '{"repos": {"KingVacua/pre-push-audit": {}}}\n')
        self.write(crg.SAFETY_REL, safety_text())
        self.write(crg.HARDENING_TESTS_REL, hardening_test_text())
        for rel, _ in crg.REPORT_SCRIPTS:
            self.write(rel, script_text(rel))

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self, repo_name=CANONICAL):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_report_guard.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_missing_safety_helper_fails_p70(self):
        os.remove(os.path.join(self.root, "scripts", "report_safety.py"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(rel, CANONICAL + "/" + crg.SAFETY_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-69", message)

    def test_safety_helper_missing_required_function_fails_p70(self):
        self.write(crg.SAFETY_REL, safety_text(skip="redact"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(rel, CANONICAL + "/" + crg.SAFETY_REL)
        self.assertEqual(line, 1)
        self.assertIn("redact", message)
        self.assertIn("K-69", message)

    def test_missing_report_script_fails_p70(self):
        rel = "scripts/ecosystem_report.py"
        os.remove(os.path.join(self.root, "scripts", "ecosystem_report.py"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-69", message)

    def test_script_missing_safety_import_fails_p70(self):
        rel = "scripts/achievements.py"
        self.write(rel, script_text(rel, import_safety=False))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("does not import report_safety", message)
        self.assertIn("K-69", message)

    def test_script_missing_plain_argument_parser_fails_p70(self):
        rel = "scripts/open_repeat_issues.py"
        self.write(rel, script_text(rel, skip="safety.PlainArgumentParser"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("PlainArgumentParser", message)
        self.assertIn("K-69", message)

    def test_script_missing_bounded_reader_fails_p70(self):
        rel = "scripts/first_report.py"
        text = script_text(rel)
        text = text.replace("data = safety.read_text('input')\n", "")
        text = text.replace("doc = safety.read_json('input')\n", "")
        self.write(rel, text)
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("read_text", message)
        self.assertIn("read_json", message)
        self.assertIn("K-69", message)

    def test_script_missing_safe_text_fails_p70(self):
        rel = "scripts/site_payload_drift_issue.py"
        self.write(rel, script_text(rel, skip="safety.safe_text"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("safe_text", message)
        self.assertIn("K-69", message)

    def test_script_missing_required_id_helper_fails_p70(self):
        rel = "scripts/open_repeat_issues.py"
        self.write(rel, script_text(rel, skip="safety.positive_id"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("positive_id", message)
        self.assertIn("K-69", message)

    def test_script_missing_atomic_write_fails_p70(self):
        rel = "scripts/achievements.py"
        self.write(rel, script_text(rel, skip="safety.write_text_atomic"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("write_text_atomic", message)
        self.assertIn("K-69", message)

    def test_missing_hardening_test_file_fails_p70(self):
        os.remove(os.path.join(self.root, "tests", "test_report_scripts_hardening.py"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + crg.HARDENING_TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-69", message)

    def test_hardening_test_missing_break_test_fails_p70(self):
        missing = "test_issue_body_strips_unsafe_text_tokens_and_private_paths"
        self.write(crg.HARDENING_TESTS_REL, hardening_test_text(skip=missing))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P70")
        self.assertEqual(found_rel, CANONICAL + "/" + crg.HARDENING_TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn(missing, message)
        self.assertIn("K-69", message)

    def test_clean_report_setup_passes_p70(self):
        self.assertEqual(crg.check_findings(self.root, CANONICAL), [])

    def test_checkout_without_contract_is_skipped(self):
        os.remove(os.path.join(self.root, "scripts", "report_safety.py"))
        os.remove(os.path.join(self.root, "tests", "test_report_scripts_hardening.py"))
        os.remove(os.path.join(self.root, "scripts", "achievements.py"))
        os.remove(os.path.join(self.root, "contract", "contract.json"))
        self.assertEqual(crg.check_findings(self.root, "KingVacua/Orca"), [])

    def test_cli_catches_bad_script_and_prints_zero_on_clean(self):
        rel = "scripts/achievements.py"
        good = script_text(rel)
        self.write(rel, script_text(rel, skip="safety.PlainArgumentParser"))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P70 ", bad.stdout)
        self.assertIn("PlainArgumentParser", bad.stdout)
        self.assertIn("K-69", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(rel, good)
        clean = self.run_cli()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertEqual(clean.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p70(self):
        self.assertIn(("P70", "check_report_guard.py"), check_all.RULE_SCRIPTS)
        os.remove(os.path.join(self.root, "tests", "test_report_scripts_hardening.py"))
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P70" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
