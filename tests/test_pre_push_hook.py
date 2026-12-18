"""Tests for the failing-test lines printed by hooks/pre-push-audit.sh."""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "pre-push-audit.sh")


def run(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)


class HookFailureOutputTest(unittest.TestCase):
    def setUp(self):
        if not shutil.which("bash"):
            self.skipTest("bash is not available")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        run(["git", "init", "-q"], self.repo)
        run(["git", "config", "user.name", "Test"], self.repo)
        run(["git", "config", "user.email", "test@example.com"], self.repo)
        os.makedirs(os.path.join(self.repo, "tests"))
        shutil.copy2(HOOK, os.path.join(self.tmp, "hook.sh"))
        self.hook = os.path.join(self.tmp, "hook.sh")

    def commit(self, test_source):
        path = os.path.join(self.repo, "tests", "test_sample.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(test_source)
        run(["git", "add", "tests/test_sample.py"], self.repo)
        result = run(["git", "commit", "-q", "-m", "test"], self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_blocked_output_names_the_failing_test_and_reason(self):
        self.commit(
            "import unittest\n\n"
            "class TestSample(unittest.TestCase):\n"
            "    def test_failing_example(self):\n"
            "        self.assertEqual(1, 2, 'one is not two')\n"
        )
        result = run(["bash", self.hook, "--check"], self.repo)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("failing tests:", result.stdout)
        self.assertIn("test_failing_example", result.stdout)
        self.assertIn("AssertionError", result.stdout)
        self.assertIn("one is not two", result.stdout)
        self.assertIn("PUSH BLOCKED", result.stdout)

    def test_passing_test_still_allows_the_push(self):
        self.commit(
            "import unittest\n\n"
            "class TestSample(unittest.TestCase):\n"
            "    def test_passing_example(self):\n"
            "        self.assertEqual(2, 2)\n"
        )
        result = run(["bash", self.hook, "--check"], self.repo)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PUSH ALLOWED", result.stdout)
        self.assertNotIn("failing tests:", result.stdout)


if __name__ == "__main__":
    unittest.main()
