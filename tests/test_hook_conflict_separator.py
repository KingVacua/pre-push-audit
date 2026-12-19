"""The pre-push hook must block a bare conflict separator, with or without CRLF."""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "pre-push-audit.sh")


class ConflictSeparatorTest(unittest.TestCase):
    def setUp(self):
        if not shutil.which("bash"):
            self.skipTest("bash is not available")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")

    def git(self, *args):
        result = subprocess.run(
            ["git", "-C", self.repo, *args], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def commit_bytes(self, name, content):
        path = os.path.join(self.repo, name)
        with open(path, "wb") as handle:
            handle.write(content)
        self.git("add", "--", name)
        self.git("commit", "-q", "-m", "add " + name)

    def test_bare_separator_blocks_push(self):
        self.commit_bytes("a.txt", b"=======\n")
        self.assert_blocked()

    def test_crlf_separator_blocks_push(self):
        self.commit_bytes("a.txt", b"=======\r\n")
        self.assert_blocked()

    def test_separator_with_trailing_space_blocks_push(self):
        self.commit_bytes("a.txt", b"=======   \n")
        self.assert_blocked()

    def assert_blocked(self):
        env = os.environ.copy()
        env["PRE_PUSH_AUDIT_SKIP_TESTS"] = "1"
        env["PRE_PUSH_AUDIT_SKIP_LINT"] = "1"
        env["PRE_PUSH_AUDIT_SKIP_GODOT"] = "1"
        result = subprocess.run(
            ["bash", HOOK, "--check"],
            cwd=self.repo,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("leftover conflict markers", result.stdout)


if __name__ == "__main__":
    unittest.main()
