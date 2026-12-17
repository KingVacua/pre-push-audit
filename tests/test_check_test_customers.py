"""Tests for the K-20 live customer folder guard (rule P28)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_test_customers as ctc  # noqa: E402

BAD_ROOT = (
    "import os\n"
    "ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
    "def test_reads_live():\n"
    "    path = os.path.join(ROOT, %r)\n"
    "    assert path\n"
) % ("customers",)

BAD_REAL = (
    "import os\n"
    "ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
    "def test_reads_real():\n"
    "    path = os.path.join(ROOT, %r, %r)\n"
    "    assert path\n"
) % ("customers", "KingVacua-pre-push-audit")

BAD_LISTDIR = (
    "import os\n"
    "def test_lists_live():\n"
    "    os.listdir(%r)\n"
) % ("customers",)

BAD_STRING = (
    "def test_reads_string():\n"
    "    path = %r\n"
    "    assert path\n"
) % ("%s/%s" % ("customers", "KingVacua-pre-push-audit"),)

BAD_TRAVERSAL = (
    "def test_traversal():\n"
    "    path = %r\n"
    "    assert path\n"
) % ("%s/%s/%s/%s" % ("customers", "EXAMPLE-owner-repo", "..", "KingVacua-pre-push-audit"),)

BAD_GETCWD = (
    "import os\n"
    "def test_cwd():\n"
    "    path = os.path.join(os.getcwd(), %r)\n"
    "    assert path\n"
) % ("customers",)

BAD_LOAD = (
    "import customer_status\n"
    "def test_loads_live():\n"
    "    customer_status.load_customers()\n"
)

BAD_ECO_MAIN = (
    "import ecosystem_report as eco\n"
    "def test_report():\n"
    "    eco.main([%r])\n"
) % ("--contract",)

BAD_BUILD = (
    "import ecosystem_report as eco\n"
    "def test_build():\n"
    "    eco.build_report({}, None, None)\n"
)

GOOD_TEMP = (
    "import os\n"
    "def test_temp(tmp_path):\n"
    "    customers = os.path.join(tmp_path, %r)\n"
    "    os.makedirs(customers)\n"
) % ("customers",)

GOOD_EXAMPLE = (
    "import os\n"
    "ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
    "def test_example():\n"
    "    path = os.path.join(ROOT, %r, %r)\n"
    "    assert path\n"
) % ("customers", "EXAMPLE-owner-repo")

GOOD_EXAMPLE_STRING = (
    "def test_example_string():\n"
    "    path = %r\n"
    "    assert path\n"
) % ("%s/%s" % ("customers", "EXAMPLE-owner-repo"),)

GOOD_ECO_MAIN = (
    "import ecosystem_report as eco\n"
    "def test_report(tmp_path):\n"
    "    args = [%r, %r, str(tmp_path)]\n"
    "    eco.main(args)\n"
) % ("--customers-dir", "--contract")

GOOD_LOAD = (
    "import os\n"
    "import customer_status\n"
    "def test_load(tmp_path):\n"
    "    customers = os.path.join(tmp_path, %r)\n"
    "    customer_status.load_customers(customers)\n"
) % ("customers",)

GOOD_LISTDIR = (
    "import os\n"
    "def test_list(tmp_path):\n"
    "    customers = os.path.join(tmp_path, %r)\n"
    "    os.listdir(customers)\n"
) % ("customers",)


class CheckTestCustomersTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.tests = os.path.join(self.root, "tests")
        os.makedirs(self.tests)

    def write_test(self, text, name="test_bad.py"):
        path = os.path.join(self.tests, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def findings(self):
        return ctc.check_repo(self.root, "KingVacua/pre-push-audit")

    def assert_bad(self, text):
        self.write_test(text)
        findings = self.findings()
        self.assertTrue(findings, "expected a P28 finding")
        for label, line, rule, message in findings:
            self.assertEqual(rule, "P28")
            self.assertIn("tests/test_bad.py", label)
            self.assertGreaterEqual(line, 1)
            self.assertIn("K-20", message)
            self.assertIn("temp folder or fixture", message)
            self.assertIn("EXAMPLE-", message)
            self.assertIn("strict overdue checks", message)
        return findings

    def assert_good(self, text):
        self.write_test(text)
        self.assertEqual(self.findings(), [])

    def test_bad_test_reading_live_folder_fails(self):
        self.assert_bad(BAD_ROOT)

    def test_bad_test_reading_real_customer_folder_fails(self):
        self.assert_bad(BAD_REAL)

    def test_bad_test_listing_live_folder_fails(self):
        self.assert_bad(BAD_LISTDIR)

    def test_bad_test_reading_live_path_string_fails(self):
        self.assert_bad(BAD_STRING)

    def test_bad_test_traversing_out_of_example_folder_fails(self):
        self.assert_bad(BAD_TRAVERSAL)

    def test_bad_test_using_cwd_customers_folder_fails(self):
        self.assert_bad(BAD_GETCWD)

    def test_bad_test_loading_customers_without_temp_folder_fails(self):
        self.assert_bad(BAD_LOAD)

    def test_bad_test_calling_ecosystem_main_without_customers_dir_fails(self):
        self.assert_bad(BAD_ECO_MAIN)

    def test_bad_test_calling_build_report_without_customers_dir_fails(self):
        self.assert_bad(BAD_BUILD)

    def test_good_test_using_temp_folder_passes(self):
        self.assert_good(GOOD_TEMP)

    def test_good_test_copying_example_passes(self):
        self.assert_good(GOOD_EXAMPLE)

    def test_good_test_using_example_string_passes(self):
        self.assert_good(GOOD_EXAMPLE_STRING)

    def test_good_test_calling_ecosystem_main_with_temp_customers_dir_passes(self):
        self.assert_good(GOOD_ECO_MAIN)

    def test_good_test_loading_temp_customers_passes(self):
        self.assert_good(GOOD_LOAD)

    def test_good_test_listing_temp_customers_passes(self):
        self.assert_good(GOOD_LISTDIR)

    def test_cli_exit_codes_and_output(self):
        self.write_test(BAD_ROOT)
        script = os.path.join(SCRIPTS, "check_test_customers.py")
        bad = subprocess.run(
            [sys.executable, script, self.root, "--repo-name", "KingVacua/pre-push-audit"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P28 ", bad.stdout)
        self.assertIn("K-20", bad.stdout)
        self.assertIn("1 findings", bad.stdout)
        self.write_test(GOOD_TEMP)
        good = subprocess.run(
            [sys.executable, script, self.root, "--repo-name", "KingVacua/pre-push-audit"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertIn("0 findings", good.stdout)

    def test_check_all_includes_p28(self):
        self.write_test(BAD_ROOT)
        findings = check_all.check_repo(self.root, "KingVacua/pre-push-audit")
        self.assertTrue(any(finding[2] == "P28" for finding in findings))

    def test_shipped_repo_passes_p28(self):
        self.assertEqual(ctc.check_repo(ROOT, "KingVacua/pre-push-audit"), [])

    def test_workflow_runs_check_all(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_all.py", workflow)

    def test_readme_names_p28(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("| P28 |", readme)
        self.assertIn("check_test_customers.py", readme)


if __name__ == "__main__":
    unittest.main()
