"""Tests for rule P56: temporary apply/import workflow names need a reason."""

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
FIXTURES = os.path.join(HERE, "fixtures", "workflow_names")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_workflow_names as names  # noqa: E402


class WorkflowNamesTest(unittest.TestCase):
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

    def write_fixture(self, fixture, workflow_name):
        source = os.path.join(FIXTURES, fixture)
        target = os.path.join(self.repo, ".github", "workflows", workflow_name)
        shutil.copyfile(source, target)
        return target

    def write_allowlist(self, lines):
        return self.write(".github/workflow-name-allowlist.txt", "\n".join(lines) + "\n")

    def findings(self):
        return names.check_findings(self.repo, "KingVacua/Fixture")

    def test_prefix_file_fails_p56_and_names_file_and_reason(self):
        self.write_fixture("temp_apply.yml", "apply-hotfix.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/apply-hotfix.yml")
        self.assertEqual(line, 1)
        self.assertEqual(rule, "P56")
        self.assertIn("apply-", message)
        self.assertIn(".github/workflow-name-allowlist.txt", message)
        self.assertIn("docs/WORKFLOW-INVENTORY.md", message)
        self.assertIn("K-72", message)
        self.assertTrue(names.check(self.repo, "KingVacua/Fixture"))

    def test_all_forbidden_prefixes_fail_p56(self):
        cases = (
            ("temp_apply.yml", "apply-hotfix.yml", "apply-"),
            ("temp_dunder_apply.yml", "__apply-bundle.yml", "__apply-"),
            ("temp_import.yml", "import-branch.yml", "import-"),
            ("temp_red_runs_import.yml", "__red_runs_import.yml", "__red_runs_import"),
        )
        for fixture, workflow_name, expected_prefix in cases:
            with self.subTest(workflow_name=workflow_name):
                target = self.write_fixture(fixture, workflow_name)
                findings = self.findings()
                self.assertEqual(len(findings), 1)
                label, line, rule, message = findings[0]
                self.assertEqual(label, "KingVacua/Fixture/.github/workflows/" + workflow_name)
                self.assertEqual(line, 1)
                self.assertEqual(rule, "P56")
                self.assertIn(expected_prefix, message)
                os.remove(target)

    def test_live_workflow_name_passes(self):
        self.write_fixture("live.yml", "ci.yml")
        self.assertEqual(self.findings(), [])

    def test_allowlisted_workflow_with_reason_passes(self):
        self.write_fixture("temp_apply.yml", "apply-hotfix.yml")
        self.write_allowlist(
            [
                "# P56 allowlist",
                ".github/workflows/apply-hotfix.yml | live hotfix workflow that must keep the name",
            ]
        )
        self.assertEqual(self.findings(), [])

    def test_allowlist_without_reason_fails_p56(self):
        self.write_fixture("temp_apply.yml", "apply-hotfix.yml")
        self.write_allowlist([".github/workflows/apply-hotfix.yml |"])
        findings = self.findings()
        self.assertTrue(findings)
        self.assertTrue(
            any(
                item[0] == "KingVacua/Fixture/.github/workflow-name-allowlist.txt"
                and item[2] == "P56"
                and "one-line reason" in item[3]
                for item in findings
            )
        )

    def test_stale_allowlist_entry_fails_p56(self):
        self.write_fixture("live.yml", "ci.yml")
        self.write_allowlist([".github/workflows/apply-gone.yml | no longer present"])
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflow-name-allowlist.txt")
        self.assertEqual(rule, "P56")
        self.assertIn("matches no workflow file", message)
        self.assertIn("stale", message)

    def test_unneeded_allowlist_entry_fails_p56(self):
        self.write_fixture("live.yml", "ci.yml")
        self.write_allowlist([".github/workflows/ci.yml | normal live workflow"])
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("not needed", findings[0][3])
        self.assertIn("apply/import prefix", findings[0][3])

    def test_cli_output_and_exit_codes(self):
        self.write_fixture("temp_apply.yml", "apply-hotfix.yml")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = names.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 1)
        output = out.getvalue()
        self.assertIn("KingVacua/Fixture/.github/workflows/apply-hotfix.yml:1: P56", output)
        self.assertIn("K-72", output)
        self.assertIn("1 findings", output)
        self.write_allowlist([".github/workflows/apply-hotfix.yml | live helper with reason"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = names.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 0)
        self.assertIn("0 findings", out.getvalue())

    def test_check_all_runs_p56(self):
        self.write_fixture("temp_apply.yml", "apply-hotfix.yml")
        findings = check_all.check_repo(
            self.repo,
            "KingVacua/Fixture",
            include_state=False,
            include_freshness=False,
            skip_rules=("p25", "p26"),
        )
        self.assertIn("P56", [item[2] for item in findings])

    def test_cli_scans_contract_clones(self):
        self.write_fixture("live.yml", "ci.yml")
        clones = os.path.join(self.tmp, "clones")
        bad = os.path.join(clones, "Bad", ".github", "workflows")
        os.makedirs(bad)
        shutil.copyfile(
            os.path.join(FIXTURES, "temp_import.yml"),
            os.path.join(bad, "import-branch.yml"),
        )
        contract = os.path.join(self.tmp, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {"KingVacua/Root": {}, "KingVacua/Bad": {}}}, handle)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = names.main(
                [
                    self.repo,
                    "--repo-name",
                    "KingVacua/Root",
                    "--clones",
                    clones,
                    "--contract",
                    contract,
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("KingVacua/Bad/.github/workflows/import-branch.yml", out.getvalue())
        self.assertIn("P56", out.getvalue())
        self.assertIn("1 findings", out.getvalue())


if __name__ == "__main__":
    unittest.main()
