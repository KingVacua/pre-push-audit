"""Tests for rule P120: reject tests that assert literal clock-derived dates (K-200)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_date_rollover_guard as guard  # noqa: E402
import knowledge_check  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "date_rollover_guard")
REPO = "KingVacua/example"


def fixture(name):
    return os.path.join(FIXTURES, name)


class DateRolloverP120Test(unittest.TestCase):
    def test_violating_fixture_fails_with_p120_and_k200(self):
        findings = guard.check_findings(fixture("violating"), REPO)
        self.assertTrue(findings)
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(rule, "P120")
        self.assertIn("K-200", message)
        self.assertIn("2026", message)
        self.assertTrue(label.startswith(REPO + "/"), label)
        self.assertGreaterEqual(line, 1)

    def test_derived_and_pinned_fixtures_pass(self):
        self.assertEqual(guard.check_findings(fixture("derived"), REPO), [])
        self.assertEqual(guard.check_findings(fixture("pinned"), REPO), [])
        self.assertEqual(guard.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_reverted_keepalive_literal_year_fails_p120(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(target, "scripts"))
            os.makedirs(os.path.join(target, "tests"))
            shutil.copy(
                os.path.join(ROOT, "scripts", "self_check.py"),
                os.path.join(target, "scripts", "self_check.py"),
            )
            source = os.path.join(ROOT, "tests", "test_keeper_hardening.py")
            with open(source, encoding="utf-8") as handle:
                text = handle.read()
            needle = 'self.assertIn(dt.datetime.now(dt.timezone.utc).strftime("%Y-"), handle.read())'
            self.assertIn(needle, text)
            reverted = text.replace(needle, 'self.assertIn("2026-", handle.read())')
            with open(
                os.path.join(target, "tests", "test_keeper_hardening.py"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write(reverted)
            findings = guard.check_findings(target, REPO)
            matching = [
                item
                for item in findings
                if item[2] == "P120"
                and "2026" in item[3]
                and "test_keeper_hardening.py" in item[0]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))

    def test_allow_marker_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "repo")
            shutil.copytree(fixture("violating"), target)
            test_path = os.path.join(target, "tests", "check_clock_text.py")
            with open(test_path, encoding="utf-8") as handle:
                text = handle.read()
            empty_marker = text.replace(
                '        self.assertIn("2026-", clock_text.render())',
                '        self.assertIn("2026-", clock_text.render())  # P120 allowed:',
            )
            self.assertNotEqual(empty_marker, text)
            with open(test_path, "w", encoding="utf-8") as handle:
                handle.write(empty_marker)
            findings = guard.check_findings(target, REPO)
            self.assertTrue(any("allow marker has no reason" in item[3] for item in findings))
            allowed = text.replace(
                '        self.assertIn("2026-", clock_text.render())',
                '        self.assertIn("2026-", clock_text.render())  # P120 allowed: reviewed fixture',
            )
            with open(test_path, "w", encoding="utf-8") as handle:
                handle.write(allowed)
            self.assertEqual(guard.check_findings(target, REPO), [])

    def test_cli_check_fails_on_violation_and_passes_derived(self):
        bad = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_date_rollover_guard.py"),
                fixture("violating"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("P120", bad.stdout)
        self.assertIn("K-200", bad.stdout)
        good = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_date_rollover_guard.py"),
                fixture("derived"),
                "--repo-name",
                REPO,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertIn("0 findings", good.stdout)

    def test_clock_rollover_checks_print_pass_lines(self):
        lines = guard.rollover_lines(ROOT)
        self.assertEqual(len(lines), 2)
        self.assertIn("2027-12-31 23:59 UTC", lines[0])
        self.assertIn("2028-01-01 00:01 UTC", lines[1])
        for line in lines:
            self.assertIn("P120", line)
            self.assertIn("passed.", line)

    def test_wired_into_check_all_knowledge_workflow_and_readme(self):
        self.assertIn(("P120", "check_date_rollover_guard.py"), check_all.RULE_SCRIPTS)
        self.assertEqual(
            knowledge_check.RULE_SCRIPT_DEFAULTS.get(120),
            "check_date_rollover_guard",
        )
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("| P120 |", readme)
        self.assertIn("scripts/check_date_rollover_guard.py", readme)
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            checker = handle.read()
        self.assertIn("scripts/check_date_rollover_guard.py", checker)
        self.assertIn("--clock-rollover", checker)
        with open(
            os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"),
            encoding="utf-8",
        ) as handle:
            audit = handle.read()
        self.assertIn("scripts/check_date_rollover_guard.py", audit)
        self.assertIn("--clock-rollover", audit)


if __name__ == "__main__":
    unittest.main()
