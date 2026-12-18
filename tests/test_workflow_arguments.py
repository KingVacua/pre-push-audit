"""Tests for rule P38: workflow commands that pass bad arguments to scripts."""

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
import check_workflow_arguments as wa  # noqa: E402

WORKFLOW = """# Purpose: Test workflow arguments.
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

TOP = """import argparse
parser = argparse.ArgumentParser()
parser.add_argument("--contract", default="contract/contract.json")
parser.add_argument("--verbose", action="store_true")
sub = parser.add_subparsers(dest="command", required=True)
report = sub.add_parser("report")
report.add_argument("clones")
report.add_argument("--out", default="")
report.add_argument("--json", action="store_true")
calc = sub.add_parser("calc")
calc.add_argument("checkout")
calc.add_argument("--json", action="store_true")
parser.parse_args()
"""

BOTH = """import argparse
parser = argparse.ArgumentParser()
parser.add_argument("--contract", default="contract/contract.json")
sub = parser.add_subparsers(dest="command", required=True)
report = sub.add_parser("report")
report.add_argument("clones")
report.add_argument("--contract", default=argparse.SUPPRESS)
report.add_argument("--out", default="")
parser.parse_args()
"""

REQUIRED = """import argparse
parser = argparse.ArgumentParser()
parser.add_argument("root", nargs="?", default=".")
parser.add_argument("--canonical", required=True)
parser.parse_args()
"""

NO_HELP = """import argparse
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--contract", default="contract/contract.json")
parser.parse_args()
"""


class WorkflowArgumentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.workflows = os.path.join(self.tmp, ".github", "workflows")
        os.makedirs(self.workflows)
        self.write("scripts/top.py", TOP)
        self.write("scripts/both.py", BOTH)
        self.write("scripts/req.py", REQUIRED)

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def workflow(self, command, name="ci.yml"):
        return self.write(".github/workflows/" + name, WORKFLOW % command)

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return wa.check(self.tmp, repo_name)

    def test_top_level_option_after_subcommand_fails_with_file_line_and_command(self):
        command = "python3 scripts/top.py report clones --contract contract/contract.json --out out.json"
        self.workflow(command)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("KingVacua/pre-push-audit/.github/workflows/ci.yml:11: P38", found[0])
        self.assertIn("--contract", found[0])
        self.assertIn("after subcommand `report`", found[0])
        self.assertIn(command, found[0])
        self.assertIn("K-18", found[0])

    def test_top_level_option_before_subcommand_passes(self):
        self.workflow(
            "python3 scripts/top.py --contract contract/contract.json report clones --out out.json"
        )
        self.assertEqual(self.check(), [])

    def test_subcommand_option_after_subcommand_passes(self):
        self.workflow(
            "python3 scripts/both.py report clones --contract contract/contract.json --out out.json"
        )
        self.assertEqual(self.check(), [])

    def test_boolean_flag_then_value_flag_passes(self):
        self.workflow(
            "python3 scripts/top.py --verbose --contract contract/contract.json report clones --json --out out.json"
        )
        self.assertEqual(self.check(), [])

    def test_builtin_help_passes_for_top_level_subcommand_and_required_options(self):
        self.workflow(
            "python3 scripts/top.py --help && "
            "python3 scripts/top.py report --help && "
            "python3 scripts/top.py report clones --help && "
            "python3 scripts/req.py --help"
        )
        self.assertEqual(self.check(), [])

    def test_help_is_rejected_when_disabled(self):
        self.write("scripts/nohelp.py", NO_HELP)
        self.workflow("python3 scripts/nohelp.py --help")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("--help", found[0])
        self.assertIn("not accepted", found[0])
        self.assertIn("K-18", found[0])

    def test_unknown_option_fails(self):
        self.workflow("python3 scripts/top.py report clones --bogus value")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:11: P38", found[0])
        self.assertIn("--bogus", found[0])
        self.assertIn("not accepted", found[0])
        self.assertIn("K-18", found[0])

    def test_positional_argument_where_a_flag_is_expected_fails(self):
        self.workflow("python3 scripts/top.py report clones contract/contract.json")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:11: P38", found[0])
        self.assertIn("unexpected positional argument `contract/contract.json`", found[0])
        self.assertIn("flag name", found[0])
        self.assertIn("K-18", found[0])

    def test_missing_value_fails(self):
        self.workflow("python3 scripts/top.py report clones --out")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:11: P38", found[0])
        self.assertIn("`--out` needs a value", found[0])
        self.assertIn("K-18", found[0])

    def test_missing_positional_fails(self):
        self.workflow("python3 scripts/top.py report --out out.json")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("missing required positional argument `clones`", found[0])
        self.assertIn("K-18", found[0])

    def test_missing_required_option_fails(self):
        self.workflow("python3 scripts/req.py .")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("required option `--canonical` is missing", found[0])
        self.assertIn("K-18", found[0])

    def test_unknown_top_level_option_before_subcommand_fails(self):
        self.workflow("python3 scripts/top.py --bogus report clones")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("--bogus", found[0])
        self.assertIn("not accepted", found[0])
        self.assertIn("K-18", found[0])

    def test_missing_top_level_option_value_fails(self):
        self.workflow("python3 scripts/top.py --contract --verbose report clones")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("`--contract` needs a value", found[0])
        self.assertIn("K-18", found[0])

    def test_unknown_subcommand_fails(self):
        self.workflow("python3 scripts/top.py nope")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("unknown subcommand `nope`", found[0])
        self.assertIn("`report`", found[0])
        self.assertIn("K-18", found[0])

    def test_dynamic_array_expansion_is_left_alone(self):
        self.workflow("python3 scripts/top.py report clones ${ARGS[@]}")
        self.assertEqual(self.check(), [])

    def test_missing_script_and_non_python_commands_are_left_alone(self):
        self.workflow("python3 scripts/not_here.py --bad && echo python3 scripts/top.py nope")
        self.assertEqual(self.check(), [])

    def test_multiline_command_uses_first_line_and_reports_command(self):
        self.write(
            ".github/workflows/ci.yml",
            WORKFLOW % "|\n          python3 scripts/top.py report clones \\\n            --contract contract/contract.json",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("ci.yml:12: P38", found[0])
        self.assertIn("report clones --contract contract/contract.json", found[0])

    def test_check_all_includes_p38(self):
        self.workflow("python3 scripts/top.py report clones --contract contract/contract.json")
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P38", rules)

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.workflow("echo ok")
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"o/root": {}, "o/other": {}}}',
        )
        clones = os.path.join(self.tmp, "clones")
        other = os.path.join(clones, "other")
        os.makedirs(os.path.join(other, "scripts"))
        os.makedirs(os.path.join(other, ".github", "workflows"))
        with open(os.path.join(other, "scripts", "top.py"), "w", encoding="utf-8") as handle:
            handle.write(TOP)
        with open(
            os.path.join(other, ".github", "workflows", "ci.yml"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                WORKFLOW
                % "python3 scripts/top.py report clones --contract contract/contract.json"
            )
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wa.main(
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
        self.assertIn("o/other/.github/workflows/ci.yml:11: P38", out.getvalue())
        self.assertIn("--contract", out.getvalue())

    def test_shipped_workflows_pass(self):
        self.assertEqual(wa.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_arguments_check(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8"
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_arguments.py", workflow)


if __name__ == "__main__":
    unittest.main()
