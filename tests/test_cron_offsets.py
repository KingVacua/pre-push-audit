"""Tests for rule P34: no minute or hour cron field uses a range with a step."""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import hardening_rules as hr  # noqa: E402

WORKFLOW = """name: test
on:
  schedule:
    - cron: '%s'
permissions: {contents: read}
concurrency:
  group: test
  cancel-in-progress: false
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo ok
"""


class CronOffsetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.workflows = os.path.join(self.tmp, ".github", "workflows")
        os.makedirs(self.workflows)
        with open(os.path.join(self.tmp, ".github", "keepalive.md"), "w", encoding="utf-8") as handle:
            handle.write("# Keepalive\n")

    def write_workflow(self, cron, name="cron.yml"):
        path = os.path.join(self.workflows, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(WORKFLOW % cron)

    def p34(self):
        return [f for f in hr.check_repo(self.tmp, "KingVacua/Orca") if f[2] == "P34"]

    def test_flags_offset_range_step_in_minute(self):
        self.write_workflow("9-54/15 * * * *")
        found = self.p34()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][2], "P34")
        self.assertIn("minute", found[0][3])
        self.assertIn("9-54/15", found[0][3])
        self.assertIn("K-15", found[0][3])

    def test_flags_range_step_in_hour(self):
        self.write_workflow("13 0-23/6 * * *")
        found = self.p34()
        self.assertEqual(len(found), 1)
        self.assertIn("hour", found[0][3])
        self.assertIn("0-23/6", found[0][3])

    def test_accepts_explicit_minute_list(self):
        self.write_workflow("9,24,39,54 * * * *")
        self.assertEqual(self.p34(), [])

    def test_accepts_wildcard_step(self):
        self.write_workflow("57 */6 * * *")
        self.assertEqual(self.p34(), [])

    def test_accepts_plain_range_without_step(self):
        self.write_workflow("13 0-23 * * *")
        self.assertEqual(self.p34(), [])

    def test_check_all_includes_p34(self):
        self.write_workflow("9-54/15 * * * *")
        rules = {finding[2] for finding in check_all.check_repo(self.tmp, "KingVacua/Orca")}
        self.assertIn("P34", rules)


if __name__ == "__main__":
    unittest.main()
