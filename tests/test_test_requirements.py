"""Tests for rule P106: pytest jobs must install requirements.txt first."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "test_requirements")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_test_requirements as ctr  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"
FIXTURE = "ci_pytest_without_requirements.yml"
GOOD_WORKFLOW = """\
name: CI
on: [push, pull_request]
permissions:
  contents: read
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: '3.12'
      - name: Install requirements
        run: python -m pip install -r requirements.txt
      - name: Run tests
        run: pytest -q
"""


class TestRequirementsP106Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name

    def write(self, rel, text, binary=False):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = "wb" if binary else "w"
        with open(path, mode) as handle:
            if binary:
                handle.write(text)
            else:
                handle.write(text)
        return path

    def write_fixture(self):
        target = os.path.join(self.root, ".github", "workflows", FIXTURE)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(FIXTURES, FIXTURE), target)
        return target

    def run_cli(self, repo_name=CANONICAL):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_test_requirements.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_fixture_with_pytest_and_no_requirements_install_fails_p106(self):
        self.write_fixture()
        findings = ctr.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P106")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/" + FIXTURE)
        self.assertGreater(line, 1)
        self.assertIn("pytest", message)
        self.assertIn("requirements.txt", message)
        self.assertIn("K-113", message)
        self.assertTrue(ctr.check(self.root, CANONICAL))

    def test_passing_workflow_with_requirements_install_passes_p106(self):
        self.write(".github/workflows/ci.yml", GOOD_WORKFLOW)
        self.assertEqual(ctr.check_findings(self.root, CANONICAL), [])

    def test_install_after_pytest_fails_p106(self):
        text = GOOD_WORKFLOW.replace(
            "      - name: Install requirements\n"
            "        run: python -m pip install -r requirements.txt\n"
            "      - name: Run tests\n"
            "        run: pytest -q\n",
            "      - name: Run tests\n"
            "        run: pytest -q\n"
            "      - name: Install requirements\n"
            "        run: python -m pip install -r requirements.txt\n",
        )
        self.write(".github/workflows/ci.yml", text)
        findings = ctr.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("requirements.txt", findings[0][3])

    def test_install_in_another_job_does_not_count_p106(self):
        text = GOOD_WORKFLOW.replace(
            "      - name: Install requirements\n"
            "        run: python -m pip install -r requirements.txt\n",
            "",
        ).replace(
            "jobs:\n  test:\n",
            "jobs:\n"
            "  setup:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: python -m pip install -r requirements.txt\n"
            "  test:\n",
        )
        self.write(".github/workflows/ci.yml", text)
        findings = ctr.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("job `test`", findings[0][3])

    def test_pytest_step_that_installs_in_the_same_step_fails_p106(self):
        text = GOOD_WORKFLOW.replace(
            "      - name: Install requirements\n"
            "        run: python -m pip install -r requirements.txt\n"
            "      - name: Run tests\n"
            "        run: pytest -q\n",
            "      - name: Run tests\n"
            "        run: |\n"
            "          python -m pip install -r requirements.txt\n"
            "          pytest -q\n",
        )
        self.write(".github/workflows/ci.yml", text)
        findings = ctr.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)

    def test_job_without_pytest_passes_p106(self):
        self.write(
            ".github/workflows/ci.yml",
            "name: CI\n"
            "on: [push]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  check:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: python -m unittest discover -s tests\n",
        )
        self.assertEqual(ctr.check_findings(self.root, CANONICAL), [])

    def test_unreadable_workflow_fails_loud_p106(self):
        self.write(".github/workflows/ci.yml", b"\xff\xfe broken bytes", binary=True)
        findings = ctr.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P106")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/ci.yml")
        self.assertEqual(line, 1)
        self.assertIn("cannot be checked", message)

    def test_malformed_workflow_fails_loud_p106(self):
        self.write(".github/workflows/ci.yml", "name: CI\non: [\n")
        findings = ctr.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("cannot be parsed", findings[0][3])
        self.assertIn("K-113", findings[0][3])

    def test_other_repository_is_skipped_p106(self):
        self.write_fixture()
        self.assertEqual(ctr.check_findings(self.root, "KingVacua/Orca"), [])

    def test_repository_workflows_pass_p106(self):
        self.assertEqual(ctr.check_findings(ROOT, CANONICAL), [])

    def test_cli_catches_bad_workflow_and_prints_zero_on_clean(self):
        self.write_fixture()
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P106 ", bad.stdout)
        self.assertIn("requirements.txt", bad.stdout)
        self.assertIn("K-113", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        os.remove(os.path.join(self.root, ".github", "workflows", FIXTURE))
        self.write(".github/workflows/ci.yml", GOOD_WORKFLOW)
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p106(self):
        self.assertIn(("P106", "check_test_requirements.py"), check_all.RULE_SCRIPTS)
        self.write_fixture()
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P106" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
