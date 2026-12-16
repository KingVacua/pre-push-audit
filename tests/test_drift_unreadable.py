#!/usr/bin/env python3
"""P10 and P21: an unreadable repo copy is a finding, not a clean run."""

import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import check_checker_drift  # noqa: E402
import check_hook_drift  # noqa: E402


class UnreadableCopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.canonical = os.path.join(self.tmp.name, "canonical")
        with open(self.canonical, "w", encoding="utf-8") as handle:
            handle.write("original\n")

    def check_unreadable(self, module, rel):
        root = os.path.join(self.tmp.name, "repo")
        target = os.path.join(root, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("original\n")
        real_open = open

        def opener(path, mode="r", *args, **kwargs):
            if path == target:
                raise PermissionError(13, "Permission denied")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=opener):
            return module.check(root, self.canonical, "o/r")

    def test_p21_unreadable_copy_is_a_finding(self):
        found = self.check_unreadable(
            check_checker_drift, os.path.join("scripts", "check_workflows.py")
        )
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/scripts/check_workflows.py:1: P21 ", found[0])
        self.assertIn("cannot be read", found[0])

    def test_p10_unreadable_copy_is_a_finding(self):
        found = self.check_unreadable(
            check_hook_drift, os.path.join("hooks", "pre-push-audit.sh")
        )
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/hooks/pre-push-audit.sh:1: P10 ", found[0])
        self.assertIn("cannot be read", found[0])


if __name__ == "__main__":
    unittest.main()
