"""Tests for rule P36: untrusted GitHub event fields in workflow shell commands."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_commands as wc  # noqa: E402

WORKFLOW = """# Purpose: Test workflow commands.
# State: live
on: [push, pull_request]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Run a command
        run: %s
"""


class WorkflowCommandsTest(unittest.TestCase):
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

    def workflow(self, command, name="ci.yml"):
        return self.write(".github/workflows/" + name, WORKFLOW % command)

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return wc.check(self.tmp, repo_name)

    def test_each_untrusted_field_fails(self):
        fields = {
            "github.event.issue.title": "echo ${{ github.event.issue.title }}",
            "github.event.issue.body": "echo ${{ github.event.issue.body }}",
            "github.event.pull_request.title": "echo ${{ github.event.pull_request.title }}",
            "github.event.pull_request.body": "echo ${{ github.event.pull_request.body }}",
            "github.event.pull_request.head.ref": "echo ${{ github.event.pull_request.head.ref }}",
            "github.event.pull_request.head.label": "echo ${{ github.event.pull_request.head.label }}",
            "github.event.pull_request.head.repo.default_branch": "echo ${{ github.event.pull_request.head.repo.default_branch }}",
            "github.event.comment.body": "echo ${{ github.event.comment.body }}",
            "github.event.review.body": "echo ${{ github.event.review.body }}",
            "github.event.review_comment.body": "echo ${{ github.event.review_comment.body }}",
            "github.event.discussion.body": "echo ${{ github.event.discussion.body }}",
            "github.event.release.body": "echo ${{ github.event.release.body }}",
            "github.event.pages[0].page_name": "echo ${{ github.event.pages[0].page_name }}",
            "github.event.commits[0].message": "echo ${{ github.event.commits[0].message }}",
            "github.event.commits[0].author.email": "echo ${{ github.event.commits[0].author.email }}",
            "github.event.head_commit.message": "echo ${{ github.event.head_commit.message }}",
            "github.event.head_commit.author.name": "echo ${{ github.event.head_commit.author.name }}",
            "github.event.workflow_run.head_branch": "echo ${{ github.event.workflow_run.head_branch }}",
            "github.event.workflow_run.head_commit.message": "echo ${{ github.event.workflow_run.head_commit.message }}",
            "github.event.workflow_run.pull_requests[0].head.ref": "echo ${{ github.event.workflow_run.pull_requests[0].head.ref }}",
            "github.head_ref": "echo ${{ github.head_ref }}",
        }
        for field, command in fields.items():
            with self.subTest(field=field):
                self.workflow(command)
                found = self.check()
                self.assertEqual(len(found), 1, found)
                self.assertIn("KingVacua/pre-push-audit/.github/workflows/ci.yml:11: P36", found[0])
                self.assertIn(field, found[0])
                self.assertIn("K-25", found[0])

    def test_env_passed_value_passes(self):
        self.write(
            ".github/workflows/ci.yml",
            """# Purpose: Test workflow commands.
# State: live
on:
  issues:
    types: [opened]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Read the issue safely
        env:
          ISSUE_BODY: ${{ github.event.issue.body }}
        run: printf '%s\\n' "$ISSUE_BODY"
""",
        )
        self.assertEqual(self.check(), [])

    def test_workflow_with_no_run_steps_passes(self):
        self.write(
            ".github/workflows/ci.yml",
            """# Purpose: Test workflow commands.
# State: live
on: [push, pull_request]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
""",
        )
        self.assertEqual(self.check(), [])

    def test_allowlist_entry_that_matches_nothing_fails(self):
        self.workflow("echo ok")
        self.write(
            ".github/workflow-command-allowlist.txt",
            ".github/workflows/ci.yml | github.event.issue.body | old exception\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".github/workflow-command-allowlist.txt:1: P36", found[0])
        self.assertIn("matches nothing", found[0])

    def test_matching_allowlist_entry_passes_with_a_reason(self):
        self.workflow("echo ${{ github.event.issue.body }}")
        self.write(
            ".github/workflow-command-allowlist.txt",
            ".github/workflows/ci.yml | github.event.issue.body | quote is stripped before use\n",
        )
        self.assertEqual(self.check(), [])

    def test_allowlist_entry_without_a_reason_fails(self):
        self.workflow("echo ok")
        self.write(
            ".github/workflow-command-allowlist.txt",
            ".github/workflows/ci.yml | github.event.issue.body |\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("must name the workflow, the GitHub event field and the reason", found[0])

    def test_block_run_line_points_at_the_expansion(self):
        self.write(
            ".github/workflows/ci.yml",
            """# Purpose: Test workflow commands.
# State: live
on: [push, pull_request]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: |
          echo ok
          echo "${{ github.head_ref }}"
""",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".github/workflows/ci.yml:12: P36", found[0])

    def test_check_all_includes_p36(self):
        self.workflow("echo ${{ github.event.comment.body }}")
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P36", rules)

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.workflow("echo ok")
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"o/root": {}, "o/other": {}}}',
        )
        clones = os.path.join(self.tmp, "clones")
        other = os.path.join(clones, "other", ".github", "workflows")
        os.makedirs(other)
        with open(os.path.join(other, "ci.yml"), "w", encoding="utf-8") as handle:
            handle.write(WORKFLOW % "echo ${{ github.event.issue.title }}")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wc.main(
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
        self.assertIn("o/other/.github/workflows/ci.yml:11: P36", out.getvalue())
        self.assertIn("github.event.issue.title", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(wc.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_command_check(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_commands.py", workflow)

    def test_shipped_allowlist_is_comments_only(self):
        with open(os.path.join(ROOT, ".github", "workflow-command-allowlist.txt"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        entries = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(entries, [])


if __name__ == "__main__":
    unittest.main()
