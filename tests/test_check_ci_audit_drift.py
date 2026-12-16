"""Tests for scripts/check_ci_audit_drift.py (rule P23) and its nightly step."""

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

import check_ci_audit_drift as drift  # noqa: E402

SHA_NEW = "3d3c42e5aac5ba805825da76410c181273ba90b1"
SHA_OLD = "11bd71901bbe5b1630ceea73d27597364c9af683"
SHA_OTHER = "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0"
TEMPLATE_REL = "ci-audit.yml"
WORKFLOW_REL = ".github/workflows/pre-push-audit.yml"

WORKFLOW_FILE = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
BEGIN = "# BEGIN P23 STEP"
END = "# END P23 STEP"


def template(uses="actions/checkout@" + SHA_OLD):
    """Return a root ci-audit.yml whose `uses:` line is line 11."""
    return (
        "name: pre-push audit\n"
        "on:\n"
        "  push:\n"
        "  pull_request:\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  audit:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: %s\n"
        "      - name: Run audit gates\n"
        "        run: bash hooks/pre-push-audit.sh --check\n" % uses
    )


def workflow(uses="actions/checkout@" + SHA_NEW):
    """Return a canonical workflow with the release comment P19 requires."""
    return (
        "name: pre-push audit\n"
        "on:\n"
        "  push:\n"
        "  pull_request:\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  audit:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: %s  # v7.0.1\n"
        "      - name: Run audit gates\n"
        "        run: bash hooks/pre-push-audit.sh --check\n" % uses
    )


def nightly_step():
    """Return the shell lines the nightly run uses to check P23.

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
    raise AssertionError("%s has no %s block: the nightly run lost the P23 step." % (WORKFLOW_FILE, BEGIN))


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def template(self, text=None):
        return self.write(TEMPLATE_REL, text or template())

    def workflow(self, rel=WORKFLOW_REL, text=None):
        return self.write(rel, text or workflow())

    def test_accepts_a_template_with_the_same_pin(self):
        self.template(template("actions/checkout@" + SHA_NEW))
        self.workflow()
        self.assertEqual(drift.check(self.repo, "o/r"), [])

    def test_accepts_a_template_without_the_release_comment(self):
        self.template(template("actions/checkout@" + SHA_NEW))
        self.workflow(text=workflow().replace("  # v7.0.1", ""))
        self.assertEqual(drift.check(self.repo, "o/r"), [])

    def test_accepts_a_repo_without_the_template(self):
        self.workflow()
        self.assertEqual(drift.check(self.repo, "o/r"), [])

    def test_flags_a_template_pin_that_drifted(self):
        self.template(template("actions/checkout@" + SHA_OLD))
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/ci-audit.yml:11: P23 ", found[0])
        self.assertIn("actions/checkout@" + SHA_OLD, found[0])
        self.assertIn(WORKFLOW_REL, found[0])
        self.assertIn("actions/checkout@" + SHA_NEW, found[0])
        self.assertIn("Update the template pin", found[0])

    def test_flags_a_moving_tag_in_the_template(self):
        self.template(template("actions/checkout@v7.0.1"))
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/ci-audit.yml:11: P23 ", found[0])
        self.assertIn("full 40-character commit SHA", found[0])

    def test_flags_a_template_action_with_no_canonical_pin(self):
        self.template(
            template("actions/checkout@" + SHA_NEW)
            + "      - uses: actions/setup-python@%s  # v7.1.0\n" % SHA_OTHER
        )
        self.workflow()
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/ci-audit.yml:14: P23 ", found[0])
        self.assertIn("no workflow", found[0])
        self.assertIn("actions/setup-python", found[0])

    def test_flags_a_different_pin_in_any_canonical_workflow(self):
        self.template(template("actions/checkout@" + SHA_NEW))
        self.workflow()
        self.workflow(rel=".github/workflows/ci.yml", text=workflow("actions/checkout@" + SHA_OLD))
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/ci-audit.yml:11: P23 ", found[0])
        self.assertIn(".github/workflows/ci.yml", found[0])
        self.assertIn("actions/checkout@" + SHA_OLD, found[0])

    def test_flags_a_template_when_no_workflow_file_exists(self):
        self.template(template("actions/checkout@" + SHA_NEW))
        shutil.rmtree(os.path.join(self.repo, ".github"))
        found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/ci-audit.yml:1: P23 ", found[0])
        self.assertIn("no workflow files", found[0])

    def test_flags_an_unreadable_template(self):
        target = self.template(template("actions/checkout@" + SHA_NEW))
        self.workflow()
        real_open = open

        def opener(path, mode="r", *args, **kwargs):
            if path == target:
                raise PermissionError(13, "Permission denied")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=opener):
            found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/ci-audit.yml:1: P23 ", found[0])
        self.assertIn("cannot be read", found[0])

    def test_flags_an_unreadable_workflow(self):
        self.template(template("actions/checkout@" + SHA_NEW))
        target = self.workflow()
        real_open = open

        def opener(path, mode="r", *args, **kwargs):
            if path == target:
                raise PermissionError(13, "Permission denied")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=opener):
            found = drift.check(self.repo, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/" + WORKFLOW_REL + ":1: P23 ", found[0])
        self.assertIn("cannot be read", found[0])

    def test_a_crash_is_a_finding_not_a_clean_run(self):
        self.template(template("actions/checkout@" + SHA_NEW))
        self.workflow()
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(drift, "check", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = drift.main([self.repo, "--repo-name", "o/r"])
        self.assertEqual(code, 1)
        self.assertIn("P23 the check itself failed", out.getvalue())
        self.assertIn("RuntimeError: boom", out.getvalue())
        self.assertIn("1 findings", out.getvalue())
        self.assertNotIn("0 findings", out.getvalue())
        self.assertIn("Traceback", err.getvalue())

    def test_script_exit_codes(self):
        script = os.path.join(ROOT, "scripts", "check_ci_audit_drift.py")
        self.template(template("actions/checkout@" + SHA_NEW))
        self.workflow()
        ok = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("0 findings", ok.stdout)
        self.template(template("actions/checkout@" + SHA_OLD))
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P23 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)


class NightlyStepTest(unittest.TestCase):
    """Run the exact shell lines the nightly workflow uses for P23."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.work, "scripts"))
        self.target = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.target, ".github", "workflows"))
        self.write(os.path.join(self.target, TEMPLATE_REL), template("actions/checkout@" + SHA_NEW))
        self.write(os.path.join(self.target, WORKFLOW_REL), workflow())
        self.write(os.path.join(self.work, "findings.txt"), "")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def use_real_checker(self):
        with open(os.path.join(ROOT, "scripts", "check_ci_audit_drift.py"), encoding="utf-8") as handle:
            self.write(os.path.join(self.work, "scripts", "check_ci_audit_drift.py"), handle.read())

    def use_broken_checker(self, text):
        self.write(os.path.join(self.work, "scripts", "check_ci_audit_drift.py"), text)

    def run_step(self):
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", nightly_step()],
            cwd=self.work,
            env=dict(os.environ, repo="KingVacua/pre-push-audit", target=self.target),
            capture_output=True,
            text=True,
        )

    def findings(self):
        with open(os.path.join(self.work, "findings.txt"), encoding="utf-8") as handle:
            return handle.read()

    def test_the_block_is_in_the_nightly_run(self):
        step = nightly_step()
        self.assertIn("check_ci_audit_drift.py", step)
        self.assertIn("P23", step)

    def test_a_clean_run_writes_no_finding(self):
        self.use_real_checker()
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_drifted_template_writes_the_finding(self):
        self.use_real_checker()
        self.write(os.path.join(self.target, TEMPLATE_REL), template("actions/checkout@" + SHA_OLD))
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P23 ", self.findings())
        self.assertIn("Update the template pin", self.findings())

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
                self.assertIn("P23 the check did not run", self.findings())
                self.assertNotIn("0 findings", self.findings())
                self.assertIn(needle, result.stdout)


if __name__ == "__main__":
    unittest.main()
