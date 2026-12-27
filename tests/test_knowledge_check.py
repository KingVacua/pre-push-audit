"""Tests for the CI knowledge base checker and its report."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import knowledge_check as kc  # noqa: E402

RULES = "# Rules\n\n| Rule | Check |\n| --- | --- |\n" + "".join(
    "| P%d | Rule %d |\n" % (number, number) for number in range(1, 27)
)

GOOD = """# CI causes

## 2026-12-16 - a sample cause (K-1) - pre-push-audit

Seen: 2026-12-16

Symptom: the sample check failed.

Cause (K-1): a bad command ran.

Evidence: run 123456789, job 123, step `Check`.

Fixed by: change `scripts/example.py`.

Did not work: retrying the same command.

Prevention (K-1): test the command in its real argument order.

Guard: P1

Status: closed.
"""

FIELD_LINES = (
    ("seen", "Seen:"),
    ("symptom", "Symptom:"),
    ("cause", "Cause"),
    ("evidence", "Evidence:"),
    ("fixed by", "Fixed by:"),
    ("did not work", "Did not work:"),
    ("prevention", "Prevention"),
    ("status", "Status:"),
)


def without_line(text, prefix):
    lines = [line for line in text.splitlines() if not line.startswith(prefix)]
    return "\n".join(lines) + "\n"


def manual_entry(number=1, date="2026-12-14", title="old manual cause"):
    return """## %s - %s (K-%d) - SomeRepo

Seen: %s

Symptom: it failed.

Cause (K-%d): a cause.

Evidence: run 1.

Fixed by: a fix.

Did not work: a try.

Prevention (K-%d): a rule.

Guard: manual - no checker rule covers this yet.

Status: closed.
""" % (date, title, number, date, number, number)


class KnowledgeCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.causes = os.path.join(self.tmp, "plans", "knowledge", "ci-causes.md")
        self.rules = os.path.join(self.tmp, "README.md")
        self.report = os.path.join(self.tmp, "reports", "no-automated-guard.md")
        self.write(self.causes, GOOD)
        self.write(self.rules, RULES)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_main(self, *extra):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "knowledge_check.py"),
                "--root",
                self.tmp,
                *extra,
            ],
            capture_output=True,
            text=True,
        )

    def test_good_entry_and_contiguous_rules_pass(self):
        self.assertEqual(kc.check_findings(GOOD, RULES), [])

    def test_each_missing_field_names_the_entry_and_the_field(self):
        for field_name, prefix in FIELD_LINES:
            with self.subTest(field=field_name):
                broken = without_line(GOOD, prefix)
                findings = kc.check_findings(broken, RULES)
                text = "\n".join(message for _label, _line, message in findings)
                self.assertIn("K-1", text)
                self.assertIn("missing field '%s'" % field_name, text)

    def test_an_empty_field_is_a_missing_field(self):
        broken = GOOD.replace("Symptom: the sample check failed.", "Symptom: ")
        findings = kc.check_findings(broken, RULES)
        self.assertTrue(any("missing field 'symptom'" in message for _l, _n, message in findings))

    def test_status_must_be_open_or_closed(self):
        broken = GOOD.replace("Status: closed.", "Status: pending.")
        findings = kc.check_findings(broken, RULES)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("'status' must be 'open' or 'closed'", text)
        self.assertIn("pending", text)

    def test_open_status_passes(self):
        self.assertEqual(kc.check_findings(GOOD.replace("Status: closed.", "Status: open."), RULES), [])

    def test_missing_guard_fails(self):
        broken = without_line(GOOD, "Guard:")
        findings = kc.check_findings(broken, RULES)
        self.assertTrue(any("missing guard" in message for _l, _n, message in findings))

    def test_manual_guard_needs_a_one_line_reason(self):
        broken = GOOD.replace(
            "Guard: P1",
            "Guard: manual -",
        )
        findings = kc.check_findings(broken, RULES)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("manual guard needs a one-line reason", text)

    def test_manual_guard_with_reason_passes(self):
        good = GOOD.replace(
            "Guard: P1",
            "Guard: manual - no checker rule covers this yet.",
        )
        self.assertEqual(kc.check_findings(good, RULES), [])

    def test_manual_guard_reason_must_be_one_line(self):
        broken = GOOD.replace(
            "Guard: P1",
            "Guard: manual - first line\nsecond line",
        )
        findings = kc.check_findings(broken, RULES)
        self.assertTrue(any("must be one line" in message for _l, _n, message in findings))

    def test_unknown_guard_rule_fails(self):
        broken = GOOD.replace("Guard: P1", "Guard: P99")
        findings = kc.check_findings(broken, RULES)
        self.assertTrue(any("P99" in message for _l, _n, message in findings))

    def test_rule_list_gap_fails(self):
        broken_rules = without_line(RULES, "| P3 |")
        findings = kc.check_findings(GOOD, broken_rules)
        self.assertTrue(any("gap" in message and "P3" in message for _l, _n, message in findings))

    def test_reserved_rule_numbers_are_not_a_gap(self):
        reserved_rules = without_line(RULES, "| P3 |") + "\nReserved P numbers: P3.\n"
        self.assertEqual(kc.check_findings(GOOD, reserved_rules), [])

    def test_rule_list_duplicate_fails(self):
        broken_rules = RULES + "| P2 | Duplicate rule two. |\n"
        findings = kc.check_findings(GOOD, broken_rules)
        self.assertTrue(any("duplicate P2" in message for _l, _n, message in findings))

    def test_report_lists_manual_causes_newest_first(self):
        text = (
            GOOD.replace("## 2026-12-16 - a sample cause (K-1) - pre-push-audit", "## 2026-12-16 - newest automatic (K-1) - pre-push-audit")
            + "\n"
            + manual_entry(2, "2026-12-16", "newest manual cause")
            + "\n"
            + manual_entry(3, "2026-12-14", "old manual cause")
        )
        entries = kc.parse_entries(text)
        report = kc.build_report(entries)
        self.assertIn("Next rule to build: **K-2 - newest manual cause**", report)
        self.assertLess(report.index("K-2 - newest manual cause"), report.index("K-3 - old manual cause"))
        self.assertNotIn("K-1 - newest automatic", report)

    def test_cli_writes_report_and_fails_when_it_is_stale(self):
        self.write(
            self.causes,
            GOOD.replace("Guard: P1", "Guard: manual - no checker rule covers this yet."),
        )
        write = self.run_main("--write-report")
        self.assertEqual(write.returncode, 0, write.stdout + write.stderr)
        self.assertTrue(os.path.isfile(self.report))
        with open(self.report, encoding="utf-8") as handle:
            original = handle.read()
        self.assertIn("K-1 - a sample cause", original)
        clean = self.run_main()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.write(self.report, original + "stale\n")
        stale = self.run_main()
        self.assertEqual(stale.returncode, 1)
        self.assertIn("out of date", stale.stdout)
        self.assertIn("--write-report", stale.stdout)

    def test_entry_shape_failures_are_one_plain_cli_finding(self):
        second_entry = GOOD[GOOD.index("## "):].replace(
            "## 2026-12-16 - a sample cause (K-1) - pre-push-audit",
            "## 2026-12-16 - a second cause (K-1) - pre-push-audit",
        )
        duplicate = GOOD + "\n" + second_entry
        gap = GOOD + "\n" + manual_entry(3, "2026-12-16", "third cause")
        cases = (
            ("missing field", without_line(GOOD, "Symptom:"), "missing field 'symptom'"),
            ("duplicate K", duplicate, "duplicate"),
            ("gap K", gap, "K-2"),
            (
                "empty evidence",
                GOOD.replace(
                    "Evidence: run 123456789, job 123, step `Check`.", "Evidence: "
                ),
                "missing field 'evidence'",
            ),
            (
                "empty prevention",
                GOOD.replace(
                    "Prevention (K-1): test the command in its real argument order.",
                    "Prevention (K-1): ",
                ),
                "missing field 'prevention'",
            ),
            ("bad guard P", GOOD.replace("Guard: P1", "Guard: P99"), "P99"),
            ("empty manual reason", GOOD.replace("Guard: P1", "Guard: manual -"), "manual guard needs a one-line reason"),
        )
        for name, broken, needle in cases:
            with self.subTest(case=name):
                self.write(self.causes, broken)
                result = self.run_main()
                combined = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, combined)
                self.assertNotIn("Traceback", combined)
                findings = [line for line in result.stdout.splitlines() if ": P27 " in line]
                self.assertEqual(len(findings), 1, combined)
                self.assertIn(needle, findings[0])
                self.assertIn("K-", findings[0])

    def test_report_drift_is_reported_and_write_report_is_idempotent(self):
        manual = GOOD.replace("Guard: P1", "Guard: manual - no checker rule covers this yet.")
        self.write(self.causes, manual + "\n" + manual_entry(2, "2026-12-16", "second manual"))
        first = self.run_main("--write-report")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        with open(self.report, encoding="utf-8") as handle:
            original = handle.read()
        before = os.stat(self.report).st_mtime_ns
        second = self.run_main("--write-report")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        with open(self.report, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(os.stat(self.report).st_mtime_ns, before)
        missing_row = "\n".join(
            line for line in original.splitlines() if "K-2" not in line
        ) + "\n"
        for name, mutated in (
            ("stale", original + "stale\n"),
            ("extra section", original + "\n## Extra section\n\nUnexpected.\n"),
            ("missing row", missing_row),
        ):
            with self.subTest(case=name):
                self.write(self.report, mutated)
                result = self.run_main()
                combined = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, combined)
                self.assertNotIn("Traceback", combined)
                self.assertIn("out of date", result.stdout)
                with open(self.report, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), mutated)

    def test_write_report_never_writes_when_a_finding_exists(self):
        self.write(self.causes, without_line(GOOD, "Symptom:"))
        result = self.run_main("--write-report")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertFalse(os.path.exists(self.report))
        self.write(self.report, "existing report sentinel\n")
        result = self.run_main("--write-report")
        self.assertEqual(result.returncode, 1)
        with open(self.report, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "existing report sentinel\n")

    def test_rule_file_failures_are_one_plain_finding_and_absent_rules_pass(self):
        self.write(self.rules, RULES + "| P2 | Duplicate rule two. |\n")
        result = self.run_main()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = [line for line in result.stdout.splitlines() if ": P27 " in line]
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("duplicate P2", findings[0])

        self.write(
            self.rules,
            "# Rules\n\n| Rule | Check |\n| --- | --- |\n| P1 | Rule 1 |\n| P2 broken |\n",
        )
        result = self.run_main()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = [line for line in result.stdout.splitlines() if ": P27 " in line]
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("cannot be parsed", findings[0])

        self.write(
            os.path.join(self.tmp, "scripts", "check_all.py"),
            "import check_workflows\nimport hardening_rules\n",
        )
        self.write(
            os.path.join(self.tmp, "scripts", "check_missing.py"),
            "RULE = 'P2'\n",
        )
        self.write(
            self.causes,
            GOOD.replace(
                "change `scripts/example.py`",
                "change `scripts/check_all.py` and `scripts/check_missing.py`",
            ),
        )
        self.write(
            self.rules,
            "# Rules\n\n| Rule | Check |\n| --- | --- |\n"
            "| P1 | Check (`check_workflows.py`) |\n"
            "| P2 | Unwired (`check_missing.py`) |\n"
            "| P3 | Hardening (`hardening_rules.py`) |\n",
        )
        result = self.run_main()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = [line for line in result.stdout.splitlines() if ": P27 " in line]
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P2", findings[0])
        self.assertIn("check_all.py", findings[0])

        os.remove(self.rules)
        result = self.run_main()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertNotIn("Traceback", combined)

    def test_check_all_reports_a_rules_table_that_cannot_be_parsed(self):
        self.write(self.rules, "# Rules\n\n| P1 broken table\n")
        findings = check_all.check_repo(self.tmp, "KingVacua/pre-push-audit")
        p27 = [finding for finding in findings if finding[2] == "P27"]
        self.assertTrue(p27, findings)
        text = "\n".join(finding[3] for finding in p27)
        self.assertIn("cannot be parsed", text)

    def test_unicode_and_odd_markdown_are_not_missed(self):
        long_line = "x" * 100000
        good = GOOD.replace(
            "Evidence: run 123456789, job 123, step `Check`.",
            "Evidence: " + long_line,
        ).replace(
            "## 2026-12-16 - a sample cause (K-1) - pre-push-audit\n",
            "## 2026-12-16 - a sample cause (K-1) - pre-push-audit   \n",
        )
        self.write(self.causes, "\ufeff" + good.replace("\n", "\r\n"))
        self.write(
            self.rules,
            "\ufeff| P1 | Rule 1 |\r\n| P2 | Rule 2 |\r\n| P3 | Rule 3 |\r\n| P4 | Rule 4 |\r\n"
            "| P5 | Rule 5 |\r\n| P6 | Rule 6 |\r\n| P7 | Rule 7 |\r\n| P8 | Rule 8 |\r\n"
            "| P9 | Rule 9 |\r\n| P10 | Rule 10 |\r\n| P11 | Rule 11 |\r\n| P12 | Rule 12 |\r\n"
            "| P13 | Rule 13 |\r\n| P14 | Rule 14 |\r\n| P15 | Rule 15 |\r\n| P16 | Rule 16 |\r\n"
            "| P17 | Rule 17 |\r\n| P18 | Rule 18 |\r\n| P19 | Rule 19 |\r\n| P20 | Rule 20 |\r\n"
            "| P21 | Rule 21 |\r\n| P22 | Rule 22 |\r\n| P23 | Rule 23 |\r\n| P24 | Rule 24 |\r\n"
            "| P25 | Rule 25 |\r\n| P26 | Rule 26 |\r\n",
        )
        entries = kc.parse_entries("\ufeff" + good.replace("\n", "\r\n"))
        self.assertEqual(len(entries), 1, entries)
        result = self.run_main("--write-report")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertNotIn("Traceback", combined)
        result = self.run_main()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        broken = without_line(good, "Symptom:")
        self.write(self.causes, "\ufeff" + broken.replace("\n", "\r\n"))
        result = self.run_main()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("K-1", result.stdout)
        self.assertIn("missing field 'symptom'", result.stdout)

    def test_shipped_knowledge_base_passes(self):
        with open(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"), encoding="utf-8") as handle:
            causes = handle.read()
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            rules = handle.read()
        self.assertEqual(kc.check_findings(causes, rules), [])

    def test_shipped_report_matches_the_causes(self):
        with open(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"), encoding="utf-8") as handle:
            causes = handle.read()
        with open(os.path.join(ROOT, "reports", "no-automated-guard.md"), encoding="utf-8") as handle:
            report = handle.read()
        self.assertEqual(report, kc.build_report(kc.parse_entries(causes)))

    def test_checker_workflow_runs_the_knowledge_check(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/knowledge_check.py", workflow)

    def test_operations_page_names_the_knowledge_check(self):
        with open(os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8") as handle:
            page = handle.read()
        self.assertIn("python3 scripts/knowledge_check.py", page)

    def test_check_all_includes_p27_when_rules_table_exists(self):
        broken = without_line(GOOD, "Symptom:")
        self.write(self.causes, broken)
        findings = check_all.check_repo(self.tmp, "KingVacua/pre-push-audit")
        self.assertTrue(any(finding[2] == "P27" for finding in findings))

    def test_entry_without_prevention_rule_fails(self):
        broken = without_line(GOOD, "Prevention")
        findings = kc.check_findings(broken, RULES, repo_root=self.tmp)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("K-1", text)
        self.assertIn("missing field 'prevention'", text)

    def test_guard_script_must_exist(self):
        self.write(os.path.join(self.tmp, "scripts", "check_ok.py"), "RULE = 'P1'\n")
        good = GOOD.replace("Guard: P1", "Guard: P1 - checked by `scripts/check_ok.py`")
        self.assertEqual(kc.check_findings(good, RULES, repo_root=self.tmp), [])
        broken = GOOD.replace("Guard: P1", "Guard: P1 - checked by `scripts/check_gone.py`")
        findings = kc.check_findings(broken, RULES, repo_root=self.tmp)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("K-1", text)
        self.assertIn("scripts/check_gone.py", text)
        self.assertIn("does not exist", text)

    def test_check_script_with_no_entry_fails(self):
        self.write(os.path.join(self.tmp, "scripts", "check_ok.py"), "RULE = 'P1'\n")
        self.write(os.path.join(self.tmp, "scripts", "check_orphan.py"), "RULE = 'P1'\n")
        good = GOOD.replace("Guard: P1", "Guard: P1 - checked by `scripts/check_ok.py`")
        findings = kc.check_findings(good, RULES, repo_root=self.tmp)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("scripts/check_orphan.py", text)
        self.assertIn("named by no K entry", text)
        self.assertNotIn("scripts/check_ok.py", text)
        broken = GOOD
        findings = kc.check_findings(broken, RULES, repo_root=self.tmp)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("scripts/check_ok.py", text)
        self.assertIn("scripts/check_orphan.py", text)
        self.assertIn("named by no K entry", text)
        self.assertIn("KNOWN_DUPLICATE_CHECK_SCRIPTS", text)

    def test_listed_check_script_without_entry_is_allowed(self):
        listed = sorted(kc.NON_GUARD_CHECK_SCRIPTS)[0]
        self.write(os.path.join(self.tmp, "scripts", listed), "RULE = 'P1'\n")
        self.assertEqual(kc.check_findings(GOOD, RULES, repo_root=self.tmp), [])

    def test_known_duplicate_check_script_is_allowed(self):
        listed = sorted(kc.KNOWN_DUPLICATE_CHECK_SCRIPTS)[0]
        self.write(os.path.join(self.tmp, "scripts", listed), "RULE = 'P1'\n")
        self.assertEqual(kc.check_findings(GOOD, RULES, repo_root=self.tmp), [])

    def test_old_format_synced_copy_fails_with_plan_hint(self):
        old = (
            "# CI causes\n\n"
            "## 2026-12-14 - old cause (K-7 / P9) - StepOne\n\n"
            "Cause (K-7): no workflow.\n\n"
            "Evidence: old run.\n\n"
            "Fix: add a workflow.\n\n"
            "Rule (P9): run a check on workflow changes.\n"
        )
        findings = kc.check_findings(old, RULES)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("old-format synced copy", text)
        self.assertIn("knowledge-sync-plan-2026-12-27.md", text)

    def test_hardening_only_synced_copy_fails(self):
        old = (
            "# CI Failure Causes and Prevention Rules\n\n"
            "## Cause: report checks passed on missing input\n\n"
            "- Prevention rule: a check must fail on missing input.\n"
        )
        findings = kc.check_findings(old, RULES)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("old-format synced copy", text)
        table = (
            "# CI causes and prevention rules\n\n"
            "## Helper hardening\n\n"
            "| ID | Cause | Prevention rule | Check |\n"
            "| --- | --- | --- | --- |\n"
            "| PY-1 | helpers trusted input | fail loudly | test |\n"
        )
        table_findings = kc.check_findings(table, RULES)
        table_text = "\n".join(message for _label, _line, message in table_findings)
        self.assertIn("old-format synced copy", table_text)
        self.assertIn("hardening table", table_text)

    def test_current_format_has_no_old_format_finding(self):
        findings = kc.check_findings(GOOD, RULES)
        self.assertFalse(any("old-format" in message for _l, _n, message in findings))

    def test_manual_guard_for_automated_rule_fails(self):
        self.write(os.path.join(self.tmp, "scripts", "check_ok.py"), "RULE = 'P1'\n")
        manual_rule = GOOD.replace(
            "Guard: P1",
            "Guard: manual - the workflow checker already runs P2 across all repositories.",
        )
        findings = kc.check_findings(manual_rule, RULES, repo_root=self.tmp)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("manual guard names P2", text)
        self.assertIn("Guard: P2", text)
        manual_script = GOOD.replace(
            "Guard: P1",
            "Guard: manual - scripts/check_ok.py already covers this.",
        )
        findings = kc.check_findings(manual_script, RULES, repo_root=self.tmp)
        text = "\n".join(message for _label, _line, message in findings)
        self.assertIn("manual guard names `check_ok.py`", text)
        os.remove(os.path.join(self.tmp, "scripts", "check_ok.py"))
        automated = GOOD.replace("Guard: P1", "Guard: P2")
        self.assertEqual(kc.check_findings(automated, RULES, repo_root=self.tmp), [])


if __name__ == "__main__":
    unittest.main()
