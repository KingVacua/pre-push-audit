"""Tests for rule P39: required guards and docs for optional secrets."""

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
import check_workflow_secrets as ws  # noqa: E402

BASE_HEADER = """# Purpose: Test secret guards.
# State: live
on: [push]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
"""

PUBLIC = '''"""List public repositories without a token."""


def main():
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

OPTIONAL = '''"""Check public data. The token is optional."""

import os

TOKEN_ENV = "GH_TOKEN"


def main():
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        print("%s is not set; API check skipped" % TOKEN_ENV)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

REQUIRED = '''"""Open an issue. This script needs the token."""

import os
import sys


def main():
    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        print("::error::GH_TOKEN is not set.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

UNKNOWN = '''import os


def main():
    token = os.environ.get("GH_TOKEN", "")
    return 0 if token else 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

GUARD_PUBLIC = """
- name: Check public repositories
  env:
    GH_TOKEN: ${{ secrets.GH_TOKEN }}
  run: |
    set -Eeuo pipefail
    if [ -z "${GH_TOKEN:-}" ]; then
      echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
      exit 1
    fi
    python3 scripts/public.py
"""

GUARD_OPTIONAL = """
- name: Check public data
  env:
    GH_TOKEN: ${{ secrets.GH_TOKEN }}
  run: |
    set -Eeuo pipefail
    if [ -z "${GH_TOKEN:-}" ]; then
      echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
      exit 1
    fi
    python3 scripts/optional.py
"""

GUARD_REQUIRED = """
- name: Open an issue
  env:
    GH_TOKEN: ${{ secrets.GH_TOKEN }}
  run: |
    set -Eeuo pipefail
    if [ -z "${GH_TOKEN:-}" ]; then
      echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
      exit 1
    fi
    python3 scripts/required.py
"""


class WorkflowSecretsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.workflows = os.path.join(self.tmp, ".github", "workflows")
        os.makedirs(self.workflows)
        self.write("scripts/public.py", PUBLIC)
        self.write("scripts/optional.py", OPTIONAL)
        self.write("scripts/required.py", REQUIRED)
        self.write("scripts/unknown.py", UNKNOWN)

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def workflow(self, steps, header="", name="ci.yml"):
        text = header + BASE_HEADER + textwrap.indent(textwrap.dedent(steps).strip("\n"), "      ") + "\n"
        self.write(".github/workflows/" + name, text)
        return text

    @staticmethod
    def line_of(text, needle):
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        raise AssertionError("not found: %s" % needle)

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return ws.check(self.tmp, repo_name)

    def test_required_guard_on_public_script_fails_with_file_line_and_reason(self):
        text = self.workflow(GUARD_PUBLIC)
        guard_line = self.line_of(text, "if [ -z")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(
            "KingVacua/pre-push-audit/.github/workflows/ci.yml:%d: P39" % guard_line,
            found[0],
        )
        self.assertIn("secrets.GH_TOKEN", found[0])
        self.assertIn("scripts/public.py", found[0])
        self.assertIn("needs no token and works on public data", found[0])
        self.assertIn("K-9", found[0])

    def test_required_guard_on_optional_script_fails(self):
        self.workflow(GUARD_OPTIONAL)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("scripts/optional.py", found[0])
        self.assertIn("treats the token as optional", found[0])

    def test_required_guard_on_required_script_passes(self):
        self.workflow(GUARD_REQUIRED)
        self.assertEqual(self.check(), [])

    def test_optional_guard_and_public_script_pass(self):
        self.workflow(
            """
            - name: Check public repositories
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: |
                set -Eeuo pipefail
                if [ -n "${GH_TOKEN:-}" ]; then
                  echo "Token is set"
                fi
                python3 scripts/public.py
            """
        )
        self.assertEqual(self.check(), [])

    def test_guard_that_only_warns_passes(self):
        self.workflow(
            """
            - name: Check public repositories
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: |
                set -Eeuo pipefail
                if [ -z "${GH_TOKEN:-}" ]; then
                  echo "::warning::GH_TOKEN is not set; using public data"
                fi
                python3 scripts/public.py
            """
        )
        self.assertEqual(self.check(), [])

    def test_required_guard_in_write_step_is_skipped(self):
        self.workflow(
            """
            - name: Write a report
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: |
                set -Eeuo pipefail
                if [ -z "${GH_TOKEN:-}" ]; then
                  echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
                  exit 1
                fi
                python3 scripts/public.py
                git push origin HEAD:main
            """
        )
        self.assertEqual(self.check(), [])

    def test_unknown_script_is_skipped(self):
        self.workflow(
            """
            - name: Run unknown script
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: |
                set -Eeuo pipefail
                if [ -z "${GH_TOKEN:-}" ]; then
                  echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
                  exit 1
                fi
                python3 scripts/unknown.py
            """
        )
        self.assertEqual(self.check(), [])

    def test_step_with_no_script_is_skipped(self):
        self.workflow(
            """
            - name: Check inline data
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: |
                set -Eeuo pipefail
                if [ -z "${GH_TOKEN:-}" ]; then
                  echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
                  exit 1
                fi
                curl --fail https://api.github.com/repos/KingVacua/Orca
            """
        )
        self.assertEqual(self.check(), [])

    def test_builtin_github_token_guard_is_skipped(self):
        self.workflow(
            """
            - name: Check public repositories
              env:
                GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
              run: |
                set -Eeuo pipefail
                if [ -z "${GITHUB_TOKEN:-}" ]; then
                  echo "::error title=GITHUB_TOKEN missing::GITHUB_TOKEN is missing"
                  exit 1
                fi
                python3 scripts/public.py
            """
        )
        self.assertEqual(self.check(), [])

    def test_other_step_needing_token_says_move_the_guard(self):
        self.workflow(
            GUARD_PUBLIC
            + """
- name: Open an issue
  env:
    GH_TOKEN: ${{ secrets.GH_TOKEN }}
  run: |
    set -Eeuo pipefail
    if [ -z "${GH_TOKEN:-}" ]; then
      echo "::error title=GH_TOKEN missing::GH_TOKEN is missing"
      exit 1
    fi
    python3 scripts/required.py
"""
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("scripts/public.py", found[0])
        self.assertIn("Another step in job `t` calls scripts/required.py", found[0])
        self.assertIn("only on that step", found[0])

    def test_workflow_header_marking_optional_secret_required_fails(self):
        text = self.workflow(
            """
            - name: Check public repositories
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: python3 scripts/public.py
            """,
            header="# Requires: GH_TOKEN\n",
        )
        line = self.line_of(text, "# Requires: GH_TOKEN")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(
            "KingVacua/pre-push-audit/.github/workflows/ci.yml:%d: P39" % line,
            found[0],
        )
        self.assertIn("workflow docs mark `GH_TOKEN` as required", found[0])
        self.assertIn("scripts/public.py", found[0])
        self.assertIn("needs no token and works on public data", found[0])
        self.assertIn("K-9", found[0])

    def test_workflow_header_on_optional_script_fails(self):
        self.workflow(
            """
            - name: Check public data
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: python3 scripts/optional.py
            """,
            header="# Needs: GH_TOKEN\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("scripts/optional.py", found[0])
        self.assertIn("treats the token as optional", found[0])

    def test_workflow_header_with_required_script_passes(self):
        self.workflow(
            """
            - name: Open an issue
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: python3 scripts/required.py
            """,
            header="# Requires: GH_TOKEN\n",
        )
        self.assertEqual(self.check(), [])

    def test_workflow_header_with_write_step_is_skipped(self):
        self.workflow(
            """
            - name: Write a report
              env:
                GH_TOKEN: ${{ secrets.GH_TOKEN }}
              run: |
                python3 scripts/public.py
                git push origin HEAD:main
            """,
            header="# Requires: GH_TOKEN\n",
        )
        self.assertEqual(self.check(), [])

    def test_check_all_includes_p39(self):
        self.workflow(GUARD_PUBLIC)
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P39", rules)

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
        os.makedirs(os.path.join(other, "scripts"))
        os.makedirs(os.path.join(other, ".github", "workflows"))
        with open(os.path.join(other, "scripts", "public.py"), "w", encoding="utf-8") as handle:
            handle.write(PUBLIC)
        with open(
            os.path.join(other, ".github", "workflows", "ci.yml"), "w", encoding="utf-8"
        ) as handle:
            handle.write(BASE_HEADER + textwrap.indent(textwrap.dedent(GUARD_PUBLIC).strip("\n"), "      ") + "\n")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ws.main(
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
        self.assertIn(": P39", out.getvalue())
        self.assertIn("secrets.GH_TOKEN", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(ws.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_secret_check(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8"
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_secrets.py", workflow)


if __name__ == "__main__":
    unittest.main()
