"""Tests for rule P53: workflow commands must name repository paths that exist."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "workflow_paths")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_paths as wp  # noqa: E402


class WorkflowPathsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = temp.name
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))

    def write(self, rel, text=""):
        path = os.path.join(self.repo, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def write_fixture(self, name, rel=".github/workflows/ci.yml"):
        source = os.path.join(FIXTURES, name)
        target = os.path.join(self.repo, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def findings(self):
        return wp.check_findings(self.repo, "KingVacua/Fixture")

    def test_missing_script_fails_k55(self):
        self.write_fixture("missing_script.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/ci.yml")
        self.assertEqual(line, 13)
        self.assertEqual(rule, "P53")
        self.assertIn("python3 scripts/does_not_exist.py", message)
        self.assertIn("scripts/does_not_exist.py", message)
        self.assertIn("K-55", message)
        self.assertTrue(wp.check(self.repo, "KingVacua/Fixture"))

    def test_missing_prefix_paths_fail(self):
        self.write_fixture("missing_prefix_paths.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 6)
        for _label, line, rule, message in findings:
            self.assertEqual(rule, "P53")
            self.assertGreater(line, 11)
            self.assertIn("K-55", message)
        text = "\n".join(message for _label, _line, _rule, message in findings)
        for missing in (
            "tests/missing_test.py",
            "tools/missing.sh",
            "projects/missing-project",
            "game/missing.gd",
            "app/missing",
            "hooks/missing.sh",
        ):
            self.assertIn(missing, text)

    def test_passing_narrow_cases(self):
        self.write_fixture("passing_narrow.yml")
        self.write("scripts/real.py", "print('ok')\n")
        self.assertEqual(self.findings(), [])

    def test_heredoc_body_and_generated_temp_pass(self):
        self.write_fixture("passing_heredoc.yml")
        self.assertEqual(self.findings(), [])

    def test_working_directory_and_cd_are_resolved(self):
        self.write(
            ".github/workflows/ci.yml",
            "on: [push]\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  test:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - name: Working directory\n"
            "        working-directory: pkg\n"
            "        run: python3 scripts/missing.py\n"
            "      - name: Change directory\n"
            "        run: |\n"
            "          cd pkg\n"
            "          python3 tests/missing_test.py\n",
        )
        self.write("pkg/README.md", "pkg\n")
        findings = self.findings()
        self.assertEqual(len(findings), 2)
        text = "\n".join(message for _label, _line, _rule, message in findings)
        self.assertIn("scripts/missing.py", text)
        self.assertIn("tests/missing_test.py", text)
        self.write("pkg/scripts/missing.py", "print('ok')\n")
        self.write("pkg/tests/missing_test.py", "print('ok')\n")
        self.assertEqual(self.findings(), [])

    def test_checkout_paths_map_same_repo_and_skip_other_repo(self):
        self.write_fixture("checkout_paths.yml")
        self.write("scripts/real.py", "print('ok')\n")
        self.assertEqual(self.findings(), [])

    def test_unparsable_shell_command_is_skipped(self):
        self.write(
            ".github/workflows/ci.yml",
            "on: [push]\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  test:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: python3 scripts/missing.py \"unterminated\n",
        )
        self.assertEqual(self.findings(), [])

    def test_check_all_runs_p53(self):
        self.write_fixture("missing_script.yml")
        findings = check_all.check_repo(
            self.repo, "KingVacua/Fixture", include_state=False, include_freshness=False
        )
        self.assertIn("P53", [finding[2] for finding in findings])

    def test_cli_exits_one_and_names_repo_workflow_command_path(self):
        self.write_fixture("missing_script.yml")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wp.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 1)
        output = out.getvalue()
        self.assertIn("KingVacua/Fixture/.github/workflows/ci.yml:13: P53", output)
        self.assertIn("python3 scripts/does_not_exist.py", output)
        self.assertIn("scripts/does_not_exist.py", output)
        self.assertIn("K-55", output)
        self.assertIn("1 findings", output)

    def test_cli_clean_exits_zero(self):
        self.write_fixture("passing_narrow.yml")
        self.write("scripts/real.py", "print('ok')\n")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wp.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 0)
        self.assertIn("0 findings", out.getvalue())

    def test_cli_scans_contract_clones(self):
        root = os.path.join(self.tmp, "canonical")
        os.makedirs(os.path.join(root, ".github", "workflows"))
        with open(
            os.path.join(root, ".github", "workflows", "ci.yml"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                "on: [push]\npermissions: {contents: read}\njobs:\n  t:\n"
                "    runs-on: ubuntu-latest\n    steps:\n      - run: pytest -q\n"
            )
        clones = os.path.join(self.tmp, "clones")
        bad = os.path.join(clones, "Bad", ".github", "workflows")
        os.makedirs(bad)
        shutil.copyfile(
            os.path.join(FIXTURES, "missing_script.yml"),
            os.path.join(bad, "ci.yml"),
        )
        contract = os.path.join(self.tmp, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {"KingVacua/Root": {}, "KingVacua/Bad": {}}}, handle)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wp.main(
                [
                    root,
                    "--repo-name",
                    "KingVacua/Root",
                    "--clones",
                    clones,
                    "--contract",
                    contract,
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("KingVacua/Bad/.github/workflows/ci.yml", out.getvalue())
        self.assertIn("P53", out.getvalue())
        self.assertIn("1 findings", out.getvalue())


if __name__ == "__main__":
    unittest.main()
