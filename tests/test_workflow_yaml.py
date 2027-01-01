"""Tests for rule P43: workflow YAML has a valid top level and a jobs mapping."""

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
import check_workflow_yaml as wy  # noqa: E402

BASE_HEADER = """# Purpose: Test workflow YAML.
# State: live
name: ci
on: [push]
permissions: {contents: read}
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
"""


class WorkflowYamlTest(unittest.TestCase):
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

    def workflow(self, text, name="ci.yml"):
        self.write(".github/workflows/" + name, text)
        return text

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return wy.check(self.tmp, repo_name)

    @staticmethod
    def line_of(text, needle):
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        raise AssertionError("not found: %s" % needle)

    def test_stray_top_level_comment_text_fails(self):
        text = (
            "# Purpose: Test.\n"
            "# State: live\n"
            "name: probe\n"
            "\n"
            "# Manual only. It never runs on a push.\n"
            "offline or not yet registered cannot block normal work.\n"
            "on: [workflow_dispatch]\n"
            "jobs:\n"
            "  t:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: echo ok\n"
        )
        self.workflow(text)
        line = self.line_of(text, "offline or not yet registered")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(
            "KingVacua/pre-push-audit/.github/workflows/ci.yml:%d: P43" % line,
            found[0],
        )
        self.assertIn("YAML syntax error", found[0])
        self.assertIn("K-28", found[0])

    def test_truncated_workflow_without_jobs_fails(self):
        text = (
            "# Purpose: Test.\n"
            "# State: live\n"
            "name: workflow checker\n"
            "on:\n"
            "  push:\n"
            "    branches: [main]\n"
            "  workflow_dispatch:\n"
        )
        self.workflow(text)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:1: P43", found[0])
        self.assertIn("Required property is missing: jobs", found[0])
        self.assertIn("K-28", found[0])

    def test_empty_jobs_mapping_fails(self):
        text = BASE_HEADER.split("jobs:")[0] + "jobs: {}\n"
        self.workflow(text)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("non-empty mapping", found[0])

    def test_missing_on_trigger_fails(self):
        text = "name: ci\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
        self.workflow(text)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("Required property is missing: on", found[0])

    def test_valid_workflow_passes(self):
        self.workflow(
            BASE_HEADER
            + textwrap.indent("- name: Say hello\n  run: echo ok\n", "      ")
        )
        self.assertEqual(self.check(), [])

    def test_comments_document_markers_and_block_scalars_pass(self):
        text = (
            "---\n"
            + BASE_HEADER
            + "      - name: Write a message\n"
            + "        run: |\n"
            + "          echo first line\n"
            + "          second line without a colon\n"
            + "...\n"
        )
        self.workflow(text)
        self.assertEqual(self.check(), [])

    def test_flow_root_is_skipped(self):
        self.workflow("{name: ci, on: [push], jobs: {t: {runs-on: ubuntu-latest}}}\n")
        self.assertEqual(self.check(), [])

    def test_valid_flow_map_and_multiline_flow_list_parse(self):
        text = (
            "# Purpose: Test workflow YAML.\n"
            "# State: live\n"
            "name: ci\n"
            "on: [push]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  t:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    strategy:\n"
            "      matrix:\n"
            "        include:\n"
            "          - {python: '3.15'}\n"
            "        node-version: [\n"
            "          '4',\n"
            "          '5',\n"
            "        ]\n"
            "    steps:\n"
            "      - run: echo ok\n"
        )
        self.workflow(text)
        self.assertEqual(self.check(), [])
        doc = wy.check_workflows.load_yaml(text, strict=True)
        matrix = doc.data["jobs"]["t"]["strategy"]["matrix"]
        self.assertEqual(matrix["include"][0]["python"], "3.15")
        self.assertEqual(matrix["node-version"], ["4", "5"])

    def test_valid_scalar_continuations_and_anchor_block_parse(self):
        text = (
            "# Purpose: Test workflow YAML.\n"
            "# State: live\n"
            "name: ci\n"
            "on: [push]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  t:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - name: Check output\n"
            "        if: always() && steps.test.outputs.code != '' &&\n"
            "          steps.test.outputs.code != '0'\n"
            "        run:\n"
            "          echo \"BUILD_DIR=$(realpath ${{ github.workspace }}/../build)\" >> \"$GITHUB_ENV\"\n"
            "      - name: Download runtime\n"
            "        run: &download-runtime |\n"
            "          set -e\n"
            "          echo ok\n"
            "      - name: Reuse runtime\n"
            "        run: *download-runtime\n"
        )
        self.workflow(text)
        self.assertEqual(self.check(), [])
        doc = wy.check_workflows.load_yaml(text, strict=True)
        steps = doc.data["jobs"]["t"]["steps"]
        self.assertIn("steps.test.outputs.code != '0'", steps[0]["if"])
        self.assertIn("BUILD_DIR=", steps[0]["run"])
        self.assertEqual(steps[1]["run"], steps[2]["run"])

    def test_strict_still_rejects_unclosed_flow_and_trailing_quote_text(self):
        cases = (
            "matrix:\n  include:\n    - {python: '3.15'\n",
            "matrix:\n  include:\n    - {python: '3.15' extra}\n",
        )
        for body in cases:
            with self.subTest(body=body):
                text = (
                    "# Purpose: Test workflow YAML.\n"
                    "# State: live\n"
                    "name: ci\n"
                    "on: [push]\n"
                    "permissions: {}\n"
                    "jobs:\n"
                    "  t:\n"
                    "    runs-on: ubuntu-latest\n"
                    "    timeout-minutes: 5\n"
                    "    strategy:\n"
                    + "".join("      " + line + "\n" for line in body.splitlines())
                    + "    steps:\n"
                    "      - run: echo ok\n"
                )
                self.workflow(text)
                found = self.check()
                self.assertTrue(any(": P43 " in line for line in found), found)

    def test_check_all_includes_p42(self):
        self.workflow("name: ci\non: [push]\n")
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P43", rules)

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.workflow(
            BASE_HEADER
            + textwrap.indent("- name: Do nothing\n  run: echo ok\n", "      ")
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
            handle.write("name: broken\non: [push]\n")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wy.main(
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
        self.assertIn(": P43", out.getvalue())
        self.assertIn("Required property is missing: jobs", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(wy.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_yaml_check(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_yaml.py", workflow)


if __name__ == "__main__":
    unittest.main()
