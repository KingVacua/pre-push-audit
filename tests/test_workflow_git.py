"""Tests for rule P45: workflow git auth, commit staging and git identity."""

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
import check_workflow_git as cg  # noqa: E402

IDENTITY = """env:
  GIT_AUTHOR_NAME: bot
  GIT_AUTHOR_EMAIL: bot@example.com
  GIT_COMMITTER_NAME: bot
  GIT_COMMITTER_EMAIL: bot@example.com
"""

BASE_HEADER = """# Purpose: Test workflow git steps.
# State: live
on: [push]
permissions: {contents: read}
%sconcurrency:
  group: t-${{ github.ref }}
  cancel-in-progress: false
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          persist-credentials: false
"""

PUSH_TAIL = """      - name: Commit and push
        run: |
          git add -A -- status
          git commit -q -m "update status"
          git config --local http.https://github.com/.extraheader "AUTHORIZATION: basic x"
          git push --quiet origin HEAD:main
          git config --local --unset http.https://github.com/.extraheader
"""


class WorkflowGitTest(unittest.TestCase):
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

    def workflow(self, tail=PUSH_TAIL, name="self-check.yml", header=None):
        text = (header if header is not None else BASE_HEADER % IDENTITY) + tail
        self.write(".github/workflows/" + name, text)
        return text

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return cg.check(self.tmp, repo_name)

    @staticmethod
    def line_of(text, needle):
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        raise AssertionError("not found: %s" % needle)

    def test_clean_self_check_push_passes(self):
        self.write("scripts/self_check.py", "pass\n")
        self.workflow()
        self.assertEqual(self.check(), [])

    def test_missing_local_header_fails_k35(self):
        self.write("scripts/self_check.py", "pass\n")
        text = self.workflow(
            tail=PUSH_TAIL.replace(
                '          git config --local http.https://github.com/.extraheader "AUTHORIZATION: basic x"\n',
                "",
            )
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("self-check.yml", found[0])
        self.assertIn(": P45 ", found[0])
        self.assertIn("sets no local", found[0])
        self.assertIn("K-35", found[0])
        self.assertIn(":%d:" % self.line_of(text, "git push"), found[0])

    def test_missing_unset_fails_k35(self):
        self.write("scripts/self_check.py", "pass\n")
        self.workflow(
            tail=PUSH_TAIL.replace(
                "          git config --local --unset http.https://github.com/.extraheader\n",
                "",
            )
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("does not unset the local auth header", found[0])
        self.assertIn("K-35", found[0])

    def test_git_config_env_for_push_fails_k35(self):
        self.write("scripts/self_check.py", "pass\n")
        header = BASE_HEADER % (IDENTITY + "  GIT_CONFIG_COUNT: '1'\n")
        self.workflow(header=header)
        found = self.check()
        self.assertTrue(any("GIT_CONFIG_* env" in item and "K-35" in item for item in found), found)

    def test_commit_without_git_add_fails_k36(self):
        self.write("scripts/self_check.py", "pass\n")
        text = self.workflow(
            tail=PUSH_TAIL.replace("          git add -A -- status\n", "")
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("git commit without git add", found[0])
        self.assertIn("K-36", found[0])
        self.assertIn(":%d:" % self.line_of(text, "git commit"), found[0])

    def test_second_commit_needs_new_git_add(self):
        self.write("scripts/self_check.py", "pass\n")
        tail = """      - name: Commit twice
        run: |
          git add -A -- status
          git commit -q -m "first"
          git commit -q -m "second"
"""
        self.workflow(tail=tail)
        found = self.check()
        self.assertTrue(any("K-36" in item for item in found), found)

    def test_missing_identity_env_fails_k37(self):
        self.write("scripts/self_check.py", "pass\n")
        header = BASE_HEADER % ""
        self.workflow(header=header)
        found = self.check()
        self.assertTrue(any("without full git identity" in item and "K-37" in item for item in found), found)

    def test_rebase_without_identity_fails_k37(self):
        self.write("scripts/self_check.py", "pass\n")
        tail = """      - name: Sync
        run: |
          git pull --rebase origin main
"""
        self.workflow(tail=tail, header=BASE_HEADER % "")
        found = self.check()
        self.assertTrue(any("K-37" in item for item in found), found)

    def test_one_missing_identity_key_fails_k37(self):
        self.write("scripts/self_check.py", "pass\n")
        header = BASE_HEADER % (
            "env:\n"
            "  GIT_AUTHOR_NAME: bot\n"
            "  GIT_AUTHOR_EMAIL: bot@example.com\n"
            "  GIT_COMMITTER_NAME: bot\n"
        )
        self.workflow(header=header)
        found = self.check()
        self.assertTrue(any("K-37" in item and "GIT_COMMITTER_EMAIL" in item for item in found), found)

    def test_inline_git_config_identity_passes(self):
        self.write("scripts/self_check.py", "pass\n")
        tail = """      - name: Commit with local identity
        run: |
          git config user.name "KingVacua"
          git config user.email "bot@example.com"
          git add -A -- status
          git commit -q -m "update"
"""
        self.workflow(tail=tail, header=BASE_HEADER % "")
        self.assertEqual(self.check(), [])

    def test_non_self_check_other_repo_is_not_scoped_for_auth(self):
        header = """on: [push]
jobs:
  t:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          persist-credentials: false
      - name: Push with env auth
        env:
          GIT_CONFIG_COUNT: '1'
        run: |
          git config user.name "KingVacua"
          git config user.email "bot@example.com"
          git add -A -- .
          git commit -q -m "update"
          git push origin HEAD:main
"""
        self.write(".github/workflows/heartbeat.yml", header)
        self.assertEqual(self.check("KingVacua/Orca"), [])

    def test_comments_and_echoes_do_not_fail(self):
        self.write("scripts/self_check.py", "pass\n")
        tail = """      - name: Notes
        run: |
          # git commit -m x
          echo "git push origin main"
"""
        self.workflow(tail=tail, header=BASE_HEADER % "")
        self.assertEqual(self.check(), [])

    def test_check_all_includes_p45(self):
        self.write("scripts/self_check.py", "pass\n")
        self.workflow(tail=PUSH_TAIL.replace("          git add -A -- status\n", ""))
        rules = {item[2] for item in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P45", rules)

    def test_self_break_own_self_check_workflow_fails(self):
        workflow_path = os.path.join(ROOT, ".github", "workflows", "self-check.yml")
        with open(workflow_path, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace("git add -A -- status\n", "", 1)
        self.assertNotEqual(broken, text)
        self.write(".github/workflows/self-check.yml", broken)
        self.write("scripts/self_check.py", "pass\n")
        found = self.check()
        self.assertTrue(any("K-36" in item for item in found), found)

    def test_self_break_own_self_check_workflow_missing_unset_fails(self):
        workflow_path = os.path.join(ROOT, ".github", "workflows", "self-check.yml")
        with open(workflow_path, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace("git config --local --unset http.https://github.com/.extraheader", "true")
        self.assertNotEqual(broken, text)
        self.write(".github/workflows/self-check.yml", broken)
        self.write("scripts/self_check.py", "pass\n")
        found = self.check()
        self.assertTrue(any("K-35" in item for item in found), found)

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.write("scripts/self_check.py", "pass\n")
        self.workflow()
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"o/root": {}, "o/other": {}}}',
        )
        other = os.path.join(self.tmp, "clones", "other")
        os.makedirs(os.path.join(other, ".github", "workflows"))
        with open(
            os.path.join(other, ".github", "workflows", "self-check.yml"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(
                BASE_HEADER % IDENTITY
                + "      - name: Bad\n        run: |\n          git commit -m bad\n"
            )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cg.main([self.tmp, "--clones", os.path.join(self.tmp, "clones")])
        self.assertEqual(code, 1)
        self.assertIn("o/other/.github/workflows/self-check.yml", out.getvalue())
        self.assertIn("P45", out.getvalue())


if __name__ == "__main__":
    unittest.main()
