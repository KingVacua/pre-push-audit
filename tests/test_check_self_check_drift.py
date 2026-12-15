"""Tests for scripts/check_self_check_drift.py (rule P22) and its nightly step."""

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

import check_self_check_drift as drift  # noqa: E402

TEMPLATE = """\
def workflow_text(cron, keepalive_cron):
    return (
        "name: self-check\\n"
        "on:\\n"
        "  schedule:\\n"
        "    - cron: '%s'\\n"
        "    - cron: '%s'\\n"
        % (cron, keepalive_cron)
    )
"""

WORKFLOW = """\
name: self-check
on:
  schedule:
    - cron: '9,24,39,54 * * * *'
    - cron: '7 4 1 * *'
"""

WORKFLOW_FILE = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
BEGIN = "# BEGIN P22 STEP"
END = "# END P22 STEP"


def nightly_step():
    """Return the shell lines the nightly run uses to check P22.

    A missing block is a failure: the nightly run would lose the rule in silence.
    """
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
    raise AssertionError("%s has no %s block: the nightly run lost the P22 step." % (WORKFLOW_FILE, BEGIN))


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "self-check"))
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def template(self, rel=".github/self-check/self_check.py", text=TEMPLATE):
        return self.write(rel, text)

    def workflow(self, text=WORKFLOW):
        return self.write(".github/workflows/self-check.yml", text)

    def test_accepts_a_template_that_renders_the_workflow_exactly(self):
        self.template()
        self.workflow()
        self.assertEqual(drift.check(self.repo, "o/r"), [])

    def test_accepts_both_template_paths(self):
        self.template()
        self.template("scripts/self_check.py")
        self.workflow()
        self.assertEqual(drift.check(self.repo, "o/r"), [])

    def test_accepts_a_repo_without_a_template(self):
        self.assertEqual(drift.check(self.repo, "o/r"), [])

    def test_flags_a_workflow_that_does_not_match_the_render(self):
        self.template()
        self.workflow(WORKFLOW.replace("name: self-check", "name: other"))
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/self-check.yml:1: P22 ", found[0])
        self.assertIn(".github/self-check/self_check.py does not render", found[0])

    def test_flags_a_trailing_blank_line(self):
        self.template()
        self.workflow(WORKFLOW + "\n")
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/self-check.yml:6: P22 ", found[0])

    def test_flags_each_template_that_differs(self):
        self.template(text=TEMPLATE.replace("name: self-check", "name: other"))
        self.template("scripts/self_check.py")
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn(".github/self-check/self_check.py does not render", found[0])

    def test_flags_a_missing_workflow(self):
        self.template()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/self-check.yml:1: P22 ", found[0])
        self.assertIn("no .github/workflows/self-check.yml", found[0])

    def test_flags_a_workflow_with_the_wrong_cron_count(self):
        self.template()
        self.workflow(WORKFLOW.replace("    - cron: '7 4 1 * *'\n", ""))
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("must hold two cron lines", found[0])
        self.assertIn("holds 1", found[0])

    def test_flags_a_template_that_cannot_be_loaded(self):
        self.template(text="def broken(:\n")
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/self-check/self_check.py:1: P22 ", found[0])
        self.assertIn("SyntaxError", found[0])

    def test_flags_a_template_without_the_render_function(self):
        self.template(text="VALUE = 1\n")
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("workflow_text is missing", found[0])

    def test_flags_a_template_that_raises_while_rendering(self):
        self.template(text="def workflow_text(cron, keepalive_cron):\n    raise RuntimeError('boom')\n")
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("RuntimeError: boom", found[0])

    def test_a_crash_is_a_finding_not_a_clean_run(self):
        self.template()
        self.workflow()
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(drift, "check", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = drift.main([self.repo])
        self.assertEqual(code, 1)
        self.assertIn("P22 the check itself failed", out.getvalue())
        self.assertIn("RuntimeError: boom", out.getvalue())
        self.assertIn("1 findings", out.getvalue())
        self.assertNotIn("0 findings", out.getvalue())
        self.assertIn("Traceback", err.getvalue())

    def test_script_exit_codes(self):
        script = os.path.join(ROOT, "scripts", "check_self_check_drift.py")
        self.template()
        self.workflow()
        ok = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0)
        self.assertIn("0 findings", ok.stdout)
        self.workflow(WORKFLOW.replace("name: self-check", "name: other"))
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P22 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)


class NightlyStepTest(unittest.TestCase):
    """Run the exact shell lines the nightly workflow uses for P22."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.work, "scripts"))
        self.target = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.target, ".github", "self-check"))
        os.makedirs(os.path.join(self.target, ".github", "workflows"))
        with open(os.path.join(self.target, ".github", "self-check", "self_check.py"), "w", encoding="utf-8") as handle:
            handle.write(TEMPLATE)
        with open(os.path.join(self.target, ".github", "workflows", "self-check.yml"), "w", encoding="utf-8") as handle:
            handle.write(WORKFLOW)
        self.write(os.path.join(self.work, "findings.txt"), "")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def use_real_checker(self):
        with open(os.path.join(ROOT, "scripts", "check_self_check_drift.py"), encoding="utf-8") as handle:
            self.write(os.path.join(self.work, "scripts", "check_self_check_drift.py"), handle.read())

    def use_broken_checker(self, text):
        self.write(os.path.join(self.work, "scripts", "check_self_check_drift.py"), text)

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
        self.assertIn("check_self_check_drift.py", step)
        self.assertIn("P22", step)

    def test_a_clean_run_writes_no_finding(self):
        self.use_real_checker()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_drifted_workflow_writes_the_finding(self):
        self.use_real_checker()
        self.write(
            os.path.join(self.target, ".github", "workflows", "self-check.yml"),
            WORKFLOW.replace("name: self-check", "name: other"),
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P22 ", self.findings())
        self.assertIn("does not render", self.findings())

    def test_a_repo_without_a_template_is_skipped(self):
        self.use_real_checker()
        os.remove(os.path.join(self.target, ".github", "self-check", "self_check.py"))
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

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
                self.assertIn("P22 the check did not run", self.findings())
                self.assertNotIn("0 findings", self.findings())
                self.assertIn(needle, result.stdout)
