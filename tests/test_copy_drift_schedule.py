"""Guard the twice-daily copy-drift check in .github/workflows/check-workflows.yml.

Fails when the twice-daily schedule is removed, when P10/P21/P22/P57 loses a
comparison, when the plain one-line-per-repo summary is removed, or when the
workflow gains a new secret or loses top-level read-only permissions.
"""

import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")


def workflow_text():
    with open(WORKFLOW, encoding="utf-8") as handle:
        return handle.read()


def check_every_repository_step(text):
    """Return the run block of the Check every repository step."""
    match = re.search(
        r"(?ms)^      - name: Check every repository\n.*?^        run: \|\n(.*?)(?=^      - name: |\Z)",
        text,
    )
    if not match:
        raise AssertionError("%s has no Check every repository step." % WORKFLOW)
    return match.group(1)


def summary_script(step):
    """Return the plain-drift summary Python block from the step."""
    lines = step.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == "python3 - <<'PY'":
            start = index
            break
    if start is None:
        raise AssertionError("Check every repository has no summary Python block.")
    end = None
    for index in range(start + 1, len(lines)):
        if lines[index].strip() == "PY":
            end = index
            break
    if end is None:
        raise AssertionError("Check every repository summary Python block has no end.")
    return textwrap.dedent("\n".join(lines[start + 1 : end]))


def assert_scheduled_drift_check(test, text):
    """Assert the guarded pieces exist in the workflow text."""
    schedule = re.search(r"(?m)^  schedule:\n((?:    .*\n)+)", text)
    test.assertIsNotNone(schedule, "workflow has no schedule block.")
    crons = re.findall(r"^\s*- cron:\s*'([^']+)'", schedule.group(1), re.M)
    test.assertIn(
        "23 3,15 * * *",
        crons,
        "workflow must keep the twice-daily 03:23 and 15:23 UTC schedule.",
    )

    step = check_every_repository_step(text)
    for needle in (
        "python3 scripts/check_hook_drift.py",
        '--canonical "$CANONICAL_HOOK"',
        "python3 scripts/check_checker_drift.py",
        '--canonical "$PWD/scripts/check_workflows.py" --required',
        "python3 scripts/check_self_check_drift.py",
        '--canonical "$PWD/scripts/self_check.py"',
        '--contract "$PWD/contract/contract.json"',
        "# BEGIN P10 STEP",
        "# END P10 STEP",
        "# BEGIN P21 STEP",
        "# END P21 STEP",
        "# BEGIN P22 STEP",
        "# END P22 STEP",
        "python3 scripts/check_shared_drift.py",
        '--table "$PWD/config/shared-files.json"',
        "# BEGIN P57 STEP",
        "# END P57 STEP",
    ):
        test.assertIn(needle, step, "scheduled copy check lost %s." % needle)

    script = summary_script(step)
    test.assertIn(
        '"Copy drift: %s has %s. Fix: copy the canonical file%s from KingVacua/pre-push-audit over %s."',
        script,
        "plain Copy drift line was removed from the summary.",
    )
    test.assertIn('if rule not in ("P10", "P21", "P22", "P57"):', script)


class PromotedRuleGuardTest(unittest.TestCase):
    def test_promoted_p10_separator_rule_is_named_and_kept(self):
        with open(os.path.join(ROOT, "hooks", "pre-push-audit.sh"), encoding="utf-8") as handle:
            hook = handle.read()
        self.assertIn("^=======[[:space:]]*$", hook)
        with open(os.path.join(ROOT, "tests", "test_hook_conflict_separator.py"), encoding="utf-8") as handle:
            test_text = handle.read()
        self.assertIn("test_crlf_separator_blocks_push", test_text)

    def test_promoted_p21_checker_rules_are_named_and_kept(self):
        with open(os.path.join(ROOT, "scripts", "check_workflows.py"), encoding="utf-8") as handle:
            checker = handle.read()
        for needle in (
            "MAX_WORKFLOW_BYTES = 1024 * 1024",
            "MAX_FINDING_TEXT = 300",
            "def clean_text(",
            "def validate_doc(",
            "duplicate key on line",
            "symbolic link",
            "def read_workflow_file(",
        ):
            self.assertIn(needle, checker)
        with open(os.path.join(ROOT, "tests", "test_check_workflows.py"), encoding="utf-8") as handle:
            tests = handle.read()
        for name in (
            "test_workflow_over_one_mib_is_refused",
            "test_safe_text_keeps_output_on_one_line_and_bounds_it",
            "test_strict_yaml_rejects_duplicate_keys_and_wrong_types",
            "test_symlinked_workflow_and_directory_are_refused",
            "test_schedule_list_is_valid_yaml",
        ):
            self.assertIn(name, tests)

    def test_promoted_p22_self_check_rules_are_named_and_kept(self):
        with open(os.path.join(ROOT, "scripts", "self_check.py"), encoding="utf-8") as handle:
            self_check = handle.read()
        with open(os.path.join(ROOT, "scripts", "heal_missed_schedules.py"), encoding="utf-8") as handle:
            heal = handle.read()
        for needle in (
            "def _redact(",
            "def acquire_state_lock(",
            "def release_state_lock(",
            "def local_day_range(",
            "def schedule_problem(",
            "def script_problem(",
            "def cron_problem(",
            "cannot be written",
            "has an unknown field",
        ):
            self.assertIn(needle, self_check)
        self.assertNotIn("one failed enable must not stop the rest", self_check)
        self.assertNotIn("one failed rerun must not stop the rest", self_check)
        self.assertNotIn("one failed dispatch must not stop the rest", self_check)
        self.assertIn("Only a 404 is a skip. Other errors and a rate limit must stop the run.", self_check)
        with open(os.path.join(ROOT, "tests", "test_self_check.py"), encoding="utf-8") as handle:
            self_check_tests = handle.read()
        self.assertIn("test_a_dispatch_500_is_not_recorded_as_skipped", self_check_tests)
        for needle in (
            "def _redact(",
            "def acquire_state_lock(",
            "def release_state_lock(",
            "def schedule_problem(",
            "def script_problem(",
            "def cron_problem(",
            "cannot be written",
            "has an unknown field",
        ):
            self.assertIn(needle, heal)
        with open(os.path.join(ROOT, "tests", "test_self_check_hardening.py"), encoding="utf-8") as handle:
            tests = handle.read()
        for name in (
            "test_secret_redaction_and_safe_name_bounds",
            "test_shared_state_lock_is_non_blocking_and_released",
            "test_dst_repeated_and_missing_hours",
            "test_bad_schedule_and_script_are_refused_plainly",
            "test_strict_state_and_full_disk_write_are_plain",
            "test_heal_failed_state_save_returns_one_and_keeps_old_state",
        ):
            self.assertIn(name, tests)


class CopyDriftScheduleTest(unittest.TestCase):
    def setUp(self):
        self.text = workflow_text()
        self.step = check_every_repository_step(self.text)

    def test_schedule_is_twice_daily_and_runs_all_three_comparisons(self):
        assert_scheduled_drift_check(self, self.text)

    def test_removing_a_comparison_fails_the_guard(self):
        for needle in (
            "python3 scripts/check_hook_drift.py",
            "python3 scripts/check_checker_drift.py",
            "python3 scripts/check_self_check_drift.py",
            "python3 scripts/check_shared_drift.py",
        ):
            with self.subTest(needle=needle):
                broken = self.text.replace(needle, "python3 scripts/removed.py")
                with self.assertRaises(AssertionError):
                    assert_scheduled_drift_check(self, broken)

    def test_removing_the_schedule_fails_the_guard(self):
        broken = self.text.replace("    - cron: '23 3,15 * * *'\n", "")
        with self.assertRaises(AssertionError):
            assert_scheduled_drift_check(self, broken)
        daily = self.text.replace("23 3,15 * * *", "23 3 * * *")
        with self.assertRaises(AssertionError):
            assert_scheduled_drift_check(self, daily)

    def test_permissions_stay_read_only_and_no_new_secret_is_used(self):
        self.assertIn("permissions:\n  contents: read\n", self.text)
        secrets = set(
            re.findall(r"\$\{\{\s*secrets\.([A-Za-z0-9_]+)\s*\}\}", self.text)
        )
        self.assertEqual(
            secrets,
            {"GH_TOKEN"},
            "workflow must use only the existing optional GH_TOKEN secret.",
        )

    def test_summary_prints_one_plain_line_per_drifted_repo_and_fails(self):
        script = summary_script(self.step)
        with tempfile.TemporaryDirectory() as work:
            with open(os.path.join(work, "repos.txt"), "w", encoding="utf-8") as handle:
                handle.write("KingVacua/apollyon-core\nKingVacua/StepOne\nKingVacua/automations\n")
            with open(os.path.join(work, "findings.txt"), "w", encoding="utf-8") as handle:
                handle.write(
                    "KingVacua/apollyon-core/hooks/pre-push-audit.sh:264: P10 hooks/pre-push-audit.sh differs from the canonical copy (29519 bytes here, 29507 bytes there). Copy hooks/pre-push-audit.sh from KingVacua/pre-push-audit over it, or re-run install.sh.\n"
                    "KingVacua/StepOne/scripts/check_workflows.py:10: P21 scripts/check_workflows.py differs from the canonical copy (42266 bytes here, 34668 bytes there). Copy scripts/check_workflows.py from KingVacua/pre-push-audit over it.\n"
                    "KingVacua/automations/.github/self-check/heal_missed_schedules.py:34: P22 .github/self-check/heal_missed_schedules.py differs from the canonical heal script (29616 bytes here, 24491 bytes there). Copy scripts/heal_missed_schedules.py from KingVacua/pre-push-audit over it.\n"
                    "KingVacua/automations/.github/self-check/self_check.py:38: P22 .github/self-check/self_check.py differs from the canonical copy (54084 bytes here, 47341 bytes there). Copy scripts/self_check.py from KingVacua/pre-push-audit over it.\n"
                    "KingVacua/apollyon-core/install.sh:1: P57 install.sh is missing from KingVacua/apollyon-core. The shared-files table lists this repo. Copy install.sh from KingVacua/pre-push-audit into it (K-73).\n"
                )
            open(os.path.join(work, "clone-errors.txt"), "w", encoding="utf-8").close()
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=work,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(os.path.join(work, "summary.md"), encoding="utf-8") as handle:
                summary = handle.read()
            with open(os.path.join(work, "exit-code.txt"), encoding="utf-8") as handle:
                exit_code = handle.read().strip()
        drift_lines = [line for line in summary.splitlines() if line.startswith("Copy drift: ")]
        self.assertEqual(len(drift_lines), 3, summary)
        self.assertEqual(
            [line.split(": ", 1)[1].split(" ", 1)[0] for line in drift_lines],
            sorted(["KingVacua/apollyon-core", "KingVacua/StepOne", "KingVacua/automations"]),
        )
        for repo in ("KingVacua/apollyon-core", "KingVacua/StepOne", "KingVacua/automations"):
            self.assertTrue(any(repo in line for line in drift_lines), summary)
        self.assertTrue(any("P10 hooks/pre-push-audit.sh" in line for line in drift_lines))
        self.assertTrue(any("P21 scripts/check_workflows.py" in line for line in drift_lines))
        self.assertTrue(any("P57 install.sh" in line and "KingVacua/apollyon-core" in line for line in drift_lines))
        self.assertTrue(
            any(
                "P22 .github/self-check/heal_missed_schedules.py, .github/self-check/self_check.py"
                in line
                for line in drift_lines
            )
        )
        self.assertEqual(exit_code, "1", "plain copy drift must fail the run.")

    def test_clean_summary_has_no_plain_drift_line(self):
        script = summary_script(self.step)
        with tempfile.TemporaryDirectory() as work:
            with open(os.path.join(work, "repos.txt"), "w", encoding="utf-8") as handle:
                handle.write("KingVacua/apollyon-core\n")
            open(os.path.join(work, "findings.txt"), "w", encoding="utf-8").close()
            open(os.path.join(work, "clone-errors.txt"), "w", encoding="utf-8").close()
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=work,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Copy drift: ", result.stdout)
            with open(os.path.join(work, "exit-code.txt"), encoding="utf-8") as handle:
                self.assertEqual(handle.read().strip(), "0")


if __name__ == "__main__":
    unittest.main()
