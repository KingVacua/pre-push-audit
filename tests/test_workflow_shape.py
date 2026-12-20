"""Tests for rules P54, P55 and P64: workflow shape and self-check concurrency."""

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
FIXTURES = os.path.join(HERE, "fixtures", "workflow_check")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_shape as shape  # noqa: E402


class WorkflowShapeTest(unittest.TestCase):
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
        return shape.check_findings(self.repo, "KingVacua/Fixture")

    def test_workflow_only_path_filter_fails_p54_and_names_file_job(self):
        self.write_fixture("path_filter_bad.yml")
        self.write("app/main.py", "print('code')\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/ci.yml")
        self.assertEqual(line, 7)
        self.assertEqual(rule, "P54")
        self.assertIn("job 'check'", message)
        self.assertIn(".github/workflows/**", message)
        self.assertIn("K-71", message)
        self.assertTrue(shape.check(self.repo, "KingVacua/Fixture"))

    def test_code_path_filter_passes_p54(self):
        self.write_fixture("path_filter_good.yml")
        self.write("app/main.py", "print('code')\n")
        self.assertEqual(self.findings(), [])

    def test_workflow_only_filter_passes_when_repo_has_no_code_outside_github(self):
        self.write_fixture("path_filter_bad.yml")
        self.write("README.md", "# docs only\n")
        self.assertEqual(self.findings(), [])

    def test_repeated_script_in_one_job_fails_p55_and_names_file_job(self):
        self.write_fixture("duplicate_command_bad.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/ci.yml")
        self.assertEqual(line, 19)
        self.assertEqual(rule, "P55")
        self.assertIn("job 'checks'", message)
        self.assertIn("scripts/build_preview.py", message)
        self.assertIn("K-71", message)
        self.assertTrue(shape.check(self.repo, "KingVacua/Fixture"))

    def test_distinct_scripts_pass_p55(self):
        self.write_fixture("duplicate_command_good.yml")
        self.assertEqual(self.findings(), [])

    def test_same_script_with_different_arguments_passes_p55(self):
        self.write_fixture("duplicate_command_good.yml")
        self.write(
            ".github/workflows/ci.yml",
            "name: same script different arguments\n"
            "on: [push, pull_request]\n"
            "permissions: {contents: read}\n"
            "concurrency: {group: fixture, cancel-in-progress: false}\n"
            "jobs:\n"
            "  checks:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - name: Run fast check\n"
            "        run: python3 scripts/check.py --mode fast\n"
            "      - name: Run full check\n"
            "        run: python3 scripts/check.py --mode full\n",
        )
        self.assertEqual(self.findings(), [])

    def test_repeated_full_step_command_fails_p55(self):
        self.write_fixture("duplicate_command_good.yml")
        self.write(
            ".github/workflows/ci.yml",
            "name: repeated step command\n"
            "on: [push, pull_request]\n"
            "permissions: {contents: read}\n"
            "concurrency: {group: fixture, cancel-in-progress: false}\n"
            "jobs:\n"
            "  checks:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - name: First check\n"
            "        run: ruff check .\n"
            "      - name: Second check\n"
            "        run: ruff check .\n",
        )
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][2], "P55")
        self.assertIn("job 'checks'", findings[0][3])

    def test_check_all_runs_p54_and_p55(self):
        self.write_fixture("path_filter_bad.yml")
        self.write("app/main.py", "print('code')\n")
        self.write("scripts/check_all.py", "print('ok')\n")
        self.write("tests/test_ok.py", "import unittest\n")
        findings = check_all.check_repo(
            self.repo, "KingVacua/Fixture", include_state=False, include_freshness=False
        )
        self.assertIn("P54", [finding[2] for finding in findings])
        with open(
            os.path.join(FIXTURES, "duplicate_command_bad.yml"), encoding="utf-8"
        ) as handle:
            bad_workflow = handle.read()
        self.write(".github/workflows/ci.yml", bad_workflow)
        findings = check_all.check_repo(
            self.repo, "KingVacua/Fixture", include_state=False, include_freshness=False
        )
        self.assertIn("P55", [finding[2] for finding in findings])

    def self_check_text(self, cancel="false", keepalive_if="github.event.schedule == '7 4 1 * *'", keepalive_group="status-writers-main"):
        return (
            "name: self-check\n"
            "on:\n"
            "  schedule:\n"
            "    - cron: '9,24,39,54 * * * *'\n"
            "    - cron: '7 4 1 * *'\n"
            "  workflow_dispatch:\n"
            "permissions: {}\n"
            "concurrency:\n"
            "  group: self-check-${{ github.event.schedule || 'manual' }}\n"
            "  cancel-in-progress: %s\n"
            "jobs:\n"
            "  check:\n"
            "    if: github.event.schedule == '9,24,39,54 * * * *' || github.event_name == 'workflow_dispatch'\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    concurrency:\n"
            "      group: status-writers-main\n"
            "      cancel-in-progress: false\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  keepalive:\n"
            "    if: %s\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    concurrency:\n"
            "      group: %s\n"
            "      cancel-in-progress: false\n"
            "    steps:\n"
            "      - run: echo ok\n" % (cancel, keepalive_if, keepalive_group)
        )

    def test_self_check_cancel_in_progress_true_fails_p64(self):
        self.write(".github/workflows/self-check.yml", self.self_check_text(cancel="true"))
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, _line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/self-check.yml")
        self.assertEqual(rule, "P64")
        self.assertIn("cancel-in-progress", message)
        self.assertIn("K-83", message)

    def test_self_check_shared_job_group_on_dispatch_fails_p64(self):
        self.write(
            ".github/workflows/self-check.yml",
            self.self_check_text(
                keepalive_if="github.event.schedule == '7 4 1 * *' || github.event_name == 'workflow_dispatch'"
            ),
        )
        findings = self.findings()
        self.assertTrue(any(item[2] == "P64" for item in findings), findings)
        self.assertTrue(
            any("workflow_dispatch" in item[3] for item in findings), findings
        )
        self.assertTrue(any("K-83" in item[3] for item in findings), findings)

    def test_self_check_clean_concurrency_passes_p64(self):
        self.write(".github/workflows/self-check.yml", self.self_check_text())
        self.assertEqual(self.findings(), [])

    def test_cli_exits_one_and_names_file_line_job(self):
        self.write_fixture("duplicate_command_bad.yml")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = shape.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 1)
        output = out.getvalue()
        self.assertIn("KingVacua/Fixture/.github/workflows/ci.yml:19: P55", output)
        self.assertIn("job 'checks'", output)
        self.assertIn("scripts/build_preview.py", output)
        self.assertIn("K-71", output)
        self.assertIn("1 findings", output)

    def test_cli_clean_exits_zero(self):
        self.write_fixture("duplicate_command_good.yml")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = shape.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 0)
        self.assertIn("0 findings", out.getvalue())

    def test_cli_scans_contract_clones(self):
        root = os.path.join(self.tmp, "canonical")
        os.makedirs(os.path.join(root, ".github", "workflows"))
        with open(
            os.path.join(root, ".github", "workflows", "ci.yml"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                "on: [push, pull_request]\npermissions: {contents: read}\n"
                "concurrency: {group: gc, cancel-in-progress: false}\njobs:\n  t:\n"
                "    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n"
                "      - run: python3 scripts/ok.py\n"
            )
        os.makedirs(os.path.join(root, "app"), exist_ok=True)
        with open(os.path.join(root, "app", "main.py"), "w", encoding="utf-8") as handle:
            handle.write("print('ok')\n")
        clones = os.path.join(self.tmp, "clones")
        bad = os.path.join(clones, "Bad", ".github", "workflows")
        os.makedirs(bad)
        shutil.copyfile(
            os.path.join(FIXTURES, "duplicate_command_bad.yml"),
            os.path.join(bad, "ci.yml"),
        )
        contract = os.path.join(self.tmp, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {"KingVacua/Root": {}, "KingVacua/Bad": {}}}, handle)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = shape.main(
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
        self.assertIn("P55", out.getvalue())
        self.assertIn("1 findings", out.getvalue())


if __name__ == "__main__":
    unittest.main()
