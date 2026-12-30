"""Tests for rule P116: scheduled workflows keep workflow_dispatch (K-175)."""

import os
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import check_scheduled_dispatch as guard  # noqa: E402


class ScheduledDispatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, ".github", "workflows"))

    def write(self, name, text):
        path = os.path.join(self.root, ".github", "workflows", name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent(text).lstrip("\n"))
        return path

    def test_scheduled_workflow_without_dispatch_fails(self):
        self.write(
            "scheduled.yml",
            """
            name: scheduled
            on:
              schedule:
                - cron: '0 9 * * *'
            jobs:
              run:
                runs-on: ubuntu-latest
                timeout-minutes: 10
                steps:
                  - run: echo hi
            """,
        )
        findings = guard.check_findings(self.root, "o/r")
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "o/r/.github/workflows/scheduled.yml")
        self.assertEqual(line, 3)
        self.assertEqual(rule, "P116")
        self.assertIn("workflow_dispatch", message)
        self.assertIn("K-175", message)

    def test_scheduled_workflow_with_dispatch_passes(self):
        self.write(
            "scheduled.yml",
            """
            name: scheduled
            on:
              schedule:
                - cron: '0 9 * * *'
              workflow_dispatch:
            jobs:
              run:
                runs-on: ubuntu-latest
                timeout-minutes: 10
                steps:
                  - run: echo hi
            """,
        )
        self.assertEqual(guard.check_findings(self.root, "o/r"), [])

    def test_non_scheduled_workflow_passes(self):
        self.write(
            "push.yml",
            """
            name: push
            on: [push, pull_request]
            jobs:
              run:
                runs-on: ubuntu-latest
                timeout-minutes: 10
                steps:
                  - run: echo hi
            """,
        )
        self.assertEqual(guard.check_findings(self.root, "o/r"), [])

    def test_malformed_yaml_is_left_to_p43(self):
        self.write("bad.yml", "on: [schedule\njobs: not a map\n")
        self.assertEqual(guard.check_findings(self.root, "o/r"), [])


if __name__ == "__main__":
    unittest.main()
