"""Tests for hooks/pre-push-audit.sh failure lines and optional Godot gate."""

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

    def commit_files(self, paths):
        for rel in paths:
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("extends Node\n")
        result = run(["git", "add", "--"] + paths, self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = run(["git", "commit", "-q", "-m", "game checks"], self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)

    def hook_env(self):
        env = os.environ.copy()
        env.pop("GODOT_BIN", None)
        env.pop("PRE_PUSH_AUDIT_SKIP_GODOT", None)
        return env

    def fake_godot(self, source):
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        path = os.path.join(bin_dir, "fake-godot")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)
        os.chmod(path, 0o755)
        return path

    def commit_game_checks(self):
        self.commit_files(
            [
                "game/tests/play_through_check.gd",
                "game/tests/guide_drift_check.gd",
            ]
        )

    def test_hook_shell_syntax(self):
        result = run(["bash", "-n", HOOK], ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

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

    def test_godot_gate_runs_both_checks_when_present(self):
        self.commit_game_checks()
        log = os.path.join(self.tmp, "godot.log")
        fake = self.fake_godot(
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' \"$*\" >> \"$FAKE_GODOT_LOG\"\n"
            "case \"$*\" in\n"
            "  *play_through_check.gd*) echo 'PLAY THROUGH OK'; exit 0 ;;\n"
            "  *guide_drift_check.gd*) echo 'GUIDE OK'; exit 0 ;;\n"
            "esac\n"
            "exit 1\n"
        )
        env = self.hook_env()
        env["GODOT_BIN"] = fake
        env["FAKE_GODOT_LOG"] = log
        result = run(["bash", self.hook, "--check"], self.repo, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("play through check passed", result.stdout)
        self.assertIn("play guide drift check passed", result.stdout)
        self.assertIn("PUSH ALLOWED", result.stdout)
        with open(log, encoding="utf-8") as handle:
            calls = handle.read().splitlines()
        self.assertEqual(len(calls), 2)
        self.assertIn("--headless --path game --script res://tests/play_through_check.gd", calls[0])
        self.assertIn("--headless --path game --script res://tests/guide_drift_check.gd", calls[1])

    def test_godot_gate_failure_blocks_the_push(self):
        self.commit_game_checks()
        fake = self.fake_godot(
            "#!/usr/bin/env bash\n"
            "echo 'PLAY THROUGH FAILED'\n"
            "exit 1\n"
        )
        env = self.hook_env()
        env["GODOT_BIN"] = fake
        result = run(["bash", self.hook, "--check"], self.repo, env=env)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("play through check failed:", result.stdout)
        self.assertIn("PUSH BLOCKED", result.stdout)

    def test_godot_gate_skips_without_game_checks(self):
        self.commit_files(["README.md"])
        log = os.path.join(self.tmp, "godot.log")
        fake = self.fake_godot(
            "#!/usr/bin/env bash\n"
            "touch \"$FAKE_GODOT_LOG\"\n"
            "exit 1\n"
        )
        env = self.hook_env()
        env["GODOT_BIN"] = fake
        env["FAKE_GODOT_LOG"] = log
        result = run(["bash", self.hook, "--check"], self.repo, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("game checks not found", result.stdout)
        self.assertIn("PUSH ALLOWED", result.stdout)
        self.assertFalse(os.path.exists(log))

    def test_godot_gate_skips_when_godot_is_absent(self):
        self.commit_game_checks()
        env = self.hook_env()
        env["PATH"] = "/usr/bin:/bin"
        if shutil.which("godot", path=env["PATH"]) or shutil.which("godot4", path=env["PATH"]):
            self.skipTest("Godot is installed on PATH")
        result = run(["bash", self.hook, "--check"], self.repo, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("godot not found", result.stdout)
        self.assertIn("PUSH ALLOWED", result.stdout)

    def test_godot_gate_can_be_disabled(self):
        self.commit_game_checks()
        log = os.path.join(self.tmp, "godot.log")
        fake = self.fake_godot(
            "#!/usr/bin/env bash\n"
            "touch \"$FAKE_GODOT_LOG\"\n"
            "exit 1\n"
        )
        env = self.hook_env()
        env["GODOT_BIN"] = fake
        env["FAKE_GODOT_LOG"] = log
        env["PRE_PUSH_AUDIT_SKIP_GODOT"] = "1"
        result = run(["bash", self.hook, "--check"], self.repo, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("disabled by config", result.stdout)
        self.assertFalse(os.path.exists(log))


if __name__ == "__main__":
    unittest.main()


class PytestNoTestsHookTest(unittest.TestCase):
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

    def fake_pytest(self, code):
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        path = os.path.join(bin_dir, "pytest")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/usr/bin/env bash\nexit %d\n" % code)
        os.chmod(path, 0o755)
        return bin_dir

    def commit(self, content=""):
        path = os.path.join(self.repo, "tests", "test_sample.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        run(["git", "add", "tests/test_sample.py"], self.repo)
        result = run(["git", "commit", "-q", "-m", "t"], self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)

    def run_hook(self, pytest_code, extra_env=None):
        bin_dir = self.fake_pytest(pytest_code)
        env = os.environ.copy()
        env.pop("GODOT_BIN", None)
        env["PATH"] = bin_dir + ":" + env.get("PATH", "")
        if extra_env:
            env.update(extra_env)
        self.commit()
        return run(["bash", self.hook, "--check"], self.repo, env=env)

    def test_pytest_exit_5_skips_and_allows(self):
        result = self.run_hook(5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no Python tests were found", result.stdout)
        self.assertIn("PUSH ALLOWED", result.stdout)

    def test_pytest_exit_1_blocks(self):
        result = self.run_hook(1)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("PUSH BLOCKED", result.stdout)

    def test_pytest_exit_2_blocks(self):
        result = self.run_hook(2)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("PUSH BLOCKED", result.stdout)

    def test_pytest_exit_4_blocks(self):
        result = self.run_hook(4)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("PUSH BLOCKED", result.stdout)

    def test_missing_pytest_with_tests_blocks_via_unittest(self):
        # remove pytest from PATH; unittest fallback runs the committed failing test
        bin_dir = os.path.join(self.tmp, "emptybin")
        os.makedirs(bin_dir, exist_ok=True)
        env = os.environ.copy()
        env.pop("GODOT_BIN", None)
        env["PATH"] = bin_dir + ":/usr/bin:/bin"
        # ensure no pytest
        self.assertIsNone(shutil.which("pytest", path=env["PATH"]))
        os.makedirs(os.path.join(self.repo, "tests"), exist_ok=True)
        with open(os.path.join(self.repo, "tests", "test_sample.py"), "w") as handle:
            handle.write("import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('boom')\n")
        run(["git", "add", "tests/test_sample.py"], self.repo)
        run(["git", "commit", "-q", "-m", "t"], self.repo)
        result = run(["bash", self.hook, "--check"], self.repo, env=env)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("PUSH BLOCKED", result.stdout)
