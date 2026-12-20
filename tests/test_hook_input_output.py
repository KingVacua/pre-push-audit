"""Input/output tests for hooks/pre-push-audit.sh.

These tests use only the Python standard library. They run the real hook in
small temporary Git repositories with hostile names, large output, invalid
UTF-8 bytes, and zero exits that print errors.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "pre-push-audit.sh"

class HookAdversarialTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="apollyon-hook-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.tmpdir = self.tmp / "tmp"
        self.tmpdir.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.fake_log = self.tmp / "fake.log"
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "TMPDIR": str(self.tmpdir),
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "FAKE_LOG": str(self.fake_log),
        }

    def binary(self, value) -> bytes:
        return value if isinstance(value, bytes) else os.fsencode(str(value))

    def git(self, cwd: Path, *args, check: bool = True):
        cmd = [b"git"] + [self.binary(arg) for arg in args]
        proc = subprocess.run(cmd, cwd=str(cwd), env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=30)
        if check and proc.returncode != 0:
            self.fail(f"git {' '.join(map(str, args))} failed:\n{proc.stdout!r}\n{proc.stderr!r}")
        return proc

    def init_repo(self, name: str = "repo") -> Path:
        repo = self.tmp / name
        repo.mkdir(parents=True, exist_ok=True)
        self.git(repo, "init", "-q", "-b", "main")
        return repo

    def write(self, path: Path, content: str | bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def fake_script(self, name: str, body: str) -> Path:
        path = self.write(self.bin / name, "#!/usr/bin/env bash\nset -u\n" + body + "\n")
        path.chmod(0o755)
        return path

    def commit(self, repo: Path, message: str = "commit") -> None:
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", message)

    def make_repo_with_remote(self, name: str = "work") -> Path:
        remote = self.tmp / f"{name}.git"
        self.git(self.tmp, "init", "-q", "--bare", str(remote))
        self.git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
        repo = self.init_repo(name)
        self.git(repo, "remote", "add", "origin", str(remote))
        self.write(repo / "base.txt", "base\n")
        self.commit(repo, "base")
        self.git(repo, "push", "-q", "-u", "origin", "main")
        return repo

    def run_hook(self, repo: Path, *args: str, stdin: bytes | None = None,
                 env: dict | None = None, timeout: float = 30):
        run_env = self.env.copy()
        if env:
            run_env.update({key: str(value) for key, value in env.items()})
        return subprocess.run(
            ["bash", str(HOOK), *args],
            cwd=str(repo),
            env=run_env,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )

    def assert_blocked(self, proc) -> str:
        self.assertEqual(proc.returncode, 1,
                         f"expected block\nstdout={proc.stdout!r}\nstderr={proc.stderr!r}")
        out = proc.stdout.decode("utf-8")
        self.assertIn("PUSH BLOCKED", out)
        return out

    def test_hostile_filenames_are_passed_intact_without_shell_use(self) -> None:
        repo = self.make_repo_with_remote("hostile")
        names = [
            "-rf.py",
            "a b.py",
            "$(touch PWNED).py",
            "semi;colon.py",
            "glob*.py",
            'quote"name.py',
            "back\\slash.py",
            "line\nbreak.py",
        ]
        for name in names:
            self.write(repo / name, "x = 1\n")
        self.commit(repo, "hostile names")
        self.fake_script(
            "ruff",
            'for a in "$@"; do printf "%s" "$a"; printf "\\0"; done >> "$FAKE_LOG"\n'
            'echo "ruff complaint"\n'
            'exit 1',
        )
        proc = self.run_hook(repo, "--check")
        self.assert_blocked(proc)
        self.assertNotIn("Traceback", proc.stdout.decode("utf-8") + proc.stderr.decode("utf-8"))
        self.assertFalse((repo / "PWNED").exists(), "a file name was executed as a command")
        raw = self.fake_log.read_bytes()
        args = raw.split(b"\0")
        if args and args[-1] == b"":
            args.pop()
        got = [self.binary(item).decode("utf-8") for item in args]
        expected = ["check"] + ["./" + name for name in names]
        self.assertEqual(sorted(got), sorted(expected))

    def test_very_large_test_output_is_bounded_and_plain(self) -> None:
        repo = self.init_repo("large")
        self.write(repo / "Makefile", "test:\n\t@true\n")
        self.commit(repo, "makefile")
        self.fake_script(
            "make",
            'python3 - <<\'PY\'\n'
            'import sys\n'
            'for i in range(5000):\n'
            '    print(f"FAILED tests/test_{i}.py::test_case - AssertionError")\n'
            'sys.stdout.write("A" * 2000000 + "\\n")\n'
            'sys.exit(1)\n'
            'PY',
        )
        start = time.monotonic()  # P58 allowed: generous liveness bound; run_hook has timeout=20
        proc = self.run_hook(repo, "--check", timeout=20)
        elapsed = time.monotonic() - start  # P58 allowed: generous liveness bound; run_hook has timeout=20
        out = self.assert_blocked(proc)
        self.assertLess(len(proc.stdout), 64 * 1024, f"hook printed {len(proc.stdout)} bytes")
        self.assertIn("FAILED tests/test_", out)
        self.assertLess(elapsed, 15)

    def test_very_large_single_line_output_is_bounded(self) -> None:
        repo = self.init_repo("large-line")
        self.write(repo / "Makefile", "test:\n\t@true\n")
        self.commit(repo, "makefile")
        self.fake_script(
            "make",
            'python3 - <<\'PY\'\n'
            'import sys\n'
            'sys.stdout.write("B" * 2000000 + "\\n")\n'
            'sys.exit(1)\n'
            'PY',
        )
        proc = self.run_hook(repo, "--check", timeout=20)
        out = self.assert_blocked(proc)
        self.assertLess(len(proc.stdout), 64 * 1024, f"hook printed {len(proc.stdout)} bytes")
        self.assertIn("[output truncated after 1048576 bytes]", out)
        self.assertIn("tests", out)

    def test_non_utf8_step_output_is_plain_and_valid_log(self) -> None:
        repo = self.init_repo("nonutf8")
        self.write(repo / "Makefile", "test:\n\t@true\n")
        self.commit(repo, "makefile")
        self.fake_script(
            "make",
            "printf 'FAIL: tests/test_bad.py - \\377\\376\\200 bad bytes\\n'\n"
            "printf 'AssertionError: \\377oops\\n'\n"
            "exit 1",
        )
        proc = self.run_hook(repo, "--check")
        out = self.assert_blocked(proc)
        self.assertNotIn("Traceback", out)
        self.assertIn("FAIL: tests/test_bad.py", out)
        self.assertNotIn("\ufffd", out)
        raw_file = proc.stdout + proc.stderr
        raw_file.decode("utf-8")
        log = (repo / ".git" / "pre-push-audit.log").read_bytes()
        log.decode("utf-8")
        entries = [json.loads(line) for line in log.decode("utf-8").splitlines() if line]
        self.assertEqual(entries[-1]["result"], "blocked")

    def test_non_utf8_bytes_in_ref_are_plain_and_log_is_valid(self) -> None:
        repo = self.init_repo("badref")
        self.write(repo / "a.txt", "base\n")
        self.commit(repo, "base")
        sha = self.git(repo, "rev-parse", "HEAD").stdout.strip().decode("ascii")
        stdin = b"refs/heads/bad\xffname " + sha.encode() + b" refs/heads/main " + b"f" * 40 + b"\n"
        proc = self.run_hook(
            repo,
            stdin=stdin,
            env={
                "PRE_PUSH_AUDIT_SKIP_CONFLICTS": "1",
                "PRE_PUSH_AUDIT_SKIP_CLEAN": "1",
                "PRE_PUSH_AUDIT_SKIP_LINT": "1",
                "PRE_PUSH_AUDIT_SKIP_TESTS": "1",
                "PRE_PUSH_AUDIT_SKIP_GODOT": "1",
            },
        )
        self.assert_blocked(proc)
        proc.stdout.decode("utf-8")
        proc.stderr.decode("utf-8")
        log = (repo / ".git" / "pre-push-audit.log").read_bytes()
        text = log.decode("utf-8")
        entries = [json.loads(line) for line in text.splitlines() if line]
        self.assertEqual(entries[-1]["result"], "blocked")
        self.assertTrue(any("divergence" in item for item in entries[-1]["fails"]))

    def test_test_step_exiting_zero_after_printing_error_blocks(self) -> None:
        repo = self.init_repo("zero-test")
        self.write(repo / "Makefile", "test:\n\t@true\n")
        self.commit(repo, "makefile")
        self.fake_script("make", "echo 'ERROR: suite failed but exit is zero'\nexit 0")
        proc = self.run_hook(repo, "--check")
        out = self.assert_blocked(proc)
        self.assertIn("exited 0 but printed an error", out)
        self.assertIn("ERROR: suite failed but exit is zero", out)

    def test_passing_test_suite_with_expected_error_line_is_allowed(self) -> None:
        repo = self.init_repo("expected-error")
        self.write(
            repo / "tests" / "test_sample.py",
            "import sys\n"
            "import unittest\n"
            "class SampleTest(unittest.TestCase):\n"
            "    def test_expected_error_text(self):\n"
            "        print('error: expected refusal path', file=sys.stderr)\n"
            "        self.assertTrue(True)\n",
        )
        self.commit(repo, "passing test with error line")
        proc = self.run_hook(repo, "--check")
        out = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, out + proc.stderr.decode("utf-8"))
        self.assertIn("PUSH ALLOWED", out)
        self.assertIn("unittest passed", out)

    def test_lint_step_exiting_zero_after_printing_error_blocks(self) -> None:
        repo = self.make_repo_with_remote("zero-lint")
        self.write(repo / "app.py", "x = 1\n")
        self.commit(repo, "python")
        self.fake_script("ruff", "echo 'error: lint failed but exit is zero'\nexit 0")
        proc = self.run_hook(repo, "--check")
        out = self.assert_blocked(proc)
        self.assertIn("ruff exited 0 but printed an error", out)
        self.assertIn("error: lint failed but exit is zero", out)
