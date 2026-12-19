"""Tests for scripts/check_self_check_drift.py (rule P22) and its nightly step."""

import contextlib
import io
import json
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

HEAL = """\
#!/usr/bin/env python3
print('heal')
"""

WORKFLOW_FILE = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
BEGIN = "# BEGIN P22 STEP"
END = "# END P22 STEP"


def nightly_run():
    """Return the shell lines of the whole nightly "Check every repository" step.

    A missing step is a failure: the nightly run would lose the check in silence.
    """
    with open(WORKFLOW_FILE, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    for index, line in enumerate(lines):
        if line.strip() != "- name: Check every repository":
            continue
        in_run = False
        block = []
        for inner in lines[index + 1:]:
            if not in_run:
                if inner.strip() == "run: |":
                    in_run = True
                continue
            if inner.strip() and len(inner) - len(inner.lstrip()) <= 8:
                break
            block.append(inner)
        width = min(
            (len(step) - len(step.lstrip()) for step in block if step.strip()),
            default=0,
        )
        return "\n".join(step[width:] if step.strip() else "" for step in block)
    raise AssertionError("%s has no Check every repository step: the nightly run lost it." % WORKFLOW_FILE)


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
        self.canonical = os.path.join(self.tmp, "canonical.py")
        self.heal_canonical = os.path.join(self.tmp, "heal_missed_schedules.py")
        self.write(".github/self-check/heal_missed_schedules.py", HEAL)
        self.set_canonical()

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def set_canonical(self, text=TEMPLATE, heal=HEAL):
        with open(self.canonical, "w", encoding="utf-8") as handle:
            handle.write(text)
        if heal is not None:
            with open(self.heal_canonical, "w", encoding="utf-8") as handle:
                handle.write(heal)

    def template(self, rel=".github/self-check/self_check.py", text=TEMPLATE):
        return self.write(rel, text)

    def workflow(self, text=WORKFLOW):
        return self.write(".github/workflows/self-check.yml", text)

    def contract(self, needs, repo="o/r"):
        path = os.path.join(self.tmp, "contract.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {repo: {"needs": needs}}}, handle)
        return path

    def test_accepts_a_template_that_renders_the_workflow_exactly(self):
        self.template()
        self.workflow()
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_accepts_both_template_paths(self):
        self.template()
        self.template("scripts/self_check.py")
        self.write("scripts/heal_missed_schedules.py", HEAL)
        self.workflow()
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_missing_heal_copy(self):
        self.template()
        self.workflow()
        os.remove(os.path.join(self.repo, ".github", "self-check", "heal_missed_schedules.py"))
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/self-check/heal_missed_schedules.py:1: P22 ", found[0])
        self.assertIn("is missing", found[0])

    def test_flags_a_stale_heal_copy(self):
        self.template()
        self.write(".github/self-check/heal_missed_schedules.py", HEAL + "# stale\n")
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/self-check/heal_missed_schedules.py:", found[0])
        self.assertIn("differs from the canonical heal script", found[0])

    def test_flags_a_stale_scripts_heal_copy(self):
        self.template()
        self.write("scripts/heal_missed_schedules.py", HEAL + "# stale\n")
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/scripts/heal_missed_schedules.py:", found[0])
        self.assertIn("differs from the canonical heal script", found[0])

    def test_flags_a_missing_canonical_heal_script(self):
        self.template()
        self.workflow()
        os.remove(self.heal_canonical)
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("does not exist", found[0])
        self.assertIn("canonical heal", found[0])

    def test_accepts_a_repo_without_a_template(self):
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_app_script_named_self_check_without_template_is_skipped(self):
        self.write("scripts/self_check.py", "def main():\n    pass\n")
        self.write("tests/test_self_check.py", "class AppTest:\n    pass\n")
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_scripts_copy_is_checked_when_the_self_check_workflow_exists(self):
        self.workflow()
        self.write("scripts/self_check.py", TEMPLATE + "\n# stale copy\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertTrue(
            any(
                line.startswith("o/r/scripts/self_check.py:")
                and "differs from the canonical copy" in line
                for line in found
            ),
            found,
        )

    def test_app_script_still_fails_when_contract_requires_self_check(self):
        self.write("scripts/self_check.py", "def main():\n    pass\n")
        contract = self.contract(["self-check"])
        found = drift.check(self.repo, self.canonical, "o/r", contract)
        self.assertTrue(
            any(
                "o/r/.github/self-check/self_check.py:1: P22 " in line
                and "is missing" in line
                for line in found
            ),
            found,
        )

    def test_flags_a_missing_template_when_the_contract_requires_self_check(self):
        contract = self.contract(["self-check"])
        found = drift.check(self.repo, self.canonical, "o/r", contract)
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/self-check/self_check.py:1: P22 ", found[0])
        self.assertIn("is missing", found[0])
        self.assertIn("self-check need", found[0])

    def test_skips_a_repo_the_contract_does_not_mark_with_self_check(self):
        contract = self.contract(["keepalive"])
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r", contract), [])

    def test_flags_a_contract_that_cannot_be_read(self):
        found = drift.check(
            self.repo, self.canonical, "o/r", os.path.join(self.tmp, "gone.json")
        )
        self.assertEqual(len(found), 1)
        self.assertIn("P22 ", found[0])
        self.assertIn("does not exist", found[0])

    def test_flags_a_contract_that_is_not_json(self):
        contract = os.path.join(self.tmp, "bad.json")
        with open(contract, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        found = drift.check(self.repo, self.canonical, "o/r", contract)
        self.assertEqual(len(found), 1)
        self.assertIn("P22 ", found[0])
        self.assertIn("not JSON", found[0])

    def test_flags_a_missing_canonical_even_without_a_template(self):
        os.remove(self.canonical)
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("does not exist", found[0])
        self.assertIn("Point --canonical at scripts/self_check.py in KingVacua/pre-push-audit.", found[0])

    def test_flags_a_missing_canonical_argument(self):
        self.template()
        self.workflow()
        found = drift.check(self.repo, "", "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no canonical copy was given", found[0])

    def test_flags_a_canonical_copy_that_cannot_be_read(self):
        folder = os.path.join(self.tmp, "folder")
        os.makedirs(folder)
        found = drift.check(self.repo, folder, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot be read", found[0])
        self.assertIn("Point --canonical at scripts/self_check.py in KingVacua/pre-push-audit.", found[0])

    def test_flags_a_workflow_that_does_not_match_the_render(self):
        self.template()
        self.workflow(WORKFLOW.replace("name: self-check", "name: other"))
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/self-check.yml:1: P22 ", found[0])
        self.assertIn(".github/self-check/self_check.py does not render", found[0])

    def test_flags_a_trailing_blank_line(self):
        self.template()
        self.workflow(WORKFLOW + "\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/self-check.yml:6: P22 ", found[0])

    def test_flags_a_stale_copy_that_still_renders_the_workflow(self):
        self.template()
        self.workflow()
        self.set_canonical(TEMPLATE + "\n# newer canonical line\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("o/r/.github/self-check/self_check.py:"))
        self.assertIn(": P22 ", found[0])
        self.assertIn("differs from the canonical copy", found[0])

    def test_flags_each_stale_template_copy(self):
        self.template()
        self.template("scripts/self_check.py", TEMPLATE + "\n# stale copy\n")
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("o/r/scripts/self_check.py:"))
        self.assertIn("differs from the canonical copy", found[0])

    def test_flags_both_a_stale_copy_and_its_wrong_render(self):
        self.template(text=TEMPLATE.replace("name: self-check", "name: other"))
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 2)
        self.assertTrue(any("differs from the canonical copy" in line for line in found))
        self.assertTrue(any(".github/self-check/self_check.py does not render" in line for line in found))

    def test_flags_a_missing_workflow(self):
        self.template()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/workflows/self-check.yml:1: P22 ", found[0])
        self.assertIn("no .github/workflows/self-check.yml", found[0])

    def test_flags_a_workflow_with_the_wrong_cron_count(self):
        self.template()
        self.workflow(WORKFLOW.replace("    - cron: '7 4 1 * *'\n", ""))
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("must hold two cron lines", found[0])
        self.assertIn("holds 1", found[0])

    def test_flags_a_template_that_cannot_be_loaded(self):
        self.set_canonical("def broken(:\n")
        self.template(text="def broken(:\n")
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/.github/self-check/self_check.py:1: P22 ", found[0])
        self.assertIn("SyntaxError", found[0])

    def test_flags_a_template_without_the_render_function(self):
        self.set_canonical("VALUE = 1\n")
        self.template(text="VALUE = 1\n")
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("workflow_text is missing", found[0])

    def test_flags_a_template_that_raises_while_rendering(self):
        self.set_canonical("def workflow_text(cron, keepalive_cron):\n    raise RuntimeError('boom')\n")
        self.template(text="def workflow_text(cron, keepalive_cron):\n    raise RuntimeError('boom')\n")
        self.workflow()
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("RuntimeError: boom", found[0])

    def test_a_crash_is_a_finding_not_a_clean_run(self):
        self.template()
        self.workflow()
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(drift, "check", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = drift.main([self.repo, "--canonical", self.canonical])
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
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0)
        self.assertIn("0 findings", ok.stdout)
        self.workflow(WORKFLOW.replace("name: self-check", "name: other"))
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P22 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_script_fails_on_a_wrong_canonical_path(self):
        script = os.path.join(ROOT, "scripts", "check_self_check_drift.py")
        self.template()
        self.workflow()
        wrong = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", os.path.join(self.tmp, "gone.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("does not exist", wrong.stdout)
        self.assertIn("1 findings", wrong.stdout)


GIT_STUB = """git() {
  local last
  for last in "$@"; do :; done
  mkdir -p "$last"
  cp -R "$FIXTURE"/. "$last"/
}"""


class NightlyRunTest(unittest.TestCase):
    """Run the whole nightly "Check every repository" step with stub checkers.

    The P22 block stays inside the per-repo loop, and the same summary step
    decides the exit code of the nightly run.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.work, "scripts"))
        os.makedirs(os.path.join(self.work, "hooks"))
        self.write(os.path.join(self.work, "hooks", "pre-push-audit.sh"), "")
        os.makedirs(os.path.join(self.work, "contract"))
        self.write(
            os.path.join(self.work, "contract", "contract.json"),
            json.dumps({"schema_version": 1, "repos": {"KingVacua/Orca": {"needs": ["self-check"]}}}),
        )
        self.write(os.path.join(self.work, "scripts", "repo_list.py"), "print('KingVacua/Orca')\n")
        for name in ("check_all.py", "check_hook_drift.py", "check_ci_audit_drift.py", "check_action_pin_agreement.py", "check_workflow_state.py", "check_shared_drift.py"):
            self.write(os.path.join(self.work, "scripts", name), "print('0 findings')\n")
        with open(os.path.join(ROOT, "scripts", "check_self_check_drift.py"), encoding="utf-8") as handle:
            self.write(os.path.join(self.work, "scripts", "check_self_check_drift.py"), handle.read())
        self.write(os.path.join(self.work, "scripts", "self_check.py"), TEMPLATE)
        self.write(os.path.join(self.work, "scripts", "heal_missed_schedules.py"), HEAL)
        self.step_summary = os.path.join(self.tmp, "step-summary.md")
        self.write(self.step_summary, "")
        self.fixture = os.path.join(self.tmp, "clone-source")
        os.makedirs(os.path.join(self.fixture, ".github", "self-check"))
        os.makedirs(os.path.join(self.fixture, ".github", "workflows"))
        self.write(os.path.join(self.fixture, ".github", "self-check", "self_check.py"), TEMPLATE)
        self.write(os.path.join(self.fixture, ".github", "self-check", "heal_missed_schedules.py"), HEAL)
        self.workflow(WORKFLOW)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def workflow(self, text):
        self.write(os.path.join(self.fixture, ".github", "workflows", "self-check.yml"), text)

    def read(self, rel):
        with open(os.path.join(self.work, rel), encoding="utf-8") as handle:
            return handle.read()

    def run_step(self):
        env = {key: value for key, value in os.environ.items() if key != "GH_TOKEN"}
        env.update(FIXTURE=self.fixture, GITHUB_STEP_SUMMARY=self.step_summary)
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", GIT_STUB + "\n" + nightly_run()],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
        )

    def test_a_p22_finding_in_the_loop_fails_the_nightly_run(self):
        lines = [line.strip() for line in nightly_run().splitlines()]
        begin = lines.index(BEGIN)
        end = lines.index(END)
        self.assertLess(lines.index("while read -r repo; do"), begin)
        self.assertLess(end, lines.index("done < repos.txt"))

        clean = self.run_step()
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertEqual(self.read("findings.txt").strip(), "")
        self.assertEqual(self.read("exit-code.txt"), "0")
        self.assertIn("No finding.", self.read("summary.md"))

        self.workflow(WORKFLOW.replace("name: self-check", "name: other"))
        drift = self.run_step()
        self.assertEqual(drift.returncode, 1, drift.stderr)
        self.assertIn("KingVacua/Orca/.github/workflows/self-check.yml:1: P22 ", self.read("findings.txt"))
        self.assertEqual(self.read("exit-code.txt"), "1")
        self.assertIn("Findings: 1", self.read("summary.md"))
        self.assertIn("KingVacua/Orca/.github/workflows/self-check.yml:1: P22 ", self.read("summary.md"))
        with open(self.step_summary, encoding="utf-8") as handle:
            self.assertIn("P22 ", handle.read())

    def test_a_stale_template_copy_in_the_loop_fails_the_nightly_run(self):
        self.write(
            os.path.join(self.fixture, ".github", "self-check", "self_check.py"),
            TEMPLATE + "\n# stale copy\n",
        )
        run = self.run_step()
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("KingVacua/Orca/.github/self-check/self_check.py:", self.read("findings.txt"))
        self.assertIn("differs from the canonical copy", self.read("findings.txt"))
        self.assertEqual(self.read("exit-code.txt"), "1")
        self.assertIn("Findings: 1", self.read("summary.md"))


class NightlyStepTest(unittest.TestCase):
    """Run the exact shell lines the nightly workflow uses for P22."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.work, "scripts"))
        os.makedirs(os.path.join(self.work, "contract"))
        self.write(
            os.path.join(self.work, "contract", "contract.json"),
            json.dumps({"schema_version": 1, "repos": {}}),
        )
        self.write(os.path.join(self.work, "scripts", "self_check.py"), TEMPLATE)
        self.write(os.path.join(self.work, "scripts", "heal_missed_schedules.py"), HEAL)
        self.target = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.target, ".github", "self-check"))
        os.makedirs(os.path.join(self.target, ".github", "workflows"))
        with open(os.path.join(self.target, ".github", "self-check", "self_check.py"), "w", encoding="utf-8") as handle:
            handle.write(TEMPLATE)
        with open(os.path.join(self.target, ".github", "self-check", "heal_missed_schedules.py"), "w", encoding="utf-8") as handle:
            handle.write(HEAL)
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
        self.assertIn("--canonical", step)
        self.assertIn("scripts/self_check.py", step)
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

    def test_a_stale_template_copy_writes_the_finding(self):
        self.use_real_checker()
        self.write(
            os.path.join(self.target, ".github", "self-check", "self_check.py"),
            TEMPLATE + "\n# stale copy\n",
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("differs from the canonical copy", self.findings())

    def test_a_stale_heal_copy_writes_the_finding(self):
        self.use_real_checker()
        self.write(
            os.path.join(self.target, ".github", "self-check", "heal_missed_schedules.py"),
            HEAL + "\n# stale copy\n",
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("differs from the canonical heal script", self.findings())

    def test_a_wrong_canonical_path_is_not_a_clean_run(self):
        self.use_real_checker()
        os.remove(os.path.join(self.work, "scripts", "self_check.py"))
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P22 ", self.findings())
        self.assertNotIn("0 findings", self.findings())

    def test_a_repo_without_a_template_is_skipped(self):
        self.use_real_checker()
        os.remove(os.path.join(self.target, ".github", "self-check", "self_check.py"))
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.findings().strip(), "")
        self.assertIn("0 findings", result.stdout)

    def test_a_repo_the_contract_requires_cannot_skip_the_template(self):
        self.use_real_checker()
        os.remove(os.path.join(self.target, ".github", "self-check", "self_check.py"))
        self.write(
            os.path.join(self.work, "contract", "contract.json"),
            json.dumps({"schema_version": 1, "repos": {"KingVacua/Orca": {"needs": ["self-check"]}}}),
        )
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("P22 ", self.findings())
        self.assertIn("is missing", self.findings())
        self.assertIn("self-check need", self.findings())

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
