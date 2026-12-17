"""Tests for rule P44: sh steps do not use the bash-only pipefail option."""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_shell as ws  # noqa: E402

BASE_HEADER = """# Purpose: Test workflow shells.
# State: live
on: [push]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
%s    timeout-minutes: 5
    steps:
"""


class WorkflowShellTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.workflows = os.path.join(self.tmp, ".github", "workflows")
        os.makedirs(self.workflows)

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def workflow(self, steps, job_extra="    container: barichello/godot-ci:4.4\n", name="ci.yml"):
        text = (
            BASE_HEADER % job_extra
            + textwrap.indent(textwrap.dedent(steps).strip("\n"), "      ")
            + "\n"
        )
        self.write(".github/workflows/" + name, text)
        return text

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return ws.check(self.tmp, repo_name)

    @staticmethod
    def line_of(text, needle):
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        raise AssertionError("not found: %s" % needle)

    def test_container_default_shell_with_pipefail_fails(self):
        text = self.workflow(
            """
            - name: Start the game
              run: |
                set -Eeuo pipefail
                godot --headless --path game --quit
            """
        )
        line = self.line_of(text, "set -Eeuo pipefail")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(
            "KingVacua/pre-push-audit/.github/workflows/ci.yml:%d: P44" % line,
            found[0],
        )
        self.assertIn("Start the game", found[0])
        self.assertIn("job `t`", found[0])
        self.assertIn("container job default shell", found[0])
        self.assertIn("set -Eeuo pipefail", found[0])
        self.assertIn("Illegal option -o pipefail", found[0])
        self.assertIn("shell: bash", found[0])
        self.assertIn("K-29", found[0])

    def test_container_step_with_shell_bash_passes(self):
        self.workflow(
            """
            - name: Start the game
              shell: bash
              run: |
                set -Eeuo pipefail
                godot --headless --path game --quit
            """
        )
        self.assertEqual(self.check(), [])

    def test_explicit_shell_sh_on_regular_runner_fails(self):
        text = self.workflow(
            """
            - name: Check
              shell: sh
              run: |
                set -o pipefail
                echo ok
            """,
            job_extra="",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("step `shell: sh`", found[0])
        self.assertIn("set -o pipefail", found[0])

    def test_explicit_shell_sh_with_arguments_fails(self):
        self.workflow(
            """
            - name: Check
              shell: sh -e {0}
              run: |
                set -euo pipefail
                echo ok
            """,
            job_extra="",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("step `shell: sh -e {0}`", found[0])

    def test_job_defaults_shell_sh_fails(self):
        self.workflow(
            """
            - name: Check
              run: |
                set -e
                set -o pipefail
                echo ok
            """,
            job_extra="    container: alpine:3.19\n    defaults:\n      run:\n        shell: sh\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("job `defaults.run.shell: sh`", found[0])
        self.assertIn("set -o pipefail", found[0])

    def test_regular_runner_default_bash_passes(self):
        self.workflow(
            """
            - name: Check
              run: |
                set -Eeuo pipefail
                echo ok
            """,
            job_extra="",
        )
        self.assertEqual(self.check(), [])

    def test_comment_and_echo_do_not_fail(self):
        self.workflow(
            """
            - name: Check
              run: |
                # set -o pipefail
                echo "set -o pipefail is a bash option"
                echo ok
            """
        )
        self.assertEqual(self.check(), [])

    def test_inline_after_then_still_fails(self):
        self.workflow(
            """
            - name: Check
              run: |
                if true; then set -o pipefail; fi
                echo ok
            """
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("set -o pipefail", found[0])

    def test_check_all_includes_p43(self):
        self.workflow(
            """
            - name: Check
              run: |
                set -o pipefail
                echo ok
            """
        )
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P44", rules)

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.workflow(
            """
            - name: Do nothing
              run: echo ok
            """
        )
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"o/root": {}, "o/other": {}}}',
        )
        other = os.path.join(self.tmp, "clones", "other")
        os.makedirs(os.path.join(other, ".github", "workflows"))
        with open(
            os.path.join(other, ".github", "workflows", "ci.yml"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(
                BASE_HEADER % "    container: alpine:3.19\n"
                + textwrap.indent(
                    "- name: Start\n  run: |\n    set -o pipefail\n    echo ok\n",
                    "      ",
                )
            )
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ws.main(
                [
                    self.tmp,
                    "--repo-name",
                    "o/root",
                    "--clones",
                    os.path.join(self.tmp, "clones"),
                    "--contract",
                    os.path.join(self.tmp, "contract", "contract.json"),
                ]
            )
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
        self.assertIn("o/other/.github/workflows/ci.yml:", out.getvalue())
        self.assertIn(": P44", out.getvalue())
        self.assertIn("Illegal option -o pipefail", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(ws.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_shell_check(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_shell.py", workflow)


if __name__ == "__main__":
    unittest.main()
