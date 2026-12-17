"""Tests for rule P41: workflows install test tools before use, and fail loud."""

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
import check_gate_tools as gt  # noqa: E402

BASE_HEADER = """# Purpose: Test gate tools.
# State: live
on: [push]
permissions: {contents: read}
jobs:
  t:
    %s
    timeout-minutes: 5
    steps:
"""

PYTEST_IMPORT = """import pytest


def test_example():
    assert True
"""

FAIL_LOUD = '''"""Fail loud when pytest is missing."""

import sys

try:
    import pytest
except ImportError as error:
    print("pytest is missing: %s" % error, file=sys.stderr)
    raise SystemExit(1)
'''


class GateToolsTest(unittest.TestCase):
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

    def workflow(self, steps, runs_on="runs-on: ubuntu-latest", job_extra="", name="ci.yml"):
        text = (
            BASE_HEADER % runs_on
            + textwrap.indent(job_extra, "    ")
            + textwrap.indent(textwrap.dedent(steps).strip("\n"), "      ")
            + "\n"
        )
        if job_extra:
            # Put a job-level key at the same indent as runs-on.
            text = BASE_HEADER % runs_on
            lines = textwrap.dedent(steps).strip("\n").splitlines()
            body = "\n".join("      " + line for line in lines)
            text += textwrap.indent(job_extra.strip("\n"), "    ") + "\n" + body + "\n"
        self.write(".github/workflows/" + name, text)
        return text

    @staticmethod
    def line_of(text, needle):
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        raise AssertionError("not found: %s" % needle)

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return gt.check(self.tmp, repo_name)

    def test_pytest_without_install_fails_with_file_line_tool_and_reason(self):
        text = self.workflow(
            """
            - name: Run tests
              run: pytest -q
            """
        )
        line = self.line_of(text, "run: pytest -q")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(
            "KingVacua/pre-push-audit/.github/workflows/ci.yml:%d: P41" % line,
            found[0],
        )
        self.assertIn("pytest", found[0])
        self.assertIn("ubuntu-latest", found[0])
        self.assertIn("does not ship `pytest`", found[0])
        self.assertIn("no earlier step in job `t` installs `pytest`", found[0])
        self.assertIn("K-3", found[0])

    def test_python_m_pytest_without_install_fails(self):
        self.workflow(
            """
            - name: Run tests
              run: python3 -m pytest -q
            """
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("python -m pytest", found[0])
        self.assertIn("does not ship `pytest`", found[0])

    def test_ruff_without_install_fails(self):
        text = self.workflow(
            """
            - name: Lint
              run: ruff check .
            """
        )
        line = self.line_of(text, "run: ruff check")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:%d: P41" % line, found[0])
        self.assertIn("ruff", found[0])
        self.assertIn("does not ship `ruff`", found[0])

    def test_python_script_that_imports_pytest_fails(self):
        self.write("scripts/uses_pytest.py", PYTEST_IMPORT)
        self.workflow(
            """
            - name: Run a script
              run: python3 scripts/uses_pytest.py
            """
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("scripts/uses_pytest.py", found[0])
        self.assertIn("needs `pytest`", found[0])

    def test_gate_hook_with_pytest_tests_and_no_install_fails(self):
        self.write("tests/test_example.py", PYTEST_IMPORT)
        self.workflow(
            """
            - name: Run audit gates
              run: bash hooks/pre-push-audit.sh --check
            """
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("audit gate", found[0])
        self.assertIn("tests/test_example.py", found[0])
        self.assertIn("`python3 -m unittest`", found[0])
        self.assertIn("pytest", found[0])
        self.assertIn("K-3", found[0])

    def test_import_fallback_script_fails_with_file_line_tool_and_reason(self):
        path = self.write(
            "scripts/fallback.py",
            "try:\n    import pytest\nexcept ImportError:\n    import unittest\n",
        )
        line = 2
        found = self.check()
        self.assertTrue(any("scripts/fallback.py:%d: P41" % line in item for item in found), found)
        item = [item for item in found if "scripts/fallback.py" in item][0]
        self.assertIn("script imports `pytest`", item)
        self.assertIn("falls back to `unittest`", item)
        self.assertIn("instead of failing loud with a line naming the missing `pytest`", item)
        self.assertIn("K-3", item)
        self.assertTrue(os.path.isfile(path))

    def test_check_all_includes_p41(self):
        self.workflow(
            """
            - name: Run tests
              run: pytest -q
            """
        )
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P41", rules)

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
        clones = os.path.join(self.tmp, "clones")
        other = os.path.join(clones, "other")
        os.makedirs(os.path.join(other, ".github", "workflows"))
        with open(
            os.path.join(other, ".github", "workflows", "ci.yml"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(
                BASE_HEADER % "runs-on: ubuntu-latest"
                + textwrap.indent(
                    "- name: Run tests\n  run: pytest -q\n", "      "
                )
            )
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = gt.main(
                [
                    self.tmp,
                    "--repo-name",
                    "o/root",
                    "--clones",
                    clones,
                    "--contract",
                    os.path.join(self.tmp, "contract", "contract.json"),
                ]
            )
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
        self.assertIn("o/other/.github/workflows/ci.yml:", out.getvalue())
        self.assertIn(": P41", out.getvalue())
        self.assertIn("does not ship `pytest`", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(gt.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_gate_tool_check(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_gate_tools.py", workflow)

    def test_k3_entry_is_guarded_by_p41(self):
        with open(
            os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"),
            encoding="utf-8",
        ) as handle:
            causes = handle.read()
        start = causes.index("(K-3)")
        end = causes.find("\n## ", start)
        block = causes[start:] if end == -1 else causes[start:end]
        self.assertIn("Guard: P41", block)

    def test_tool_installed_earlier_passes(self):
        self.workflow(
            """
            - name: Install tools
              run: pip install --disable-pip-version-check --retries 3 --timeout 60 pytest==9.2.0 ruff==0.17.7
            - name: Run tests
              run: |
                pytest -q
                ruff check .
            """
        )
        self.assertEqual(self.check(), [])

    def test_install_in_same_step_before_test_passes(self):
        self.workflow(
            """
            - name: Test
              run: |
                pip install pytest
                pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_requirements_install_counts(self):
        self.write("requirements-dev.txt", "-r requirements.txt\npytest>=8,<9\n")
        self.write("requirements.txt", "httpx>=0.27,<1\n")
        self.workflow(
            """
            - name: Install
              run: pip install -r requirements-dev.txt
            - name: Test
              run: pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_project_extra_install_counts(self):
        self.write(
            "pyproject.toml",
            '[project]\nname = "demo"\n[project.optional-dependencies]\ntest = ["pytest>=8,<10"]\n',
        )
        self.workflow(
            """
            - name: Install
              run: pip install '.[test]'
            - name: Test
              run: python -m pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_composite_action_install_is_skipped(self):
        self.workflow(
            """
            - uses: ./.github/actions/setup-tools
            - name: Run tests
              run: pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_job_that_never_runs_is_skipped(self):
        self.workflow(
            """
            - name: Run tests
              run: pytest -q
            """,
            job_extra="if: false",
        )
        self.assertEqual(self.check(), [])

    def test_step_that_never_runs_is_skipped(self):
        self.workflow(
            """
            - name: Run tests
              if: false
              run: pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_runner_shipped_tool_passes(self):
        self.workflow(
            """
            - name: Run standard library tests
              run: python3 -m unittest discover -s tests
            """
        )
        self.assertEqual(self.check(), [])

    def test_non_ubuntu_runner_is_skipped(self):
        self.workflow(
            """
            - name: Run tests
              run: pytest -q
            """,
            runs_on="runs-on: self-hosted",
        )
        self.assertEqual(self.check(), [])

    def test_dynamic_install_is_skipped(self):
        self.workflow(
            """
            - name: Install a tool
              run: pip install "$TOOL"
            - name: Run tests
              run: pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_missing_script_is_skipped(self):
        self.workflow(
            """
            - name: Run a script
              run: python3 scripts/does_not_exist.py
            """
        )
        self.assertEqual(self.check(), [])

    def test_import_fallback_that_fails_loud_passes(self):
        self.write("scripts/fail_loud.py", FAIL_LOUD)
        self.assertEqual(self.check(), [])

    def test_install_in_another_job_does_not_count(self):
        self.write(
            ".github/workflows/ci.yml",
            BASE_HEADER % "runs-on: ubuntu-latest"
            + "      - name: Install\n        run: pip install pytest\n"
            + "  other:\n    runs-on: ubuntu-latest\n    steps:\n"
            + "      - name: Test\n        run: pytest -q\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("job `other`", found[0])

    def test_unrelated_pip_install_does_not_count(self):
        self.workflow(
            """
            - name: Install one package
              run: pip install requests
            - name: Run tests
              run: pytest -q
            """
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)

    def test_unreadable_requirements_file_is_skipped(self):
        self.workflow(
            """
            - name: Install
              run: pip install -r missing-requirements.txt
            - name: Run tests
              run: pytest -q
            """
        )
        self.assertEqual(self.check(), [])

    def test_makefile_test_gate_skips_hook_rule(self):
        self.write("tests/test_example.py", PYTEST_IMPORT)
        self.write("Makefile", "test:\n\tpython3 -m unittest discover -s tests\n")
        self.workflow(
            """
            - name: Run audit gates
              run: bash hooks/pre-push-audit.sh --check
            """
        )
        self.assertEqual(self.check(), [])


if __name__ == "__main__":
    unittest.main()
