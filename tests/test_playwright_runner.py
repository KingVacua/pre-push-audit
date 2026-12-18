"""Tests for rule P50: Playwright browser installs need a pinned supported runner."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "playwright_runner")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_playwright_runner as pr  # noqa: E402


class PlaywrightRunnerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = temp.name
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))

    def write_fixture(self, name, dest="ci.yml"):
        source = os.path.join(FIXTURES, name)
        target = os.path.join(self.repo, ".github", "workflows", dest)
        shutil.copyfile(source, target)
        return target

    def write(self, rel, text):
        path = os.path.join(self.repo, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent(text).lstrip("\n"))
        return path

    def findings(self):
        return pr.check_findings(self.repo, "KingVacua/Fixture")

    def test_real_bad_playwright_workflow_on_ubuntu_latest_fails_k46(self):
        self.write_fixture("bad-ubuntu-latest.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/ci.yml")
        self.assertGreater(line, 1)
        self.assertEqual(rule, "P50")
        self.assertIn("timeline-smoke", message)
        self.assertIn("ubuntu-latest", message)
        self.assertIn("1.56.0", message)
        self.assertIn("1.61.0", message)
        self.assertIn("ubuntu-24.04", message)
        self.assertIn("K-46", message)
        self.assertTrue(pr.check(self.repo, "KingVacua/Fixture"))

    def test_pinned_ubuntu_24_04_passes(self):
        self.write_fixture("pinned-ubuntu-24-04.yml")
        self.assertEqual(self.findings(), [])

    def test_npx_install_and_install_deps_fail(self):
        for name in ("npx-ubuntu-latest.yml", "install-deps-ubuntu-latest.yml"):
            with self.subTest(name):
                self.write_fixture(name)
                findings = self.findings()
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0][2], "P50")
                self.assertIn("K-46", findings[0][3])

    def test_new_playwright_on_ubuntu_latest_passes(self):
        self.write_fixture("new-playwright-ubuntu-latest.yml")
        self.assertEqual(self.findings(), [])

    def test_non_playwright_job_on_ubuntu_latest_passes(self):
        self.write_fixture("test-only-ubuntu-latest.yml")
        self.assertEqual(self.findings(), [])

    def test_playwright_action_on_ubuntu_latest_fails(self):
        self.write_fixture("action-ubuntu-latest.yml")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][2], "P50")

    def test_repo_package_version_controls_support(self):
        self.write_fixture("npx-ubuntu-latest.yml")
        self.write(
            "package.json",
            '{"devDependencies": {"@playwright/test": "^1.61.0"}}\n',
        )
        self.assertEqual(self.findings(), [])
        self.write(
            "package.json",
            '{"devDependencies": {"@playwright/test": "1.60.0"}}\n',
        )
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("1.60.0", findings[0][3])

    def test_requirements_version_controls_support(self):
        self.write_fixture("npx-ubuntu-latest.yml")
        self.write("requirements.txt", "playwright==1.56.0\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("1.56.0", findings[0][3])
        self.write("requirements.txt", "playwright==1.61.0\n")
        self.assertEqual(self.findings(), [])

    def test_matrix_expression_with_latest_fails_and_pinned_passes(self):
        workflow = """\
        # Purpose: Matrix runner fixture.
        # State: live
        on: [push]
        permissions:
          contents: read
        jobs:
          browser:
            runs-on: ${{ matrix.os }}
            strategy:
              matrix:
                os: [%s]
            timeout-minutes: 5
            steps:
              - run: npx playwright install --with-deps chromium
        """
        self.write(".github/workflows/ci.yml", workflow % "ubuntu-latest")
        self.assertEqual(len(self.findings()), 1)
        self.write(".github/workflows/ci.yml", workflow % "ubuntu-24.04")
        self.assertEqual(self.findings(), [])

    def test_check_all_runs_p50(self):
        self.write_fixture("bad-ubuntu-latest.yml")
        findings = check_all.check_repo(
            self.repo, "KingVacua/Fixture", include_state=False, include_freshness=False
        )
        self.assertIn("P50", [finding[2] for finding in findings])

    def test_cli_scans_contract_clones(self):
        root = os.path.join(self.tmp, "canonical")
        os.makedirs(os.path.join(root, ".github", "workflows"))
        with open(os.path.join(root, ".github", "workflows", "ci.yml"), "w", encoding="utf-8") as handle:
            handle.write("on: [push]\npermissions: {contents: read}\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n")
        clones = os.path.join(self.tmp, "clones")
        bad = os.path.join(clones, "Bad", ".github", "workflows")
        os.makedirs(bad)
        shutil.copyfile(
            os.path.join(FIXTURES, "bad-ubuntu-latest.yml"),
            os.path.join(bad, "ci.yml"),
        )
        contract = os.path.join(self.tmp, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {"KingVacua/Root": {}, "KingVacua/Bad": {}}}, handle)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pr.main(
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
        self.assertIn("P50", out.getvalue())
        self.assertIn("K-46", out.getvalue())


if __name__ == "__main__":
    unittest.main()
