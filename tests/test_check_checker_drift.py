"""Tests for scripts/check_checker_drift.py (rule P21)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_checker_drift as drift  # noqa: E402

CANONICAL = "#!/usr/bin/env python3\nprint('checker')\n"


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        self.canonical = os.path.join(self.tmp, "canonical.py")
        self.write(self.canonical, CANONICAL)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def copy(self, text):
        return self.write(os.path.join(self.repo, "scripts", "check_workflows.py"), text)

    def test_accepts_an_identical_copy(self):
        self.copy(CANONICAL)
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_copy_that_drifted(self):
        self.copy("#!/usr/bin/env python3\nprint('older')\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/scripts/check_workflows.py:2: P21 ", found[0])
        self.assertIn("differs from the canonical copy", found[0])

    def test_flags_a_trailing_blank_line(self):
        self.copy(CANONICAL + "\n")
        found = drift.check(self.repo, self.canonical, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn(":3: P21 ", found[0])

    def test_accepts_a_repo_without_the_copy(self):
        self.assertEqual(drift.check(self.repo, self.canonical, "o/r"), [])

    def test_flags_a_missing_copy_when_it_is_required(self):
        found = drift.check(self.repo, self.canonical, "o/r", required=True)
        self.assertEqual(len(found), 1)
        self.assertIn("o/r/scripts/check_workflows.py:1: P21 ", found[0])
        self.assertIn("is missing", found[0])

    def test_flags_a_missing_canonical_even_without_a_copy(self):
        missing = os.path.join(self.tmp, "nope.py")
        found = drift.check(self.repo, missing, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("does not exist", found[0])

    def test_flags_a_canonical_copy_that_cannot_be_read(self):
        folder = os.path.join(self.tmp, "folder")
        os.makedirs(folder)
        self.copy(CANONICAL)
        found = drift.check(self.repo, folder, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot be read", found[0])
        self.assertIn("Drift cannot be checked", found[0])

    def test_flags_a_missing_canonical_argument(self):
        self.copy(CANONICAL)
        found = drift.check(self.repo, "", "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("no canonical copy was given", found[0])

    def test_script_exit_codes(self):
        script = os.path.join(ROOT, "scripts", "check_checker_drift.py")
        self.copy(CANONICAL)
        ok = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0)
        self.assertIn("0 findings", ok.stdout)
        self.copy("#!/usr/bin/env python3\nprint('drift')\n")
        bad = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", self.canonical, "--repo-name", "o/r"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn(": P21 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_script_fails_when_a_required_copy_is_missing(self):
        script = os.path.join(ROOT, "scripts", "check_checker_drift.py")
        missing = subprocess.run(
            [
                sys.executable,
                script,
                self.repo,
                "--canonical",
                self.canonical,
                "--repo-name",
                "o/r",
                "--required",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(missing.returncode, 1)
        self.assertIn("is missing", missing.stdout)
        self.assertIn("1 findings", missing.stdout)

    def test_script_fails_on_a_wrong_canonical_path(self):
        script = os.path.join(ROOT, "scripts", "check_checker_drift.py")
        self.copy(CANONICAL)
        wrong = subprocess.run(
            [sys.executable, script, self.repo, "--canonical", os.path.join(self.tmp, "gone.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("does not exist", wrong.stdout)
        self.assertIn("1 findings", wrong.stdout)


if __name__ == "__main__":
    unittest.main()
