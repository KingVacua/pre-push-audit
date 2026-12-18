"""Tests for scripts/check_workflow_state.py (rule P25) and its nightly step."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_state as states  # noqa: E402

WORKFLOW_FILE = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
BEGIN = "# BEGIN P25 STEP"
END = "# END P25 STEP"


def workflow(purpose="# Purpose: Test the workflow.", state="# State: live", on="on: [push, pull_request]"):
    """Return a minimal workflow with optional metadata and trigger lines."""
    lines = ["name: test"]
    if purpose is not None:
        lines.append(purpose)
    if state is not None:
        lines.append(state)
    lines.extend([
        on,
        "permissions: {contents: read}",
        "jobs:",
        "  t:",
        "    runs-on: ubuntu-latest",
        "    timeout-minutes: 5",
        "    steps:",
        "      - run: echo ok",
    ])
    return "\n".join(lines) + "\n"


def nightly_step():
    """Return the shell lines the nightly run uses to check P25."""
    with open(WORKFLOW_FILE, encoding="utf-8") as handle:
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
    raise AssertionError("%s has no %s block: the nightly run lost the P25 step." % (WORKFLOW_FILE, BEGIN))


class WorkflowStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))
        subprocess.run(["git", "init", "-q", self.repo], check=False, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def workflow(self, text=None, name="ci.yml"):
        return self.write(os.path.join(".github", "workflows", name), text if text is not None else workflow())

    def test_a_live_workflow_passes(self):
        self.workflow()
        self.assertEqual(states.check(self.repo, "o/r"), [])

    def test_a_dispatch_only_workflow_marked_live_fails(self):
        self.workflow(workflow(on="on:\n  workflow_dispatch:"))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/ci.yml:", found[0])
        self.assertIn("P25 ", found[0])
        self.assertIn("marked live", found[0])
        self.assertIn("workflow_dispatch", found[0])

    def test_live_with_dispatch_and_push_passes(self):
        self.workflow(workflow(on="on:\n  workflow_dispatch:\n  push:\n    branches: [main]"))
        self.assertEqual(states.check(self.repo, "o/r"), [])

    def test_a_workflow_with_no_purpose_fails(self):
        self.workflow(workflow(purpose=None))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/ci.yml:1: P25 ", found[0])
        self.assertIn("no one-line purpose", found[0])

    def test_a_workflow_with_no_state_fails(self):
        self.workflow(workflow(state=None))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no state", found[0])

    def test_an_unknown_state_fails(self):
        self.workflow(workflow(state="# State: dormant"))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("not one of live, gated or parked", found[0])

    def test_a_gated_workflow_with_its_switch_named_passes(self):
        self.workflow(
            workflow(
                state="# State: gated\n# Gate: vars.CI_POLLING_ENABLED",
                on="on:\n  workflow_dispatch:",
            )
        )
        self.assertEqual(states.check(self.repo, "o/r"), [])

    def test_a_gated_workflow_without_its_switch_named_fails(self):
        self.workflow(workflow(state="# State: gated", on="on:\n  workflow_dispatch:"))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("marked gated", found[0])
        self.assertIn("does not name the switch or secret", found[0])

    def test_a_gated_workflow_with_a_generic_gate_line_fails(self):
        self.workflow(
            workflow(
                state="# State: gated\n# Gate: waiting for access",
                on="on:\n  workflow_dispatch:",
            )
        )
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("does not name the switch or secret", found[0])

    def test_a_parked_workflow_with_a_reason_passes(self):
        self.workflow(
            workflow(
                state="# State: parked\n# Bring back: when the runner is self-hosted",
                on="on:\n  workflow_dispatch:",
            )
        )
        self.assertEqual(states.check(self.repo, "o/r"), [])

    def test_a_parked_workflow_without_a_reason_fails(self):
        self.workflow(workflow(state="# State: parked", on="on:\n  workflow_dispatch:"))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("marked parked", found[0])
        self.assertIn("does not name what would bring it back", found[0])

    def test_a_parked_workflow_with_an_empty_reason_fails(self):
        self.workflow(workflow(state="# State: parked\n# Bring back:", on="on:\n  workflow_dispatch:"))
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("marked parked", found[0])

    def test_an_exempted_workflow_passes(self):
        self.workflow(workflow(purpose=None, state=None))
        self.write(
            ".github/workflow-state-exemptions.txt",
            "# temporary\n.github/workflows/ci.yml | owner approved this exception\n",
        )
        self.assertEqual(states.check(self.repo, "o/r"), [])

    def test_an_exemption_without_a_reason_fails(self):
        self.workflow()
        self.write(".github/workflow-state-exemptions.txt", ".github/workflows/ci.yml |\n")
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn(".github/workflow-state-exemptions.txt:1: P25 ", found[0])
        self.assertIn("reason", found[0])

    def test_an_exemption_for_a_missing_workflow_fails(self):
        self.workflow()
        self.write(
            ".github/workflow-state-exemptions.txt",
            ".github/workflows/gone.yml | old workflow\n",
        )
        found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no such workflow exists", found[0])

    def test_no_workflow_files_is_a_finding(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(os.path.join(empty, ".github", "workflows"))
        found = states.check(empty, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no workflow files exist", found[0])

    def test_an_unreadable_workflow_is_a_finding(self):
        path = self.workflow()
        real_open = open

        def opener(name, mode="r", *args, **kwargs):
            if name == path:
                raise PermissionError(13, "Permission denied")
            return real_open(name, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=opener):
            found = states.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot be read", found[0])

    def test_main_reports_a_crash_as_a_finding(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(states, "check", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = states.main([self.repo, "--repo-name", "o/r"])
        self.assertEqual(code, 1)
        self.assertIn("P25 the check itself failed", out.getvalue())
        self.assertIn("RuntimeError: boom", out.getvalue())
        self.assertIn("Traceback", err.getvalue())

    def test_check_all_includes_p25(self):
        self.workflow(workflow(purpose=None, state=None))
        rules = {f[2] for f in check_all.check_repo(self.repo, "o/r")}
        self.assertIn("P25", rules)

    def test_check_all_can_skip_p25_for_the_separate_nightly_step(self):
        self.workflow(workflow(purpose=None, state=None))
        rules = {f[2] for f in check_all.check_repo(self.repo, "o/r", include_state=False)}
        self.assertNotIn("P25", rules)

    def test_pre_push_audit_workflows_pass(self):
        self.assertEqual(states.check(ROOT, "KingVacua/pre-push-audit"), [])


class NightlyStepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        self.scripts = os.path.join(self.work, "scripts")
        os.makedirs(self.scripts)
        self.write(os.path.join(self.work, "findings.txt"), "")
        self.target = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.target, ".github", "workflows"))
        self.write(os.path.join(self.target, ".github", "workflows", "ci.yml"), workflow())

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def use_real_checker(self):
        for name in ("check_workflow_state.py", "check_workflows.py", "workflow_text.py"):
            shutil.copy(os.path.join(ROOT, "scripts", name), os.path.join(self.scripts, name))

    def use_broken_checker(self, text):
        self.write(os.path.join(self.scripts, "check_workflow_state.py"), text)

    def run_step(self, repo="KingVacua/pre-push-audit"):
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", nightly_step()],
            cwd=self.work,
            env=dict(os.environ, repo=repo, target=self.target),
            capture_output=True,
            text=True,
        )

    def findings(self):
        with open(os.path.join(self.work, "findings.txt"), encoding="utf-8") as handle:
            return handle.read()

    def test_the_block_is_in_the_nightly_run(self):
        step = nightly_step()
        self.assertIn("check_workflow_state.py", step)
        self.assertIn("P25", step)

    def test_a_clean_run_writes_no_finding(self):
        self.use_real_checker()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_bad_workflow_writes_the_finding(self):
        self.use_real_checker()
        self.write(os.path.join(self.target, ".github", "workflows", "ci.yml"), workflow(purpose=None))
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P25 ", self.findings())
        self.assertIn("no one-line purpose", self.findings())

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
                self.assertIn("P25 the check did not run", self.findings())
                self.assertIn(needle, result.stdout)


if __name__ == "__main__":
    unittest.main()
