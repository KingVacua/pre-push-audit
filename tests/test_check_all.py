"""Tests for scripts/check_all.py (rules P1 to P20) and its nightly and weekly steps."""

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
CLEAN = """
# Purpose: Test workflow.
# State: live
permissions: {contents: read}
concurrency:
  group: t-${{ github.ref }}
  cancel-in-progress: false
jobs:
  t:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@SHAHERE  # v4.2.2
        with:
          persist-credentials: false
      - run: echo ok
""".replace("SHAHERE", SHA)

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
WEEKLY = os.path.join(ROOT, ".github", "workflows", "weekly-audit.yml")
BEGIN = "# BEGIN P1-P20 STEP"
END = "# END P1-P20 STEP"


def step_block(path):
    """Return the shell lines between the P1-P20 markers in one workflow.

    A missing block is a failure: the run would lose the rules in silence.
    """
    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    for index, line in enumerate(lines):
        if line.strip() != BEGIN:
            continue
        indent = len(line) - len(line.lstrip())
        block = []
        for inner in lines[index + 1:]:
            if inner.strip() == END:
                return "\n".join(step[indent:] for step in block)
            block.append(inner)
        break
    raise AssertionError("%s has no %s block: the run lost the P1-P20 step." % (path, BEGIN))


def nightly_step():
    return step_block(WORKFLOW)


def weekly_step():
    return step_block(WEEKLY)


class CrashTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))
        subprocess.run(["git", "init", "-q", self.repo], check=False, capture_output=True)
        self.workflow(CLEAN)

    def workflow(self, body):
        path = os.path.join(self.repo, ".github", "workflows", "ci.yml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("on: [push, pull_request]\n" + textwrap.dedent(body).lstrip("\n"))

    def test_a_crash_is_a_finding_not_a_clean_run(self):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(check_all, "check_repo", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = check_all.main([self.repo])
        self.assertEqual(code, 1)
        self.assertIn("P1-P20 the check itself failed", out.getvalue())
        self.assertIn("RuntimeError: boom", out.getvalue())
        self.assertIn("1 findings", out.getvalue())
        self.assertNotIn("0 findings", out.getvalue())
        self.assertIn("Traceback", err.getvalue())

    def test_script_exit_codes(self):
        script = os.path.join(ROOT, "scripts", "check_all.py")
        ok = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("0 findings", ok.stdout)
        self.workflow(CLEAN.replace("actions/checkout@" + SHA, "actions/checkout@v4"))
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P2 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)


class NightlyStepTest(unittest.TestCase):
    """Run the exact shell lines the nightly workflow uses for P1 to P20."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        self.scripts = os.path.join(self.work, "scripts")
        os.makedirs(self.scripts)
        for name in ("check_all.py", "check_workflows.py", "collect_rules.py", "hardening_rules.py", "check_workflow_state.py", "check_schedule_freshness.py", "check_test_customers.py", "check_workflow_commands.py", "check_workflow_permissions.py", "check_workflow_arguments.py", "check_workflow_secrets.py", "check_gate_tools.py", "check_doc_commands.py", "check_workflow_yaml.py", "check_workflow_shell.py", "check_workflow_git.py", "workflow_text.py", "github_request.py", "check_self_check_guard.py", "check_vacuainterval_registry.py", "check_privileged_writers.py", "check_roles_bot.py", "check_playwright_runner.py", "check_dependabot_manifest.py", "check_unittest_discover.py", "check_workflow_paths.py", "check_workflow_shape.py", "check_workflow_names.py", "schedule_map.py", "schedule_health.py", "heal_missed_schedules.py", "check_heal_workflow.py", "check_gate_timeout.py", "check_preflight_guard.py", "check_flake_guard.py", "check_rehearsal_guard.py", "check_report_guard.py", "check_site_payload_guard.py", "check_gdscript_gate.py", "check_job_permissions.py", "check_run_cancellation.py", "check_scheduled_concurrency.py", "check_workflow_timeouts.py", "check_test_requirements.py", "check_organizer_commit_guard.py", "check_launch_gate.py", "check_redirected_log_guard.py", "check_bundle_guard.py", "check_scheduled_retry_guard.py", "check_bridge_ready_guard.py", "check_godot_pytest_skip_guard.py", "check_timing_failure_guard.py", "check_scheduled_dispatch.py", "check_caps_drift.py", "check_workflow_liveness.py", "check_generated_drift.py", "check_date_rollover_guard.py", "check_money_filter_guard.py", "check_owner_dues_issue_guard.py", "check_owner_dues_billing_guard.py", "check_customer_yaml_guard.py", "check_payment_link_guard.py"):
            shutil.copy(os.path.join(ROOT, "scripts", name), os.path.join(self.scripts, name))
        self.target = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.target, ".github", "workflows"))
        subprocess.run(["git", "init", "-q", self.target], check=False, capture_output=True)
        self.write(
            os.path.join(self.target, ".github", "workflows", "ci.yml"),
            "on: [push, pull_request]\n" + textwrap.dedent(CLEAN).lstrip("\n"),
        )
        self.write(os.path.join(self.work, "findings.txt"), "")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def use_real_checker(self):
        shutil.copy(os.path.join(ROOT, "scripts", "check_all.py"), os.path.join(self.scripts, "check_all.py"))
        shutil.copy(
            os.path.join(ROOT, "scripts", "check_workflows.py"),
            os.path.join(self.scripts, "check_workflows.py"),
        )

    def use_broken_checker(self, text):
        self.write(os.path.join(self.scripts, "check_all.py"), text)

    def use_stand_in(self, text):
        self.write(os.path.join(self.scripts, "check_all.py"), text)

    def run_step(self, extra_env=None):
        env = dict(os.environ, repo="KingVacua/Orca", target=self.target)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", nightly_step()],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
        )

    def findings(self):
        with open(os.path.join(self.work, "findings.txt"), encoding="utf-8") as handle:
            return handle.read()

    def test_the_block_is_in_the_nightly_run(self):
        step = nightly_step()
        self.assertIn("check_all.py", step)
        self.assertIn("P1-P20", step)

    def test_nightly_workflow_has_no_rule_skip_for_a_repository(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn('p_all_args=(--repo-name "$repo" --skip-p25)', workflow)
        skips = set(re.findall(r"--skip(?:-p|\s+P)\d+", workflow))
        self.assertEqual(skips - {"--skip-p25", "--skip-p26"}, set())

    def test_a_clean_run_writes_no_finding(self):
        self.use_real_checker()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_finding_is_copied(self):
        self.use_real_checker()
        self.write(
            os.path.join(self.target, ".github", "workflows", "ci.yml"),
            "on: [push, pull_request]\n" + CLEAN.replace("actions/checkout@" + SHA, "actions/checkout@v4"),
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P2 ", self.findings())
        self.assertNotIn("did not run", self.findings())

    def test_the_checkers_own_crash_finding_is_not_doubled(self):
        self.use_stand_in(
            "import sys\n"
            "print('checker:1: P1-P20 the check itself failed (RuntimeError: boom).')\n"
            "print('1 findings')\n"
            "sys.exit(1)\n"
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().count("P1-P20"), 1)
        self.assertNotIn("did not run", self.findings())

    def test_a_broken_check_is_not_a_clean_run(self):
        broken = {
            "an error at import": ("raise RuntimeError('boom')\n", "RuntimeError"),
            "a syntax error": ("def broken(:\n", "SyntaxError"),
            "a missing module": ("import no_such_module_here\n", "ModuleNotFoundError"),
        }
        for name, (text, needle) in broken.items():
            with self.subTest(name):
                self.write(os.path.join(self.work, "findings.txt"), "")
                self.use_broken_checker(text)
                result = self.run_step()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("P1-P20 the check did not run", self.findings())
                self.assertNotIn("0 findings", self.findings())
                self.assertIn(needle, result.stdout)

    def test_exit_zero_with_a_finding_line_is_still_listed(self):
        self.use_stand_in(
            "print('KingVacua/Orca/.github/workflows/ci.yml:1: P2 finding')\n"
            "print('1 findings')\n"
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P2 finding", self.findings())
        self.assertNotIn("did not run", self.findings())

    def test_exit_one_with_a_finding_line_does_not_add_did_not_run(self):
        self.use_stand_in(
            "print('KingVacua/Orca/.github/workflows/ci.yml:1: P2 finding')\n"
            "print('1 findings')\n"
            "raise SystemExit(1)\n"
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P2 finding", self.findings())
        self.assertNotIn("did not run", self.findings())

    def test_exit_one_with_no_finding_adds_did_not_run(self):
        self.use_stand_in("raise SystemExit(1)\n")
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P1-P20 the check did not run", self.findings())
        self.assertIn("(exit 1)", self.findings())
        self.assertNotIn("0 findings", self.findings())

    def test_traceback_with_nonzero_exit_is_reported(self):
        self.use_stand_in("raise RuntimeError('boom')\n")
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P1-P20 the check did not run", self.findings())
        self.assertNotIn("0 findings", self.findings())

    def test_shell_parser_handles_spaces_crlf_other_rule_and_filename(self):
        self.use_stand_in(
            "import sys\n"
            "sys.stdout.write('  KingVacua/Orca/.github/workflows/ci.yml:1: P2 leading space\\n')\n"
            "sys.stdout.write('KingVacua/Orca/.github/workflows/ci.yml:2: P3 trailing space   \\n')\n"
            "sys.stdout.write('KingVacua/Orca/.github/workflows/ci.yml:3: P4 crlf\\r\\n')\n"
            "sys.stdout.write('KingVacua/Orca/.github/workflows/ci.yml:4: P5 other rule\\n')\n"
            "sys.stdout.write('KingVacua/Orca/scripts/P1.py:12: not a rule finding\\n')\n"
            "sys.stdout.write('4 findings\\n')\n"
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in self.findings().splitlines() if line.strip()]
        self.assertEqual(
            lines,
            [
                "KingVacua/Orca/.github/workflows/ci.yml:1: P2 leading space",
                "KingVacua/Orca/.github/workflows/ci.yml:2: P3 trailing space",
                "KingVacua/Orca/.github/workflows/ci.yml:3: P4 crlf",
                "KingVacua/Orca/.github/workflows/ci.yml:4: P5 other rule",
            ],
        )

    def test_a_hanging_checker_becomes_a_finding(self):
        self.use_stand_in("import time\ntime.sleep(5)\n")
        result = self.run_step({"CHECK_ALL_TIMEOUT": "0.5s"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P1-P20 the check did not run", self.findings())
        self.assertIn("(exit 124)", self.findings())
        self.assertNotIn("0 findings", self.findings())


class WeeklyStepTest(unittest.TestCase):
    """Run the exact shell lines the Monday audit uses for P1 to P20."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        self.scripts = os.path.join(self.work, "scripts")
        os.makedirs(self.scripts)
        for name in ("check_all.py", "check_workflows.py", "collect_rules.py", "hardening_rules.py", "check_workflow_state.py", "check_schedule_freshness.py", "check_test_customers.py", "check_workflow_commands.py", "check_workflow_permissions.py", "check_workflow_arguments.py", "check_workflow_secrets.py", "check_gate_tools.py", "check_doc_commands.py", "check_workflow_yaml.py", "check_workflow_shell.py", "check_workflow_git.py", "workflow_text.py", "github_request.py", "check_self_check_guard.py", "check_vacuainterval_registry.py", "check_privileged_writers.py", "check_roles_bot.py", "check_playwright_runner.py", "check_dependabot_manifest.py", "check_unittest_discover.py", "check_workflow_paths.py", "check_workflow_shape.py", "check_workflow_names.py", "schedule_map.py", "schedule_health.py", "heal_missed_schedules.py", "check_heal_workflow.py", "check_gate_timeout.py", "check_preflight_guard.py", "check_flake_guard.py", "check_rehearsal_guard.py", "check_report_guard.py", "check_site_payload_guard.py", "check_gdscript_gate.py", "check_job_permissions.py", "check_run_cancellation.py", "check_scheduled_concurrency.py", "check_workflow_timeouts.py", "check_test_requirements.py", "check_organizer_commit_guard.py", "check_launch_gate.py", "check_redirected_log_guard.py", "check_bundle_guard.py", "check_scheduled_retry_guard.py", "check_bridge_ready_guard.py", "check_godot_pytest_skip_guard.py", "check_timing_failure_guard.py", "check_scheduled_dispatch.py", "check_caps_drift.py", "check_workflow_liveness.py", "check_generated_drift.py", "check_date_rollover_guard.py", "check_money_filter_guard.py", "check_owner_dues_issue_guard.py", "check_owner_dues_billing_guard.py", "check_customer_yaml_guard.py", "check_payment_link_guard.py"):
            shutil.copy(os.path.join(ROOT, "scripts", name), os.path.join(self.scripts, name))
        self.target = os.path.join(self.work, "Orca")
        os.makedirs(os.path.join(self.target, ".github", "workflows"))
        subprocess.run(["git", "init", "-q", self.target], check=False, capture_output=True)
        self.write(
            os.path.join(self.target, ".github", "workflows", "ci.yml"),
            "on: [push, pull_request]\n" + textwrap.dedent(CLEAN).lstrip("\n"),
        )
        self.write(os.path.join(self.work, "findings.txt"), "")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def use_broken_checker(self, text):
        self.write(os.path.join(self.scripts, "check_all.py"), text)

    def run_step(self):
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", weekly_step()],
            cwd=self.work,
            env=dict(os.environ, work=self.work, name="Orca", repo="KingVacua/Orca"),
            capture_output=True,
            text=True,
        )

    def findings(self):
        with open(os.path.join(self.work, "findings.txt"), encoding="utf-8") as handle:
            return handle.read()

    def test_the_run_fails_when_a_check_did_not_run(self):
        with open(WEEKLY, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("echo \"crashed=${crashed}\" >> \"$GITHUB_OUTPUT\"", text)
        self.assertIn("steps.check.outputs.crashed == '1'", text)

    def test_a_clean_run_writes_no_finding(self):
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_finding_is_copied(self):
        self.write(
            os.path.join(self.target, ".github", "workflows", "ci.yml"),
            "on: [push, pull_request]\n" + CLEAN.replace("actions/checkout@" + SHA, "actions/checkout@v4"),
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P2 ", self.findings())
        self.assertNotIn("P1-P20", self.findings())

    def test_a_real_p58_finding_is_not_a_crash_but_a_p58_crash_is(self):
        with open(WEEKLY, encoding="utf-8") as handle:
            text = handle.read()
        match = re.search(r'if grep -qE "([^"]+)" "\$work/findings-only\.txt"; then', text)
        self.assertIsNotNone(match)
        pattern = match.group(1)

        def matches(line):
            return subprocess.run(
                ["grep", "-qE", pattern], input=line, text=True, capture_output=True
            ).returncode == 0

        self.assertFalse(
            matches("KingVacua/Orca/tests/test_time.py:12: P58 wall-clock measurement uses time.monotonic")
        )
        self.assertTrue(
            matches("KingVacua/Orca:1: P58 the check did not run (exit 1). A run that fails is not a clean run.")
        )
        self.assertTrue(
            matches("KingVacua/Orca:1: P1-P20 the check did not run (exit 1). A run that fails is not a clean run.")
        )

    def test_a_broken_check_is_not_a_clean_run(self):
        broken = {
            "an error at import": ("raise RuntimeError('boom')\n", "RuntimeError"),
            "a syntax error": ("def broken(:\n", "SyntaxError"),
            "a missing module": ("import no_such_module_here\n", "ModuleNotFoundError"),
        }
        for name, (text, needle) in broken.items():
            with self.subTest(name):
                self.write(os.path.join(self.work, "findings.txt"), "")
                self.use_broken_checker(text)
                result = self.run_step()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("P1-P20 the check did not run", self.findings())
                self.assertNotIn("0 findings", self.findings())
                self.assertIn(needle, result.stdout)


class RuleRunnerTest(unittest.TestCase):
    """Adversarial tests for the per-rule runner and its output parser."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "work")
        self.repo = os.path.join(self.tmp, "repo")
        self.scripts = os.path.join(self.tmp, "scripts")
        os.makedirs(self.work)
        os.makedirs(self.scripts)
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))
        subprocess.run(["git", "init", "-q", self.repo], check=False, capture_output=True)
        self.write(
            os.path.join(self.repo, ".github", "workflows", "ci.yml"),
            "on: [push, pull_request]\n" + textwrap.dedent(CLEAN).lstrip("\n"),
        )
        self.make_scripts()

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def make_scripts(self, overrides=None):
        overrides = overrides or {}
        for _rules, script in check_all.RULE_SCRIPTS:
            path = os.path.join(self.scripts, script)
            if os.path.exists(path):
                os.remove(path)
            if script in overrides:
                text = overrides[script]
                if text is None:
                    continue
            else:
                text = "import sys\n"
            self.write(path, text)

    def run_cli(self, *extra, env=None):
        run_env = dict(os.environ)
        run_env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env:
            run_env.update(env)
        return subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_all.py"),
                self.repo,
                "--repo-name",
                "o/r",
                "--scripts-dir",
                self.scripts,
                *extra,
            ],
            cwd=self.work,
            env=run_env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def finding_lines(self, result):
        return [line for line in result.stdout.splitlines() if ": P" in line]

    def snapshot(self, root):
        state = {}
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [name for name in dirnames if name != ".git"]
            for name in filenames:
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, root)
                stat = os.stat(path)
                with open(path, "rb") as handle:
                    state[rel] = (stat.st_mtime_ns, handle.read())
        return state

    def test_exit_zero_with_no_output_passes_clean(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)
        self.assertNotIn("did not run", result.stdout)

    def test_exit_one_with_a_finding_lists_the_finding(self):
        self.make_scripts(
            {
                "check_workflows.py": (
                    "print('o/r/.github/workflows/ci.yml:1: P2 bad pin')\n"
                    "print('1 findings')\n"
                    "raise SystemExit(1)\n"
                )
            }
        )
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(": P2 bad pin", result.stdout)
        self.assertNotIn("did not run", result.stdout)
        self.assertNotIn("0 findings", result.stdout)

    def test_exit_zero_with_a_finding_still_lists_the_finding(self):
        self.make_scripts(
            {
                "check_workflows.py": (
                    "print('o/r/.github/workflows/ci.yml:1: P2 bad pin')\n"
                    "print('1 findings')\n"
                )
            }
        )
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(": P2 bad pin", result.stdout)
        self.assertNotIn("did not run", result.stdout)

    def test_exit_one_without_a_finding_adds_did_not_run(self):
        self.make_scripts({"check_workflows.py": "raise SystemExit(1)\n"})
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("P1-P9", result.stdout)
        self.assertIn("did not run (exit 1)", result.stdout)
        self.assertIn("1 findings", result.stdout)

    def test_exit_nonzero_with_no_output_is_reported(self):
        self.make_scripts({"check_workflows.py": "raise SystemExit(3)\n"})
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("P1-P9", result.stdout)
        self.assertIn("did not run (exit 3)", result.stdout)

    def test_traceback_nonzero_exit_is_reported_without_a_traceback(self):
        self.make_scripts(
            {"check_workflows.py": "raise RuntimeError('boom')\n"}
        )
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        self.assertIn("P1-P9", result.stdout)
        self.assertIn("did not run", result.stdout)
        self.assertIn("RuntimeError: boom", result.stdout)

    def test_garbage_output_is_a_finding(self):
        self.make_scripts(
            {"check_workflows.py": "print('garbage that is not a finding')\n"}
        )
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("P1-P9", result.stdout)
        self.assertIn("printed output that is not a finding", result.stdout)
        self.assertNotIn("0 findings", result.stdout)

    def test_hanging_rule_times_out_as_a_finding(self):
        self.make_scripts(
            {"check_workflows.py": "import time\ntime.sleep(5)\n"}
        )
        result = self.run_cli("--rule-timeout", "0.2")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("P1-P9", result.stdout)
        self.assertIn("timed out", result.stdout)
        self.assertNotIn("0 findings", result.stdout)

    def test_missing_script_file_gives_one_plain_finding(self):
        self.make_scripts({"check_workflows.py": None})
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P1-P9", findings[0])
        self.assertIn("check_workflows.py", findings[0])
        self.assertIn("missing from the scripts folder", findings[0])

    def test_syntax_error_script_gives_one_plain_finding(self):
        self.make_scripts({"check_workflows.py": "def broken(:\n"})
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P1-P9", findings[0])
        self.assertIn("check_workflows.py", findings[0])
        self.assertIn("SyntaxError", findings[0])

    def test_rule_table_entry_with_no_matching_script_gives_one_plain_finding(self):
        for rule, script in (("P99", None), ("P98", "absent_rule.py")):
            with self.subTest(script=script):
                findings = check_all.run_rule_scripts(
                    ((rule, script),), self.scripts, self.repo, "o/r"
                )
                self.assertEqual(len(findings), 1, findings)
                self.assertEqual(findings[0][2], rule)
                self.assertIn(rule, findings[0][3])
                if script is None:
                    self.assertIn("no matching script", findings[0][3])
                else:
                    self.assertIn(script, findings[0][3])

    def test_output_parser_handles_spaces_crlf_other_rule_and_filename(self):
        text = (
            "  o/r/file.yml:1: P2 leading space\n"
            "o/r/file.yml:2: P3 trailing space   \n"
            "o/r/file.yml:3: P4 crlf\r\n"
            "o/r/file.yml:4: P5 other rule\n"
            "o/r/scripts/P1.py:12: not a rule finding\n"
            "4 findings\n"
        )
        self.assertEqual(
            check_all._parse_output_lines(text),
            [
                ("o/r/file.yml", 1, "P2", "leading space"),
                ("o/r/file.yml", 2, "P3", "trailing space"),
                ("o/r/file.yml", 3, "P4", "crlf"),
                ("o/r/file.yml", 4, "P5", "other rule"),
            ],
        )
        self.make_scripts(
            {
                "check_workflows.py": (
                    "import sys\n"
                    "sys.stdout.write('  o/r/file.yml:1: P2 leading space\\n')\n"
                    "sys.stdout.write('o/r/file.yml:2: P3 trailing space   \\n')\n"
                    "sys.stdout.write('o/r/file.yml:3: P4 crlf\\r\\n')\n"
                    "sys.stdout.write('o/r/file.yml:4: P5 other rule\\n')\n"
                    "sys.stdout.write('o/r/scripts/P1.py:12: not a rule finding\\n')\n"
                    "sys.stdout.write('4 findings\\n')\n"
                )
            }
        )
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 4, combined)
        self.assertFalse(any("scripts/P1.py" in line for line in findings))
        self.assertTrue(any(": P2 leading space" in line for line in findings))
        self.assertTrue(any(": P5 other rule" in line for line in findings))

    def test_rule_write_cannot_change_the_target_or_another_rule(self):
        self.make_scripts(
            {
                "check_workflows.py": (
                    "import pathlib, sys\n"
                    "root = pathlib.Path(sys.argv[1])\n"
                    "(root / 'written.txt').write_text('changed', encoding='utf-8')\n"
                    "pathlib.Path('cwd-written.txt').write_text('changed', encoding='utf-8')\n"
                ),
                "collect_rules.py": (
                    "import pathlib, sys\n"
                    "root = pathlib.Path(sys.argv[1])\n"
                    "if (root / 'written.txt').exists():\n"
                    "    print('o/r/file.yml:1: P20 leaked write')\n"
                    "    print('1 findings')\n"
                    "    raise SystemExit(1)\n"
                ),
            }
        )
        before = self.snapshot(self.repo)
        work_before = set(os.listdir(self.work))
        result = self.run_cli()
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn("0 findings", result.stdout)
        self.assertEqual(self.snapshot(self.repo), before)
        self.assertEqual(set(os.listdir(self.work)), work_before)

    def test_full_check_all_leaves_the_temp_repo_unchanged(self):
        before = self.snapshot(self.repo)
        work_before = set(os.listdir(self.work))
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "scripts", "check_all.py"),
                self.repo,
                "--repo-name",
                "o/r",
                "--skip-p25",
                "--skip-p26",
            ],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(self.repo), before)
        self.assertEqual(set(os.listdir(self.work)), work_before)

    def copy_scripts_for_import(self):
        copied = os.path.join(self.tmp, "copy-scripts")
        os.makedirs(copied)
        for name in os.listdir(os.path.join(ROOT, "scripts")):
            if not name.endswith(".py"):
                continue
            source = os.path.join(ROOT, "scripts", name)
            target = os.path.join(copied, name)
            if name == "check_all.py":
                shutil.copy(source, target)
            else:
                os.symlink(source, target)
        return copied

    def run_copied_import_check(self, copied, env=None):
        run_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        if env:
            run_env.update(env)
        return subprocess.run(
            [
                sys.executable,
                os.path.join(copied, "check_all.py"),
                self.repo,
                "--repo-name",
                "o/r",
                "--skip-p25",
                "--skip-p26",
            ],
            cwd=self.work,
            env=run_env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_missing_script_in_import_path_is_one_plain_finding(self):
        copied = self.copy_scripts_for_import()
        os.remove(os.path.join(copied, "check_roles_bot.py"))
        result = self.run_copied_import_check(copied)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P49", findings[0])
        self.assertIn("check_roles_bot.py", findings[0])

    def test_syntax_error_in_import_path_is_one_plain_finding(self):
        copied = self.copy_scripts_for_import()
        os.remove(os.path.join(copied, "check_roles_bot.py"))
        self.write(os.path.join(copied, "check_roles_bot.py"), "def broken(:\n")
        result = self.run_copied_import_check(copied)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P49", findings[0])
        self.assertIn("check_roles_bot.py", findings[0])
        self.assertIn("SyntaxError", findings[0])

    def test_in_process_rule_crash_is_reported_without_a_traceback(self):
        copied = self.copy_scripts_for_import()
        os.remove(os.path.join(copied, "check_roles_bot.py"))
        self.write(
            os.path.join(copied, "check_roles_bot.py"),
            "def check_findings(root, repo_name=''):\n"
            "    raise RuntimeError('boom')\n",
        )
        result = self.run_copied_import_check(copied)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P49", findings[0])
        self.assertIn("check_roles_bot.py", findings[0])
        self.assertIn("RuntimeError: boom", findings[0])

    def test_in_process_rule_hang_times_out_as_a_finding(self):
        copied = self.copy_scripts_for_import()
        os.remove(os.path.join(copied, "check_roles_bot.py"))
        self.write(
            os.path.join(copied, "check_roles_bot.py"),
            "import time\n"
            "def check_findings(root, repo_name=''):\n"
            "    time.sleep(5)\n"
            "    return []\n",
        )
        result = self.run_copied_import_check(
            copied, env={"CHECK_ALL_RULE_TIMEOUT": "0.2"}
        )
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertNotIn("Traceback", combined)
        findings = self.finding_lines(result)
        self.assertEqual(len(findings), 1, combined)
        self.assertIn("P49", findings[0])
        self.assertIn("timed out", findings[0])

    def test_skip_flags_do_not_hide_another_rule_failure(self):
        self.make_scripts(
            {
                "check_workflows.py": (
                    "print('o/r/.github/workflows/ci.yml:1: P2 bad pin')\n"
                    "print('1 findings')\n"
                    "raise SystemExit(1)\n"
                ),
                "check_workflow_state.py": (
                    "print('o/r/.github/workflows/ci.yml:1: P25 missing state')\n"
                    "print('1 findings')\n"
                    "raise SystemExit(1)\n"
                ),
                "check_schedule_freshness.py": (
                    "print('o/r/.github/workflows/ci.yml:1: P26 stale schedule')\n"
                    "print('1 findings')\n"
                    "raise SystemExit(1)\n"
                ),
            }
        )
        all_result = self.run_cli()
        self.assertEqual(all_result.returncode, 1, all_result.stdout + all_result.stderr)
        all_lines = self.finding_lines(all_result)
        self.assertTrue(any(": P2 " in line for line in all_lines), all_lines)
        self.assertTrue(any(": P25 " in line for line in all_lines), all_lines)
        self.assertTrue(any(": P26 " in line for line in all_lines), all_lines)

        skipped = self.run_cli("--skip-p25", "--skip-p26")
        self.assertEqual(skipped.returncode, 1, skipped.stdout + skipped.stderr)
        lines = self.finding_lines(skipped)
        self.assertEqual(len(lines), 1, skipped.stdout)
        self.assertIn(": P2 bad pin", lines[0])
        self.assertNotIn(": P25 ", skipped.stdout)
        self.assertNotIn(": P26 ", skipped.stdout)

        named = self.run_cli("--skip", "P25", "--skip", "P26")
        self.assertEqual(named.returncode, 1, named.stdout + named.stderr)
        self.assertEqual(len(self.finding_lines(named)), 1, named.stdout)
        self.assertIn(": P2 bad pin", named.stdout)

    def test_unknown_skip_name_is_refused_with_one_plain_line(self):
        for extra in (("--skip-p99",), ("--skip", "P99")):
            with self.subTest(extra=extra):
                result = self.run_cli(*extra)
                combined = result.stdout + result.stderr
                self.assertEqual(result.returncode, 2, combined)
                self.assertNotIn("Traceback", combined)
                self.assertNotIn("usage:", combined.lower())
                lines = [line for line in combined.splitlines() if line.strip()]
                self.assertEqual(len(lines), 1, combined)
                self.assertIn("unknown skip rule", lines[0])
                self.assertIn("99", lines[0])


class RuleRegistrationTest(unittest.TestCase):
    """Every registered P rule must be documented and every rule on disk wired."""

    SEPARATE_WORKFLOW_RULES = {
        "check_missing_secrets.py": "P81 runs in check-workflows.yml as its own step",
        "check_shared_drift.py": "P57 and P65 run in check-workflows.yml and pre-push-audit.yml",
        "check_test_timing.py": "P58 runs in weekly-audit.yml",
        "check_time_fragility.py": "P59 runs in pre-push-audit.yml",
    }

    def registered_p_numbers(self):
        numbers = set()
        for spec, _script in check_all.RULE_SCRIPTS:
            for match in re.finditer(r"P(\d+)(?:\s*-\s*P(\d+))?", spec):
                first = int(match.group(1))
                last = int(match.group(2) or first)
                numbers.update(range(first, last + 1))
        return numbers

    def test_every_registered_p_rule_is_in_readme_runbook_and_knowledge_index(self):
        import knowledge_check

        numbers = self.registered_p_numbers()
        self.assertTrue(numbers)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        rows = knowledge_check.parse_rules(readme)
        readme_numbers = {number for number, _line, _text in rows}

        with open(
            os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"),
            encoding="utf-8",
        ) as handle:
            causes = handle.read()
        guard_k = {}
        current_k = None
        for line in causes.splitlines():
            if line.startswith("## "):
                match = re.search(r"\(K-(\d+)\)", line)
                current_k = match.group(1) if match else None
                continue
            if not line.startswith("Guard:"):
                continue
            head = line.split(" - ", 1)[0]
            for match in re.finditer(r"\bP(\d+)\b", head):
                if current_k is not None:
                    guard_k.setdefault(int(match.group(1)), current_k)

        with open(os.path.join(ROOT, "docs", "RUNBOOK.md"), encoding="utf-8") as handle:
            runbook = handle.read()

        self.assertEqual(
            [],
            sorted(numbers - readme_numbers),
            "P rules in scripts/check_all.py are missing from the README P rule table",
        )
        self.assertEqual(
            [],
            sorted(numbers - set(guard_k)),
            "P rules in scripts/check_all.py are missing from the knowledge index Guard lines",
        )
        missing_runbook = sorted(
            "P%d (K-%s)" % (number, guard_k[number])
            for number in numbers
            if guard_k.get(number) and ("### K-%s - " % guard_k[number]) not in runbook
        )
        self.assertEqual(
            [],
            missing_runbook,
            "P rules in scripts/check_all.py are missing from docs/RUNBOOK.md",
        )

    def test_every_rule_script_on_disk_is_wired_into_check_all_or_a_workflow(self):
        import knowledge_check

        scripts_dir = os.path.join(ROOT, "scripts")
        registered = {script for _spec, script in check_all.RULE_SCRIPTS}
        exempt = set(knowledge_check.NON_GUARD_CHECK_SCRIPTS) | set(
            knowledge_check.KNOWN_DUPLICATE_CHECK_SCRIPTS
        )
        workflow_text = ""
        workflows_dir = os.path.join(ROOT, ".github", "workflows")
        for name in sorted(os.listdir(workflows_dir)):
            if not name.endswith((".yml", ".yaml")):
                continue
            with open(os.path.join(workflows_dir, name), encoding="utf-8") as handle:
                workflow_text += "\n" + handle.read()

        for name, reason in sorted(self.SEPARATE_WORKFLOW_RULES.items()):
            self.assertIn(
                "python3 scripts/%s" % name,
                workflow_text,
                "separate workflow rule %s is no longer invoked: %s" % (name, reason),
            )

        unwired = []
        for name in sorted(os.listdir(scripts_dir)):
            if not name.startswith("check_") or not name.endswith(".py"):
                continue
            if name == "check_all.py" or name in registered or name in exempt:
                continue
            if name in self.SEPARATE_WORKFLOW_RULES:
                continue
            with open(os.path.join(scripts_dir, name), encoding="utf-8") as handle:
                text = handle.read()
            is_rule_script = name.endswith("_guard.py") or bool(
                re.search(r"^RULE\s*=\s*[\"']P\d+[\"']", text, re.M)
            )
            if is_rule_script:
                unwired.append(name)
        self.assertEqual(
            [],
            unwired,
            "rule scripts exist in scripts/ but are not wired into scripts/check_all.py",
        )



if __name__ == "__main__":
    unittest.main()
