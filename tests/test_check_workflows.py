#!/usr/bin/env python3
"""Unit tests for scripts/check_workflows.py. One test per rule, plus the reader."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import check_workflows as cw  # noqa: E402


class Repo:
    """A throwaway git repo with workflow files."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(["git", "-C", self.root] + list(args), check=False, capture_output=True, text=True)

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent(content).lstrip("\n"))
        return path

    def track(self, rel):
        self.write(rel, "#!/bin/sh\necho hi\n")
        self.git("add", "--", rel)

    def findings(self):
        return cw.check_repo(self.root, "o/r")

    def rules(self):
        return [f[2] for f in self.findings()]

    def close(self):
        self.tmp.cleanup()


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def workflow(self, body, name="ci.yml"):
        """Write a workflow. A triggers block is added when the body has none."""
        text = textwrap.dedent(body).lstrip("\n")
        if not any(line.startswith("on:") for line in text.splitlines()):
            text = "on: [push, pull_request]\n" + text
        self.repo.write(".github/workflows/" + name, text)


class ReaderTest(unittest.TestCase):
    def test_block_scalar_keeps_colons_and_dashes(self):
        doc = cw.load_yaml(
            textwrap.dedent(
                """
                jobs:
                  a:
                    steps:
                      - name: one
                        run: |
                          echo "x: y"
                          - not a list
                """
            )
        )
        run = doc.data["jobs"]["a"]["steps"][0]["run"]
        self.assertIn("x: y", run)
        self.assertIn("- not a list", run)
        self.assertEqual(doc.line(("jobs", "a", "steps", 0, "run")), 6)

    def test_flow_list_and_nested_steps(self):
        doc = cw.load_yaml(
            textwrap.dedent(
                """
                on:
                  push:
                    paths: ['a/**', "b.md"]
                jobs:
                  t:
                    steps:
                      - uses: actions/checkout@v4
                        with:
                          fetch-depth: 0
                """
            )
        )
        self.assertEqual(doc.data["on"]["push"]["paths"], ["a/**", "b.md"])
        step = doc.data["jobs"]["t"]["steps"][0]
        self.assertEqual(step["uses"], "actions/checkout@v4")
        self.assertEqual(step["with"]["fetch-depth"], "0")


class P1Test(WorkflowTest):
    def test_flags_exact_content_text(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: |
                      grep -q "Open chapters: prologue" out.log
            """
        )
        self.assertEqual(self.repo.rules(), ["P1"])

    def test_accepts_a_marker(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: |
                      grep -q "START OK" out.log
                      grep -Eq "[0-9]+ passed" out.log
                      grep -q " skipped" out.log
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P2Test(WorkflowTest):
    def test_flags_tag(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/checkout@v4
            """
        )
        self.assertEqual(self.repo.rules(), ["P2"])

    def test_accepts_full_sha_and_local(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
                  - uses: ./.github/workflows/reuse.yml
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P3Test(WorkflowTest):
    def test_flags_bare_and_wrong_operator(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: pip install ruff pytest
                  - run: python -m pip install "PyYAML>=6.0"
            """
        )
        self.assertEqual(self.repo.rules(), ["P3", "P3", "P3"])
        messages = [f[3] for f in self.repo.findings()]
        self.assertTrue(any("ruff has no version" in m for m in messages))
        self.assertTrue(any("PyYAML>=6.0 is not pinned with ==" in m for m in messages))

    def test_ignores_flags_and_shell_operators(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: pip install --retries 3 --timeout 60 pytest==8.0.0 2>&1 | tee install.log
            """
        )
        self.assertEqual(self.repo.rules(), [])

    def test_accepts_pinned_and_requirements_file(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: pip install "gdtoolkit==4.3.4"
                  - run: pip install -r requirements-dev.txt
                  - run: pip install .
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P4Test(WorkflowTest):
    def test_flags_a_script_without_the_executable_bit(self):
        self.repo.track("hooks/pre-push-audit.sh")
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: bash hooks/pre-push-audit.sh --check
            """
        )
        self.assertEqual(self.repo.rules(), ["P4"])

    def test_accepts_mode_100755(self):
        self.repo.track("hooks/pre-push-audit.sh")
        self.repo.git("update-index", "--chmod=+x", "hooks/pre-push-audit.sh")
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: bash hooks/pre-push-audit.sh --check
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P5Test(WorkflowTest):
    def test_flags_later_step_without_a_guard(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - id: prior
                    if: github.ref == 'refs/heads/main'
                    run: echo "has=true" >> "$GITHUB_OUTPUT"
                  - run: echo "${{ steps.prior.outputs.has }}"
            """
        )
        self.assertEqual(self.repo.rules(), ["P5"])

    def test_accepts_guarded_step(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - id: prior
                    if: github.ref == 'refs/heads/main'
                    run: echo "has=true" >> "$GITHUB_OUTPUT"
                  - if: always() && steps.prior.outcome == 'success'
                    run: echo "${{ steps.prior.outputs.has }}"
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P6Test(WorkflowTest):
    def test_flags_root_test_run_when_the_package_is_in_a_subfolder(self):
        self.repo.write("svc/pyproject.toml", "[project]\nname='svc'\n")
        self.repo.write("svc/tests/test_app.py", "def test_a():\n    assert True\n")
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - run: pytest -q
            """
        )
        self.assertEqual(self.repo.rules(), ["P6"])

    def test_accepts_working_directory(self):
        self.repo.write("svc/pyproject.toml", "[project]\nname='svc'\n")
        self.repo.write("svc/tests/test_app.py", "def test_a():\n    assert True\n")
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - working-directory: svc
                    run: pytest -q
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P7Test(WorkflowTest):
    def test_flags_a_path_filter_that_misses_the_tests(self):
        self.repo.write("tests/test_app.py", "def test_a():\n    assert True\n")
        self.workflow(
            """
            on:
              push:
                paths: ['app/**', '.github/workflows/**']
              pull_request:
                paths: ['app/**', '.github/workflows/**']
            jobs:
              t:
                steps:
                  - run: pytest tests/test_app.py
            """
        )
        self.assertEqual(self.repo.rules(), ["P7"])

    def test_accepts_a_filter_that_covers_the_tests(self):
        self.repo.write("tests/test_app.py", "def test_a():\n    assert True\n")
        self.workflow(
            """
            on:
              push:
                paths: ['tests/**', 'app/**', '.github/workflows/**']
              pull_request:
                paths: ['tests/**', 'app/**', '.github/workflows/**']
            jobs:
              t:
                steps:
                  - run: pytest tests/test_app.py
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P7NoTestsTest(WorkflowTest):
    def test_ignores_a_workflow_that_runs_no_tests(self):
        self.repo.write("tests/test_app.py", "def test_a():\n    assert True\n")
        self.workflow(
            """
            on:
              push:
                paths: ['app/**', '.github/workflows/**']
              pull_request:
                paths: ['app/**', '.github/workflows/**']
            jobs:
              t:
                steps:
                  - run: echo hi
            """
        )
        self.assertEqual(self.repo.rules(), [])


class P8Test(WorkflowTest):
    def test_flags_a_step_that_passes_with_no_token(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - env:
                      TOKEN: ${{ secrets.TOKEN }}
                    run: |
                      if [ -z "$TOKEN" ]; then
                        echo "missing"
                        exit 0
                      fi
            """
        )
        self.assertEqual(self.repo.rules(), ["P8"])

    def test_accepts_a_step_that_fails_with_no_token(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - env:
                      TOKEN: ${{ secrets.TOKEN }}
                    run: |
                      if [ -z "$TOKEN" ]; then
                        echo "missing"
                        exit 1
                      fi
            """
        )
        self.assertEqual(self.repo.rules(), [])

    def test_flags_continue_on_error_with_a_secret(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - continue-on-error: true
                    env:
                      TOKEN: ${{ secrets.TOKEN }}
                    run: ./deploy.sh
            """
        )
        self.assertEqual(self.repo.rules(), ["P8"])


class P9Test(WorkflowTest):
    def test_flags_path_filters_that_exclude_workflow_files(self):
        self.workflow(
            """
            on:
              push:
                paths: ['usages/**']
              pull_request:
                paths: ['usages/**']
            jobs:
              t:
                steps:
                  - run: echo ok
            """
        )
        rules = [f[2] for f in self.repo.findings() if f[2] == "P9"]
        self.assertEqual(rules, ["P9", "P9"])
        messages = " ".join(f[3] for f in self.repo.findings() if f[2] == "P9")
        self.assertIn("a pull request", messages)
        self.assertIn("a direct push to main", messages)
        self.assertIn("'.github/workflows/**'", messages)

    def test_accepts_a_filter_that_covers_workflow_files(self):
        self.workflow(
            """
            on:
              push:
                paths: ['usages/**', '.github/workflows/**']
              pull_request:
                paths: ['usages/**', '.github/workflows/**']
            jobs:
              t:
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.repo.rules(), [])

    def test_accepts_no_filter(self):
        self.workflow(
            """
            on: [push, pull_request]
            jobs:
              t:
                steps:
                  - run: echo ok
            """
        )
        self.assertEqual(self.repo.rules(), [])

    def test_flags_a_push_that_skips_main(self):
        self.workflow(
            """
            on:
              push:
                branches: [dev]
              pull_request:
            jobs:
              t:
                steps:
                  - run: echo ok
            """
        )
        findings = [f for f in self.repo.findings() if f[2] == "P9"]
        self.assertEqual(len(findings), 1)
        self.assertIn("a direct push to main", findings[0][3])

    def test_flags_a_repo_with_no_workflow(self):
        rules = self.repo.rules()
        self.assertEqual(rules, ["P9"])
        self.assertIn("no workflow file exists", self.repo.findings()[0][3])

    def test_line_points_at_the_on_block(self):
        self.workflow(
            """
            name: t
            on:
              pull_request:
                paths: ['docs/**']
              push:
            jobs:
              t:
                steps:
                  - run: echo ok
            """
        )
        findings = [f for f in self.repo.findings() if f[2] == "P9"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][1], 3)


class OutputTest(WorkflowTest):
    def test_exit_code_and_count_line(self):
        self.repo.write("tests/test_app.py", "def test_a():\n    assert True\n")
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/checkout@v4
            """,
            name="a.yml",
        )
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/setup-python@v5
            """,
            name="b.yml",
        )
        code = cw.main([self.repo.root, "--repo-name", "o/r"])
        self.assertEqual(code, 1)

    def test_one_finding_per_thing(self):
        self.repo.write("hooks/tool.sh", "#!/bin/sh\n")
        self.repo.git("add", "--", "hooks/tool.sh")
        self.workflow(
            """
            jobs:
              a:
                steps:
                  - run: bash hooks/tool.sh
              b:
                steps:
                  - run: bash hooks/tool.sh
            """
        )
        rules = [f for f in self.repo.findings() if f[2] == "P4"]
        self.assertEqual(len(rules), 1)

    def test_clean_repo_exits_zero(self):
        self.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
                  - run: echo ok
            """
        )
        self.assertEqual(cw.main([self.repo.root]), 0)


if __name__ == "__main__":
    unittest.main()
