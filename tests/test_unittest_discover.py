"""Tests for rule P52: unittest discover test directories must be importable."""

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
FIXTURES = os.path.join(HERE, "fixtures", "unittest_discover")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_unittest_discover as ud  # noqa: E402


class UnittestDiscoverTest(unittest.TestCase):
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
        return ud.check_findings(self.repo, "KingVacua/Fixture")

    def test_discover_missing_init_with_top_level_fails_k58(self):
        self.write_fixture("discover_missing_init.yml")
        self.write("tests/test_a.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/ci.yml")
        self.assertGreater(line, 1)
        self.assertEqual(rule, "P52")
        self.assertIn("tests/__init__.py", message)
        self.assertIn("Start directory", message.replace("start directory", "Start directory"))
        self.assertIn("K-58", message)
        self.assertTrue(ud.check(self.repo, "KingVacua/Fixture"))

    def test_discover_with_init_passes(self):
        self.write_fixture("discover_with_init.yml")
        self.write("tests/__init__.py")
        self.write("tests/test_a.py", "import unittest\n")
        self.assertEqual(self.findings(), [])

    def test_default_discover_uses_tests_directory(self):
        self.write_fixture("discover_default_tests.yml")
        self.write("tests/test_a.py", "import unittest\n")
        self.assertEqual(self.findings(), [])

    def test_default_discover_finds_nested_missing_init(self):
        self.write_fixture("discover_default_tests.yml")
        self.write("tests/sub/test_b.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("tests/sub/__init__.py", findings[0][3])
        self.assertIn("K-58", findings[0][3])

    def test_top_level_discover_finds_nested_missing_init(self):
        self.write_fixture("discover_with_init.yml")
        self.write("tests/__init__.py")
        self.write("tests/sub/test_b.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("tests/sub/__init__.py", findings[0][3])

    def test_nested_discover_finds_nested_missing_init(self):
        self.write_fixture("discover_nested_missing_init.yml")
        self.write("tests/test_a.py", "import unittest\n")
        self.write("tests/sub/test_b.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("tests/sub/__init__.py", findings[0][3])

    def test_nested_project_with_own_pyproject_passes(self):
        self.write_fixture("discover_nested_missing_init.yml")
        self.write("tests/test_a.py", "import unittest\n")
        self.write("tests/system_hygiene/pyproject.toml", "[project]\nname = 'hygiene'\n")
        self.write("tests/system_hygiene/tests/test_unit.py", "import unittest\n")
        self.assertEqual(self.findings(), [])

    def test_pytest_only_repository_passes(self):
        self.write_fixture("pytest_only.yml")
        self.write("tests/test_a.py", "def test_ok():\n    assert True\n")
        self.assertEqual(self.findings(), [])

    def test_directory_with_no_test_files_passes(self):
        self.write_fixture("discover_missing_init.yml")
        self.write("tests/README.md", "no tests yet\n")
        self.assertEqual(self.findings(), [])

    def test_missing_tests_directory_passes(self):
        self.write_fixture("discover_default_tests.yml")
        self.assertEqual(self.findings(), [])

    def test_working_directory_is_resolved(self):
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
            "      - name: Run tests\n"
            "        working-directory: pkg\n"
            "        run: python3 -m unittest discover -s tests -t . -v\n",
        )
        self.write("pkg/tests/test_a.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("pkg/tests/__init__.py", findings[0][3])

    def test_cd_before_discover_is_resolved(self):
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
            "      - name: Run tests\n"
            "        run: |\n"
            "          cd pkg\n"
            "          python -m unittest discover -s tests -t . -v\n",
        )
        self.write("pkg/tests/test_a.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("pkg/tests/__init__.py", findings[0][3])

    def test_coverage_wrapper_is_checked(self):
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
            "      - name: Run tests\n"
            "        run: python -m coverage run -m unittest discover -s tests -t .\n",
        )
        self.write("tests/test_a.py", "import unittest\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("tests/__init__.py", findings[0][3])

    def test_dynamic_start_directory_is_skipped(self):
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
            "      - name: Run tests\n"
            "        run: python3 -m unittest discover -s ${{ matrix.dir }} -t .\n",
        )
        self.write("tests/test_a.py", "import unittest\n")
        self.assertEqual(self.findings(), [])

    def test_check_all_runs_p52(self):
        self.write_fixture("discover_missing_init.yml")
        self.write("tests/test_a.py", "import unittest\n")
        findings = check_all.check_repo(
            self.repo, "KingVacua/Fixture", include_state=False, include_freshness=False
        )
        self.assertIn("P52", [finding[2] for finding in findings])

    def test_cli_exits_one_and_names_repo_workflow_missing_init(self):
        self.write_fixture("discover_missing_init.yml")
        self.write("tests/test_a.py", "import unittest\n")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ud.main([self.repo, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(code, 1)
        output = out.getvalue()
        self.assertIn("KingVacua/Fixture/.github/workflows/ci.yml", output)
        self.assertIn("P52", output)
        self.assertIn("tests/__init__.py", output)
        self.assertIn("K-58", output)
        self.assertIn("1 findings", output)

    def test_cli_scans_contract_clones(self):
        root = os.path.join(self.tmp, "canonical")
        os.makedirs(os.path.join(root, ".github", "workflows"))
        with open(
            os.path.join(root, ".github", "workflows", "ci.yml"), "w", encoding="utf-8"
        ) as handle:
            handle.write("on: [push]\npermissions: {contents: read}\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest -q\n")
        clones = os.path.join(self.tmp, "clones")
        bad = os.path.join(clones, "Bad", ".github", "workflows")
        os.makedirs(bad)
        shutil.copyfile(
            os.path.join(FIXTURES, "discover_missing_init.yml"),
            os.path.join(bad, "ci.yml"),
        )
        os.makedirs(os.path.join(clones, "Bad", "tests"))
        with open(
            os.path.join(clones, "Bad", "tests", "test_a.py"), "w", encoding="utf-8"
        ) as handle:
            handle.write("import unittest\n")
        contract = os.path.join(self.tmp, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {"KingVacua/Root": {}, "KingVacua/Bad": {}}}, handle)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ud.main(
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
        self.assertIn("1 findings", out.getvalue())


if __name__ == "__main__":
    unittest.main()
