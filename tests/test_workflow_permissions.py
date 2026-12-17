"""Tests for rule P37: workflow-level write permissions."""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_permissions as wp  # noqa: E402

WORKFLOW = """# Purpose: Test workflow permissions.
# State: live
on: [push, pull_request]
%s
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Run a command
        run: echo ok
"""


class WorkflowPermissionsTest(unittest.TestCase):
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

    def workflow(self, permissions, name="ci.yml"):
        return self.write(".github/workflows/" + name, WORKFLOW % permissions)

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return wp.check(self.tmp, repo_name)

    def test_top_level_write_fails_with_file_line_and_scope(self):
        self.workflow("permissions:\n  contents: write")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("KingVacua/pre-push-audit/.github/workflows/ci.yml:5: P37", found[0])
        self.assertIn("contents", found[0])
        self.assertIn("write", found[0])
        self.assertIn("K-13", found[0])

    def test_top_level_actions_write_fails(self):
        self.workflow("permissions:\n  actions: write\n  contents: read")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:5: P37", found[0])
        self.assertIn("actions", found[0])

    def test_multiple_top_level_write_scopes_each_fail(self):
        self.workflow("permissions:\n  contents: write\n  actions: write")
        found = self.check()
        self.assertEqual(len(found), 2, found)
        self.assertIn("contents", found[0])
        self.assertIn("ci.yml:5: P37", found[0])
        self.assertIn("actions", found[1])
        self.assertIn("ci.yml:6: P37", found[1])

    def test_write_all_fails(self):
        self.workflow("permissions: write-all")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:4: P37", found[0])
        self.assertIn("write-all", found[0])

    def test_flow_mapping_with_write_fails(self):
        self.workflow("permissions: {contents: write}")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:4: P37", found[0])
        self.assertIn("contents", found[0])

    def test_top_level_read_all_passes(self):
        self.workflow("permissions: read-all")
        self.assertEqual(self.check(), [])

    def test_top_level_read_mapping_passes(self):
        self.workflow("permissions:\n  contents: read\n  actions: read")
        self.assertEqual(self.check(), [])

    def test_top_level_flow_read_mapping_passes(self):
        self.workflow("permissions: {contents: read}")
        self.assertEqual(self.check(), [])

    def test_empty_permissions_passes(self):
        self.workflow("permissions: {}")
        self.assertEqual(self.check(), [])

    def test_no_permissions_block_passes(self):
        self.workflow("")
        self.assertEqual(self.check(), [])

    def test_job_level_write_passes(self):
        self.write(
            ".github/workflows/ci.yml",
            """# Purpose: Test workflow permissions.
# State: live
on: [push, pull_request]
permissions: {}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: write
    steps:
      - name: Run a command
        run: echo ok
""",
        )
        self.assertEqual(self.check(), [])

    def test_nested_job_write_under_top_level_read_passes(self):
        self.write(
            ".github/workflows/ci.yml",
            """# Purpose: Test workflow permissions.
# State: live
on: [push, pull_request]
permissions:
  contents: read
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: write
    steps:
      - name: Run a command
        run: echo ok
""",
        )
        self.assertEqual(self.check(), [])

    def test_bad_yaml_fails_loudly(self):
        self.write(
            ".github/workflows/ci.yml",
            "# Purpose: Test workflow permissions.\n"
            "# State: live\n"
            "on: [push, pull_request\n"
            "permissions: {}\n"
            "jobs:\n"
            "  t:\n"
            "    runs-on: ubuntu-latest\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".github/workflows/ci.yml:1: P37", found[0])
        self.assertIn("cannot be parsed", found[0])

    def test_bad_yaml_indentation_fails_loudly(self):
        self.write(
            ".github/workflows/ci.yml",
            "# Purpose: Test workflow permissions.\n"
            "# State: live\n"
            "on: [push, pull_request]\n"
            "permissions:\n"
            "  contents: write\n"
            "    actions: write\n"
            "jobs:\n"
            "  t:\n"
            "    runs-on: ubuntu-latest\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("cannot be parsed", found[0])
        self.assertIn("indentation", found[0])

    def test_bad_yaml_makes_main_exit_one(self):
        self.write(
            ".github/workflows/ci.yml",
            "permissions: {\n  contents: write\n}\n",
        )
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wp.main([self.tmp, "--repo-name", "o/r"])
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
        self.assertIn("P37", out.getvalue())
        self.assertIn("cannot be parsed", out.getvalue())

    def test_check_all_includes_p37(self):
        self.workflow("permissions:\n  contents: write")
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P37", rules)

    def test_nightly_workflow_does_not_skip_p37(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8"
        ) as handle:
            workflow = handle.read()
        self.assertIn('p_all_args=(--repo-name "$repo" --skip-p25)', workflow)
        self.assertNotIn("--skip-p37", workflow)

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.workflow("permissions: {}")
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"o/root": {}, "o/other": {}}}',
        )
        clones = os.path.join(self.tmp, "clones")
        other = os.path.join(clones, "other", ".github", "workflows")
        os.makedirs(other)
        with open(os.path.join(other, "ci.yml"), "w", encoding="utf-8") as handle:
            handle.write(WORKFLOW % "permissions: write-all")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wp.main(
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
        self.assertIn("o/other/.github/workflows/ci.yml:4: P37", out.getvalue())
        self.assertIn("write-all", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(wp.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_permissions_check(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_permissions.py", workflow)


if __name__ == "__main__":
    unittest.main()
