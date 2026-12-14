"""Tests for scripts/check_hook_drift.py (rule P10)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_hook_drift as drift  # noqa: E402

CANONICAL = "#!/bin/sh\nset -e\necho pre-push\n"


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "hooks"))
        self.canonical = os.path.join(self.tmp, "canonical.sh")
        self.write(self.canonical, CANONICAL)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def hook(self, text):
        return self.write(os.path.join(self.repo, "hooks", "pre-push-audit.sh"), text)

    def test_accepts_an_identical_copy(self):
        self.hook(CANONICAL)
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_copy_that_drifted(self):
        self.hook("#!/bin/sh\nset -e\necho changed\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/hooks/pre-push-audit.sh:3: P10 ", found[0])
        self.assertIn("differs from the canonical copy", found[0])

    def test_flags_a_trailing_blank_line(self):
        self.hook(CANONICAL + "\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn(":4: P10 ", found[0])

    def test_accepts_a_repo_without_the_hook(self):
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_missing_canonical_even_without_a_hook(self):
        missing = os.path.join(self.tmp, "nope.sh")
        found = drift.check(self.repo, missing, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("does not exist", found[0])

    def test_flags_a_canonical_copy_that_is_missing(self):
        missing = os.path.join(self.tmp, "nope.sh")
        self.hook(CANONICAL)
        found = drift.check(self.repo, missing, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("%s:1: P10 " % missing, found[0])
        self.assertIn("does not exist", found[0])
        self.assertIn("Drift cannot be checked", found[0])

    def test_flags_a_canonical_copy_that_cannot_be_read(self):
        folder = os.path.join(self.tmp, "folder")
        os.makedirs(folder)
        self.hook(CANONICAL)
        found = drift.check(self.repo, folder, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot be read", found[0])
        self.assertIn("Drift cannot be checked", found[0])

    def test_flags_a_missing_canonical_argument(self):
        self.hook(CANONICAL)
        found = drift.check(self.repo, "", "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no canonical copy was given", found[0])

    def test_script_exit_codes(self):
        script = os.path.join(ROOT, "scripts", "check_hook_drift.py")
        self.hook(CANONICAL)
        ok = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0)
        self.assertIn("0 findings", ok.stdout)
        self.hook("#!/bin/sh\necho drift\n")
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P10 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_script_fails_on_a_wrong_canonical_path(self):
        script = os.path.join(ROOT, "scripts", "check_hook_drift.py")
        self.hook(CANONICAL)
        wrong = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", os.path.join(self.tmp, "gone.sh")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("does not exist", wrong.stdout)
        self.assertIn("1 findings", wrong.stdout)


if __name__ == "__main__":
    unittest.main()
