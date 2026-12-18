"""Tests for rule P51: Dependabot GitHub Actions config needs a manifest."""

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
FIXTURES = os.path.join(HERE, "fixtures", "dependabot_manifest")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_dependabot_manifest as dm  # noqa: E402


class DependabotManifestTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = temp.name
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github"))

    def write_fixture(self, name, rel):
        source = os.path.join(FIXTURES, name)
        target = os.path.join(self.repo, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def findings(self):
        return dm.check_findings(self.repo, "KingVacua/Fixture")

    def test_github_actions_without_manifest_fails_k60(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/dependabot.yml")
        self.assertGreater(line, 1)
        self.assertEqual(rule, "P51")
        self.assertIn("github-actions", message)
        self.assertIn("dependency_file_not_found", message)
        self.assertIn("action.yml", message)
        self.assertIn("K-60", message)
        self.assertTrue(dm.check(self.repo, "KingVacua/Fixture"))

    def test_github_actions_with_workflow_yml_passes(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        self.write_fixture("workflow.yml", ".github/workflows/ci.yml")
        self.assertEqual(self.findings(), [])

    def test_github_actions_with_workflow_yaml_passes(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        self.write_fixture("workflow.yml", ".github/workflows/ci.yaml")
        self.assertEqual(self.findings(), [])

    def test_github_actions_with_root_action_yml_passes(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        self.write_fixture("action.yml", "action.yml")
        self.assertEqual(self.findings(), [])

    def test_github_actions_with_root_action_yaml_passes(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        self.write_fixture("action.yml", "action.yaml")
        self.assertEqual(self.findings(), [])

    def test_no_dependabot_config_passes(self):
        self.assertEqual(self.findings(), [])

    def test_dependabot_without_github_actions_passes(self):
        self.write_fixture("dependabot-pip.yml", ".github/dependabot.yml")
        self.assertEqual(self.findings(), [])

    def test_mixed_dependabot_with_github_actions_fails_without_manifest(self):
        self.write_fixture("dependabot-mixed.yml", ".github/dependabot.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][2], "P51")
        self.assertIn("K-60", findings[0][3])

    def test_dependabot_yaml_extension_is_checked(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yaml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][0], "KingVacua/Fixture/.github/dependabot.yaml")

    def test_nested_workflow_does_not_count_as_a_manifest(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        self.write_fixture("workflow.yml", ".github/workflows/nested/ci.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)

    def test_check_all_runs_p51(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        findings = check_all.check_repo(
            self.repo, "KingVacua/Fixture", include_state=False, include_freshness=False
        )
        self.assertIn("P51", [finding[2] for finding in findings])

    def test_cli_exits_one_and_names_repo_and_file(self):
        self.write_fixture("dependabot-github-actions.yml", ".github/dependabot.yml")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dm.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 1)
        self.assertIn("KingVacua/Fixture/.github/dependabot.yml", out.getvalue())
        self.assertIn("P51", out.getvalue())
        self.assertIn("K-60", out.getvalue())
        self.assertIn("1 findings", out.getvalue())

    def test_cli_scans_contract_clones(self):
        root = os.path.join(self.tmp, "canonical")
        os.makedirs(os.path.join(root, ".github", "workflows"))
        with open(os.path.join(root, ".github", "workflows", "ci.yml"), "w", encoding="utf-8") as handle:
            handle.write("on: [push]\npermissions: {contents: read}\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n")
        clones = os.path.join(self.tmp, "clones")
        bad = os.path.join(clones, "Bad", ".github")
        os.makedirs(bad)
        shutil.copyfile(
            os.path.join(FIXTURES, "dependabot-github-actions.yml"),
            os.path.join(bad, "dependabot.yml"),
        )
        contract = os.path.join(self.tmp, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {"KingVacua/Root": {}, "KingVacua/Bad": {}}}, handle)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dm.main(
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
        self.assertIn("KingVacua/Bad/.github/dependabot.yml", out.getvalue())
        self.assertIn("P51", out.getvalue())
        self.assertIn("K-60", out.getvalue())


if __name__ == "__main__":
    unittest.main()
