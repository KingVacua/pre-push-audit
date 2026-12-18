"""Tests for scripts/check_all.py (rules P1 to P20) and its nightly and weekly steps."""

import contextlib
import io
import os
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
        for name in ("check_all.py", "check_workflows.py", "collect_rules.py", "hardening_rules.py", "check_workflow_state.py", "check_schedule_freshness.py", "check_test_customers.py", "check_workflow_commands.py", "check_workflow_permissions.py", "check_workflow_arguments.py", "check_workflow_secrets.py", "check_gate_tools.py", "check_doc_commands.py", "check_workflow_yaml.py", "check_workflow_shell.py", "check_workflow_git.py", "check_self_check_guard.py", "check_vacuainterval_registry.py", "check_privileged_writers.py", "check_roles_bot.py", "check_playwright_runner.py", "check_dependabot_manifest.py", "check_unittest_discover.py", "check_workflow_paths.py"):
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

    def run_step(self):
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", nightly_step()],
            cwd=self.work,
            env=dict(os.environ, repo="KingVacua/Orca", target=self.target),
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


class WeeklyStepTest(unittest.TestCase):
    """Run the exact shell lines the Monday audit uses for P1 to P20."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        self.scripts = os.path.join(self.work, "scripts")
        os.makedirs(self.scripts)
        for name in ("check_all.py", "check_workflows.py", "collect_rules.py", "hardening_rules.py", "check_workflow_state.py", "check_schedule_freshness.py", "check_test_customers.py", "check_workflow_commands.py", "check_workflow_permissions.py", "check_workflow_arguments.py", "check_workflow_secrets.py", "check_gate_tools.py", "check_doc_commands.py", "check_workflow_yaml.py", "check_workflow_shell.py", "check_workflow_git.py", "check_self_check_guard.py", "check_vacuainterval_registry.py", "check_privileged_writers.py", "check_roles_bot.py", "check_playwright_runner.py", "check_dependabot_manifest.py", "check_unittest_discover.py", "check_workflow_paths.py"):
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


if __name__ == "__main__":
    unittest.main()
