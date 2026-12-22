"""Tests for rule P69 (rehearsal hardening guard, K-70)."""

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
import check_rehearsal_guard as crg  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"


def safety_text(skip=None):
    lines = []
    for name in crg.REQUIRED_SAFETY_DEFS:
        if name == skip:
            continue
        lines.append("def %s(*args):" % name)
        lines.append("    return None")
        lines.append("")
    return "\n".join(lines)


def hardening_test_text(skip=None):
    lines = ["class RehearsalHardeningTest:", "    pass", ""]
    for name in crg.REQUIRED_HARDENING_TESTS:
        if name == skip:
            continue
        lines.append("    def %s(self):" % name)
        lines.append("        pass")
        lines.append("")
    return "\n".join(lines)


def script_text(rel, skip=None, bytecode=True, bytecode_last=False):
    lines = ["#!/usr/bin/env python3", "import sys"]
    if bytecode and not bytecode_last:
        lines.append("sys.dont_write_bytecode = True")
    lines.append("import rehearsal_safety")
    if bytecode and bytecode_last:
        lines.append("sys.dont_write_bytecode = True")
    lines.append("")
    lines.append("def run():")
    if rel in crg.CHILD_SCRIPTS:
        if skip != "call_with_timeout":
            lines.append("    rehearsal_safety.call_with_timeout(None, 120, 'step')")
    if rel in crg.STORE_SCRIPTS:
        for name, call in (
            ("validate_current_store", "rehearsal_safety.validate_current_store()"),
            ("validate_step_timeout", "rehearsal_safety.validate_step_timeout(120)"),
            ("make_temp_dir", "rehearsal_safety.make_temp_dir('x', '/tmp')"),
            ("cleanup_temp_dir", "rehearsal_safety.cleanup_temp_dir('/tmp/x', '/tmp')"),
        ):
            if skip != name:
                lines.append("    " + call)
    if rel == "scripts/cancel_customer.py":
        lines.append("    return rehearsal_safety.refuse('bad input')")
    lines.append("    return 0")
    return "\n".join(lines) + "\n"


class RehearsalGuardP69Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write("contract/contract.json", '{"repos": {"KingVacua/pre-push-audit": {}}}\n')
        self.write(crg.SAFETY_REL, safety_text())
        self.write(crg.HARDENING_TESTS_REL, hardening_test_text())
        for rel in crg.REHEARSAL_SCRIPTS:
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
                os.path.join(SCRIPTS, "check_rehearsal_guard.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_missing_safety_helper_fails_p69(self):
        os.remove(os.path.join(self.root, "scripts", "rehearsal_safety.py"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(rel, CANONICAL + "/" + crg.SAFETY_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-70", message)

    def test_safety_helper_missing_required_function_fails_p69(self):
        self.write(crg.SAFETY_REL, safety_text(skip="parse_date"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(rel, CANONICAL + "/" + crg.SAFETY_REL)
        self.assertEqual(line, 1)
        self.assertIn("parse_date", message)
        self.assertIn("K-70", message)

    def test_missing_rehearsal_script_fails_p69(self):
        rel = "scripts/customer_rehearsal.py"
        os.remove(os.path.join(self.root, "scripts", "customer_rehearsal.py"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-70", message)

    def test_script_missing_bytecode_guard_fails_p69(self):
        rel = "scripts/customer_rehearsal.py"
        self.write(rel, script_text(rel, bytecode=False))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("dont_write_bytecode", message)
        self.assertIn("K-70", message)

    def test_bytecode_guard_after_safety_import_fails_p69(self):
        rel = "scripts/customer_rehearsal.py"
        self.write(rel, script_text(rel, bytecode_last=True))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 4)
        self.assertIn("after import rehearsal_safety", message)
        self.assertIn("K-70", message)

    def test_host_clock_read_fails_p69(self):
        rel = "scripts/month_rehearsal.py"
        text = script_text(rel) + "value = datetime.datetime.now()\n"
        self.write(rel, text)
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 13)
        self.assertIn("host clock", message)
        self.assertIn("datetime.now(", message)
        self.assertIn("K-70", message)

    def test_store_script_missing_store_validation_fails_p69(self):
        rel = "scripts/lifecycle_rehearsal.py"
        self.write(rel, script_text(rel, skip="validate_current_store"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("validate_current_store", message)
        self.assertIn("K-70", message)

    def test_script_missing_call_timeout_fails_p69(self):
        rel = "scripts/cancel_rehearsal.py"
        self.write(rel, script_text(rel, skip="call_with_timeout"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + rel)
        self.assertEqual(line, 1)
        self.assertIn("call_with_timeout", message)
        self.assertIn("K-70", message)

    def test_missing_hardening_test_file_fails_p69(self):
        os.remove(os.path.join(self.root, "tests", "test_rehearsal_hardening.py"))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + crg.HARDENING_TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-70", message)

    def test_hardening_test_missing_break_test_fails_p69(self):
        missing = "test_child_timeout_fails_named_step_and_cleanup_runs"
        self.write(crg.HARDENING_TESTS_REL, hardening_test_text(skip=missing))
        findings = crg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        found_rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P69")
        self.assertEqual(found_rel, CANONICAL + "/" + crg.HARDENING_TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn(missing, message)
        self.assertIn("K-70", message)

    def test_clean_rehearsal_setup_passes_p69(self):
        self.assertEqual(crg.check_findings(self.root, CANONICAL), [])

    def test_checkout_without_contract_is_skipped(self):
        os.remove(os.path.join(self.root, "scripts", "rehearsal_safety.py"))
        os.remove(os.path.join(self.root, "tests", "test_rehearsal_hardening.py"))
        os.remove(os.path.join(self.root, "scripts", "customer_rehearsal.py"))
        os.remove(os.path.join(self.root, "contract", "contract.json"))
        self.assertEqual(crg.check_findings(self.root, "KingVacua/Orca"), [])

    def test_cli_catches_bad_script_and_prints_zero_on_clean(self):
        rel = "scripts/customer_rehearsal.py"
        good = script_text(rel)
        self.write(rel, script_text(rel, bytecode=False))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P69 ", bad.stdout)
        self.assertIn("dont_write_bytecode", bad.stdout)
        self.assertIn("K-70", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(rel, good)
        clean = self.run_cli()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertEqual(clean.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p69(self):
        self.assertIn(("P69", "check_rehearsal_guard.py"), check_all.RULE_SCRIPTS)
        os.remove(os.path.join(self.root, "tests", "test_rehearsal_hardening.py"))
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P69" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
