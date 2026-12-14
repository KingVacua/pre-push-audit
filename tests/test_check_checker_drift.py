"""Tests for scripts/check_checker_drift.py (rule P21) and its nightly step."""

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

import check_checker_drift as drift  # noqa: E402

CANONICAL = "#!/usr/bin/env python3\nprint('checker')\n"

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
BEGIN = "# BEGIN P21 STEP"
END = "# END P21 STEP"


def nightly_step():
    """Return the shell lines the nightly run uses to check P21.

    A missing block is a failure: the nightly run would lose the rule in silence.
    """
    with open(WORKFLOW, encoding="utf-8") as handle:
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
    raise AssertionError("%s has no %s block: the nightly run lost the P21 step." % (WORKFLOW, BEGIN))


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        self.canonical = os.path.join(self.tmp, "canonical.py")
        self.write(self.canonical, CANONICAL)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def copy(self, text):
        return self.write(os.path.join(self.repo, "scripts", "check_workflows.py"), text)

    def test_accepts_an_identical_copy(self):
        self.copy(CANONICAL)
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_copy_that_drifted(self):
        self.copy("#!/usr/bin/env python3\nprint('older')\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/scripts/check_workflows.py:2: P21 ", found[0])
        self.assertIn("differs from the canonical copy", found[0])

    def test_flags_a_trailing_blank_line(self):
        self.copy(CANONICAL + "\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn(":3: P21 ", found[0])

    def test_accepts_a_repo_without_the_copy(self):
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_missing_copy_when_it_is_required(self):
        found = drift.check(self.repo, self.canonical, "o/r", required=True)
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/scripts/check_workflows.py:1: P21 ", found[0])
        self.assertIn("is missing", found[0])

    def test_flags_a_missing_canonical_even_without_a_copy(self):
        missing = os.path.join(self.tmp, "nope.py")
        found = drift.check(self.repo, missing, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("does not exist", found[0])

    def test_flags_a_canonical_copy_that_cannot_be_read(self):
        folder = os.path.join(self.tmp, "folder")
        os.makedirs(folder)
        self.copy(CANONICAL)
        found = drift.check(self.repo, folder, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot be read", found[0])
        self.assertIn("Drift cannot be checked", found[0])

    def test_flags_a_missing_canonical_argument(self):
        self.copy(CANONICAL)
        found = drift.check(self.repo, "", "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no canonical copy was given", found[0])

    def test_a_crash_is_a_finding_not_a_clean_run(self):
        self.copy(CANONICAL)
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(drift, "check", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = drift.main([self.repo, "--canonical", self.canonical])
        self.assertEqual(code, 1)
        self.assertIn("P21 the check itself failed", out.getvalue())
        self.assertIn("RuntimeError: boom", out.getvalue())
        self.assertIn("1 findings", out.getvalue())
        self.assertNotIn("0 findings", out.getvalue())
        self.assertIn("Traceback", err.getvalue())

    def test_script_exit_codes(self):
        script = os.path.join(ROOT, "scripts", "check_checker_drift.py")
        self.copy(CANONICAL)
        ok = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0)
        self.assertIn("0 findings", ok.stdout)
        self.copy("#!/usr/bin/env python3\nprint('drift')\n")
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P21 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_script_fails_when_a_required_copy_is_missing(self):
        script = os.path.join(ROOT, "scripts", "check_checker_drift.py")
        missing = subprocess.run(
            [
                sys.executable,
                script,
                self.repo,
                "--canonical",
                self.canonical,
                "--repo-name",
                "o/r",
                "--required",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(missing.returncode, 1)
        self.assertIn("is missing", missing.stdout)
        self.assertIn("1 findings", missing.stdout)

    def test_script_fails_on_a_wrong_canonical_path(self):
        script = os.path.join(ROOT, "scripts", "check_checker_drift.py")
        self.copy(CANONICAL)
        wrong = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", os.path.join(self.tmp, "gone.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("does not exist", wrong.stdout)
        self.assertIn("1 findings", wrong.stdout)


class NightlyStepTest(unittest.TestCase):
    """Run the exact shell lines the nightly workflow uses for P21."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.work, "scripts"))
        self.target = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.target, "scripts"))
        self.canonical = os.path.join(self.work, "scripts", "check_workflows.py")
        self.write(self.canonical, CANONICAL)
        self.write(os.path.join(self.target, "scripts", "check_workflows.py"), CANONICAL)
        self.write(os.path.join(self.work, "findings.txt"), "")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def use_real_checker(self):
        with open(os.path.join(ROOT, "scripts", "check_checker_drift.py"), encoding="utf-8") as handle:
            self.write(os.path.join(self.work, "scripts", "check_checker_drift.py"), handle.read())

    def use_broken_checker(self, text):
        self.write(os.path.join(self.work, "scripts", "check_checker_drift.py"), text)

    def run_step(self):
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", nightly_step()],
            cwd=self.work,
            env=dict(os.environ, repo="KingVacua/StepOne", target=self.target),
            capture_output=True,
            text=True,
        )

    def findings(self):
        with open(os.path.join(self.work, "findings.txt"), encoding="utf-8") as handle:
            return handle.read()

    def test_the_block_is_in_the_nightly_run(self):
        step = nightly_step()
        self.assertIn("check_checker_drift.py", step)
        self.assertIn("--required", step)

    def test_a_clean_run_writes_no_finding(self):
        self.use_real_checker()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_drifted_copy_writes_the_finding(self):
        self.use_real_checker()
        self.write(os.path.join(self.target, "scripts", "check_workflows.py"), CANONICAL + "\n")
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P21 ", self.findings())
        self.assertIn("differs from the canonical copy", self.findings())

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
                self.assertIn("P21 the check did not run", self.findings())
                self.assertNotIn("0 findings", self.findings())
                self.assertIn(needle, result.stdout)


if __name__ == "__main__":
    unittest.main()
