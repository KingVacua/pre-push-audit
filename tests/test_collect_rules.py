#!/usr/bin/env python3
"""Unit tests for scripts/collect_rules.py: rule P20."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import check_all  # noqa: E402
import collect_rules as cr  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
CLEAN = """
# Purpose: Test workflow.
# State: live
permissions: {contents: read}
concurrency:
  group: t-${{ github.ref }}
  cancel-in-progress: false
jobs:
  t:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@SHAHERE  # v4.2.2
        with:
          persist-credentials: false
      - run: echo ok
""".replace("SHAHERE", SHA)


class Repo:
    """A throwaway git repo with workflow and test files."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q", self.root], check=False, capture_output=True)

    def workflow(self, body, name="ci.yml"):
        text = textwrap.dedent(body).lstrip("\n")
        if not any(line.startswith("on:") for line in text.splitlines()):
            text = "on: [push, pull_request]\n" + text
        path = os.path.join(self.root, ".github", "workflows", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)

    def found(self, rule):
        return [f for f in cr.check_repo(self.root, "o/r") if f[2] == rule]

    def close(self):
        self.tmp.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)

    def count(self, rule):
        return len(self.repo.found(rule))


class P20Test(Base):
    def test_flags_a_class_that_neither_starts_with_test_nor_subclasses(self):
        self.repo.write(
            "tests/test_drift.py",
            "import unittest\n\n\nclass DriftTest:\n    def test_a(self):\n        self.assertTrue(True)\n",
        )
        findings = self.repo.found("P20")
        self.assertEqual(len(findings), 1)
        label, line, _rule, message = findings[0]
        self.assertEqual(label, "o/r/tests/test_drift.py")
        self.assertEqual(line, 4)
        self.assertIn("DriftTest", message)
        self.assertIn("1 test method", message)

    def test_accepts_a_name_that_starts_with_test(self):
        self.repo.write(
            "tests/test_ok.py",
            "class TestThing:\n    def test_a(self):\n        assert True\n",
        )
        self.assertEqual(self.count("P20"), 0)

    def test_accepts_a_testcase_subclass_and_an_imported_base(self):
        self.repo.write(
            "tests/test_ok.py",
            "import unittest\n\n\nclass DriftTest(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n"
            "\n\nclass P1Test(Base):\n    def test_b(self):\n        pass\n",
        )
        self.assertEqual(self.count("P20"), 0)

    def test_follows_a_base_class_in_the_same_file(self):
        self.repo.write(
            "tests/test_chain.py",
            "class Base(object):\n    pass\n\n\nclass Mid(Base):\n    pass\n\n\nclass DriftTest(Mid):\n"
            "    def test_a(self):\n        pass\n",
        )
        self.assertEqual(self.count("P20"), 1)

    def test_flags_a_test_name_that_pytest_skips_for_init(self):
        self.repo.write(
            "tests/test_init.py",
            "class TestThing:\n    def __init__(self):\n        self.x = 1\n\n    def test_a(self):\n"
            "        assert self.x == 1\n",
        )
        findings = self.repo.found("P20")
        self.assertEqual(len(findings), 1)
        self.assertIn("__init__", findings[0][3])

    def test_flags_a_test_function_in_a_file_the_runner_does_not_read(self):
        self.repo.write(
            "tests/helpers.py",
            "def test_thing():\n    assert True\n",
        )
        findings = self.repo.found("P20")
        self.assertEqual(len(findings), 1)
        self.assertIn("test_thing()", findings[0][3])
        self.assertIn("test_*.py", findings[0][3])

    def test_accepts_a_helper_class_and_a_plain_helper_file(self):
        self.repo.write(
            "tests/conftest.py",
            "class Helper:\n    def build(self):\n        return 1\n\n\ndef make():\n    return Helper()\n",
        )
        self.repo.write(
            "tests/test_use.py",
            "import unittest\n\n\nclass TestUse(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n",
        )
        self.assertEqual(self.count("P20"), 0)

    def test_ignores_an_installed_package(self):
        self.repo.write(
            ".venv/lib/python3.12/site-packages/pkg/tests/test_bad.py",
            "class DriftTest:\n    def test_a(self):\n        pass\n",
        )
        self.assertEqual(self.count("P20"), 0)

    def test_ignores_a_syntax_error_in_a_test_file(self):
        self.repo.write("tests/test_broken.py", "def broken(:\n")
        self.assertEqual(self.count("P20"), 0)

    def test_reports_every_hidden_class_in_one_file(self):
        self.repo.write(
            "tests/test_many.py",
            "class FirstTest:\n    def test_a(self):\n        pass\n\n\nclass SecondTest:\n"
            "    def test_b(self):\n        pass\n",
        )
        self.assertEqual(self.count("P20"), 2)


class AllRulesTest(Base):
    def test_check_all_reports_both_rule_sets(self):
        self.repo.workflow(
            """
            jobs:
              t:
                steps:
                  - uses: actions/checkout@v4
            """
        )
        rules = {f[2] for f in check_all.check_repo(self.repo.root, "o/r")}
        self.assertIn("P2", rules)
        self.assertIn("P11", rules)

    def test_check_all_reports_a_hidden_test(self):
        self.repo.workflow(CLEAN)
        rules = {f[2] for f in check_all.check_repo(self.repo.root, "o/r")}
        self.assertEqual(rules, set())
        self.repo.write("tests/test_x.py", "class DriftTest:\n    def test_a(self):\n        pass\n")
        rules = {f[2] for f in check_all.check_repo(self.repo.root, "o/r")}
        self.assertEqual(rules, {"P20"})


if __name__ == "__main__":
    unittest.main()
