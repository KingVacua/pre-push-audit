"""Tests for the converged hook guards and atomic installer."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "hooks" / "pre-push-audit.sh"
INSTALL = REPO / "install.sh"


def make_env(root: Path, extra_path: Path | None = None) -> dict[str, str]:
    """Use a fake HOME, TMPDIR and git config so no real files are touched."""
    home = root / "home"
    tmp = root / "tmp"
    home.mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmp)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("GODOT_BIN", None)
    env["PRE_PUSH_AUDIT_SKIP_GODOT"] = "1"
    if extra_path is not None:
        env["PATH"] = str(extra_path) + os.pathsep + env.get("PATH", "")
    return env


def run_cmd(args: list[str], cwd: Path, env: dict[str, str], stdin: str | None = None):
    return subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
    )


def write_script(path: Path, source: str, real_bin: str | None = None) -> None:
    if real_bin is not None:
        source = source.replace("@REAL@", real_bin)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    path.chmod(0o755)


class HookGuardTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("bash"):
            self.skipTest("bash is not available")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = make_env(self.root)
        run_cmd(["git", "init", "-q"], self.repo, self.env)
        result = run_cmd(
            [
                "git",
                "-C",
                str(self.repo),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "--allow-empty",
                "-q",
                "-m",
                "init",
            ],
            self.repo,
            self.env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def skip_gates(self) -> dict[str, str]:
        env = dict(self.env)
        env["PRE_PUSH_AUDIT_SKIP_TESTS"] = "1"
        env["PRE_PUSH_AUDIT_SKIP_LINT"] = "1"
        env["PRE_PUSH_AUDIT_SKIP_GODOT"] = "1"
        return env

    def run_hook(self, *args: str, env: dict[str, str] | None = None, stdin: str | None = None):
        return run_cmd(
            ["bash", str(HOOK), *args],
            self.repo,
            env or self.env,
            stdin=stdin,
        )

    def test_extra_argument_is_refused_with_one_plain_error(self):
        result = self.run_hook("--check", "--bogus-SECRET=1", env=self.skip_gates())
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 2, combined)
        self.assertEqual(len(combined.strip().splitlines()), 1, combined)
        self.assertTrue(combined.strip().startswith("Error:"), combined)
        self.assertIn("usage:", combined)
        self.assertNotIn("SECRET", combined)
        self.assertNotIn("audit summary", combined)
        self.assertNotIn("Traceback", combined)

    def test_audit_log_symlink_is_not_written(self):
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("KEEP_LOG\n", encoding="utf-8")
        (self.repo / ".git" / "pre-push-audit.log").symlink_to(victim)
        result = self.run_hook("--check", env=self.skip_gates())
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn("symbolic link", combined)
        self.assertEqual(victim.read_text(encoding="utf-8"), "KEEP_LOG\n")
        self.assertNotIn("Traceback", combined)

    def test_bad_temp_folder_gives_one_plain_error(self):
        env = self.skip_gates()
        env["TMPDIR"] = str(self.root / "missing-tmp")
        result = self.run_hook("--check", env=env)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(len(combined.strip().splitlines()), 1, combined)
        self.assertTrue(combined.strip().startswith("Error:"), combined)
        self.assertIn("temporary directory", combined)
        self.assertNotIn("mktemp", combined)
        self.assertNotIn("audit summary", combined)
        self.assertNotIn("Traceback", combined)

    def test_bad_temp_symlink_log_and_extra_argument_give_one_plain_line(self):
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("KEEP_LOG\n", encoding="utf-8")
        (self.repo / ".git" / "pre-push-audit.log").symlink_to(victim)
        env = self.skip_gates()
        env["TMPDIR"] = str(self.root / "missing-tmp")
        result = self.run_hook("--check", "--extra", env=env)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertEqual(len(combined.strip().splitlines()), 1, combined)
        self.assertTrue(combined.strip().startswith("Error:"), combined)
        self.assertEqual(victim.read_text(encoding="utf-8"), "KEEP_LOG\n")
        self.assertNotIn("Traceback", combined)

    def test_log_json_escapes_failure_text(self):
        head = run_cmd(["git", "-C", str(self.repo), "rev-parse", "HEAD"], self.repo, self.env).stdout.strip()
        bad_ref = 'refs/heads/evil\\name"x\r'
        line = "%s %s %s %s\n" % (bad_ref, head, bad_ref, "f" * 40)
        result = self.run_hook(env=self.skip_gates(), stdin=line)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        log = self.repo / ".git" / "pre-push-audit.log"
        self.assertTrue(log.is_file(), combined)
        entries = [json.loads(item) for item in log.read_text(encoding="utf-8").splitlines() if item.strip()]
        self.assertEqual(len(entries), 1, entries)
        self.assertEqual(entries[0]["result"], "blocked")
        self.assertIn('evil\\name"x\r', entries[0]["fails"][0])


class InstallGuardTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("bash"):
            self.skipTest("bash is not available")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = make_env(self.root)
        result = run_cmd(["git", "init", "-q"], self.repo, self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.hooks = self.repo / ".git" / "hooks"

    def run_install(self, *args: str, env: dict[str, str] | None = None, script: Path | None = None):
        return run_cmd(
            ["bash", str(script or INSTALL), *args],
            self.repo,
            env or self.env,
        )

    def clean_hooks(self) -> None:
        shutil.rmtree(self.hooks, ignore_errors=True)
        self.hooks.mkdir(parents=True)

    def test_install_rejects_extra_argument(self):
        result = self.run_install("install", "extra")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 2, combined)
        self.assertIn("usage:", combined)
        self.assertNotIn("Traceback", combined)
        self.assertFalse((self.hooks / "pre-push").exists())

    def test_install_refuses_symlink_hook_without_touching_target(self):
        self.clean_hooks()
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("KEEP_ME\n", encoding="utf-8")
        hook = self.hooks / "pre-push"
        hook.symlink_to(victim)
        result = self.run_install("install")
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, combined)
        self.assertIn("symbolic link", combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(victim.read_text(encoding="utf-8"), "KEEP_ME\n")
        self.assertTrue(hook.is_symlink())
        self.assertEqual(list(self.hooks.glob("pre-push.backup.*")), [])

    def test_install_refuses_symlink_hooks_directory(self):
        self.clean_hooks()
        self.hooks.rmdir()
        outside = self.root / "outside-hooks"
        outside.mkdir()
        self.hooks.symlink_to(outside, target_is_directory=True)
        result = self.run_install("install")
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, combined)
        self.assertIn("symbolic link", combined)
        self.assertNotIn("Traceback", combined)
        self.assertFalse((outside / "pre-push").exists())

    def test_install_refuses_non_regular_hooks_path(self):
        self.clean_hooks()
        self.hooks.rmdir()
        self.hooks.write_text("not a folder\n", encoding="utf-8")
        result = self.run_install("install")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("not a directory", combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(self.hooks.read_text(encoding="utf-8"), "not a folder\n")

    def test_install_refuses_non_regular_pre_push_hook(self):
        self.clean_hooks()
        (self.hooks / "pre-push").mkdir()
        result = self.run_install("install")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("not a regular file", combined)
        self.assertNotIn("Traceback", combined)
        self.assertTrue((self.hooks / "pre-push").is_dir())

    def test_install_refuses_symlink_source_without_touching_target(self):
        self.clean_hooks()
        tool = self.root / "tool"
        hooks = tool / "hooks"
        hooks.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("#!/usr/bin/env bash\necho victim\n", encoding="utf-8")
        (hooks / "pre-push-audit.sh").symlink_to(victim)
        copied = tool / "install.sh"
        copied.write_text(INSTALL.read_text(encoding="utf-8"), encoding="utf-8")
        result = self.run_install("install", script=copied)
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, combined)
        self.assertIn("symbolic link", combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(victim.read_text(encoding="utf-8"), "#!/usr/bin/env bash\necho victim\n")
        self.assertFalse((self.hooks / "pre-push").exists())

    def test_missing_source_error_does_not_echo_local_path(self):
        self.clean_hooks()
        tool = self.root / "tool"
        tool.mkdir()
        copied = tool / "install.sh"
        copied.write_text(INSTALL.read_text(encoding="utf-8"), encoding="utf-8")
        result = self.run_install("install", script=copied)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("not found", combined)
        self.assertNotIn(str(self.root), combined)
        self.assertNotIn("Traceback", combined)

    def test_unique_backup_name_preserves_existing_backup(self):
        self.clean_hooks()
        (self.hooks / "pre-push").write_text("OLD_HOOK\n", encoding="utf-8")
        old_backup = self.hooks / "pre-push.backup.20260101000000"
        old_backup.write_text("OLD_BACKUP\n", encoding="utf-8")
        fakebin = self.root / "fakebin"
        write_script(fakebin / "date", "#!/usr/bin/env bash\nprintf '%s\\n' 20260101000000\n")
        env = make_env(self.root, extra_path=fakebin)
        result = self.run_install("install", env=env)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertEqual(old_backup.read_text(encoding="utf-8"), "OLD_BACKUP\n")
        extra = [p for p in self.hooks.glob("pre-push.backup.20260101000000.*") if p.is_file()]
        self.assertEqual(len(extra), 1, combined)
        self.assertEqual(extra[0].read_text(encoding="utf-8"), "OLD_HOOK\n")
        self.assertEqual((self.hooks / "pre-push").read_bytes(), HOOK.read_bytes())
        leftovers = [p.name for p in self.hooks.iterdir() if p.name.startswith(".pre-push.")]
        self.assertEqual(leftovers, [])

    def test_backup_path_non_regular_is_refused(self):
        self.clean_hooks()
        (self.hooks / "pre-push").write_text("OLD_HOOK\n", encoding="utf-8")
        (self.hooks / "pre-push.backup.20260101000000").mkdir()
        pid_file = self.root / "installer.pid"
        fakebin = self.root / "fakebin"
        write_script(
            fakebin / "date",
            "#!/usr/bin/env bash\n"
            "stamp=20260101000000\n"
            "pid=\"$(cat \"$FAKE_PID_FILE\")\"\n"
            "mkdir -p \"$FAKE_HOOKS_DIR/pre-push.backup.$stamp.$pid\"\n"
            "printf '%s\\n' \"$stamp\"\n",
        )
        env = make_env(self.root, extra_path=fakebin)
        env["FAKE_PID_FILE"] = str(pid_file)
        env["FAKE_HOOKS_DIR"] = str(self.hooks)
        wrapper = [
            "bash",
            "-c",
            'printf "%s\\n" "$$" > "$1"; exec bash "$2" install',
            "bash",
            str(pid_file),
            str(INSTALL),
        ]
        result = run_cmd(wrapper, self.repo, env)
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("regular file", combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual((self.hooks / "pre-push").read_text(encoding="utf-8"), "OLD_HOOK\n")

    def test_uninstall_does_not_restore_symlink_backup(self):
        self.clean_hooks()
        (self.hooks / "pre-push").write_text("# old hook\n", encoding="utf-8")
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("EVIL_BACKUP\n", encoding="utf-8")
        (self.hooks / "pre-push.backup.20260101000000").symlink_to(victim)
        result = self.run_install("uninstall")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertFalse((self.hooks / "pre-push").exists())
        self.assertEqual(victim.read_text(encoding="utf-8"), "EVIL_BACKUP\n")

    def test_uninstall_restores_regular_backup_ignoring_symlink(self):
        self.clean_hooks()
        (self.hooks / "pre-push").write_text("CURRENT_HOOK\n", encoding="utf-8")
        (self.hooks / "pre-push.backup.20260101000000").write_text("GOOD_BACKUP\n", encoding="utf-8")
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("EVIL_BACKUP\n", encoding="utf-8")
        (self.hooks / "pre-push.backup.20260102000000").symlink_to(victim)
        result = self.run_install("uninstall")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        hook = self.hooks / "pre-push"
        self.assertTrue(hook.is_file(), combined)
        self.assertEqual(hook.read_text(encoding="utf-8"), "GOOD_BACKUP\n")
        self.assertTrue(os.access(hook, os.X_OK))
        leftovers = [p.name for p in self.hooks.iterdir() if p.name.startswith(".pre-push.")]
        self.assertEqual(leftovers, [])

    def test_install_and_uninstall_use_atomic_rename_without_temp_leftovers(self):
        self.clean_hooks()
        (self.hooks / "pre-push").write_text("OLD_HOOK\n", encoding="utf-8")
        real_mv = shutil.which("mv")
        self.assertIsNotNone(real_mv)
        fakebin = self.root / "fakebin"
        mv_log = self.root / "mv.log"
        write_script(
            fakebin / "mv",
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' \"$*\" >> \"$FAKE_MV_LOG\"\n"
            "exec @REAL@ \"$@\"\n",
            real_bin=real_mv,
        )
        env = make_env(self.root, extra_path=fakebin)
        env["FAKE_MV_LOG"] = str(mv_log)
        installed = self.run_install("install", env=env)
        combined = installed.stdout + installed.stderr
        self.assertEqual(installed.returncode, 0, combined)
        self.assertEqual((self.hooks / "pre-push").read_bytes(), HOOK.read_bytes())
        lines = mv_log.read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(".pre-push." in line and line.endswith("pre-push") for line in lines), lines)
        leftovers = [p.name for p in self.hooks.iterdir() if p.name.startswith(".pre-push.")]
        self.assertEqual(leftovers, [])
        removed = self.run_install("uninstall", env=env)
        combined = removed.stdout + removed.stderr
        self.assertEqual(removed.returncode, 0, combined)
        self.assertEqual((self.hooks / "pre-push").read_text(encoding="utf-8"), "OLD_HOOK\n")
        lines = mv_log.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 2, lines)
        leftovers = [p.name for p in self.hooks.iterdir() if p.name.startswith(".pre-push.")]
        self.assertEqual(leftovers, [])

    def test_install_clears_hooks_path_without_printing_value(self):
        self.clean_hooks()
        fake_path = self.root / "secret-hooks-path"
        result = run_cmd(["git", "config", "core.hooksPath", str(fake_path)], self.repo, self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_install("install")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn("cleared core.hooksPath", combined)
        self.assertNotIn("secret-hooks-path", combined)
        self.assertEqual(run_cmd(["git", "config", "--get", "core.hooksPath"], self.repo, self.env).stdout.strip(), "")

    def test_status_does_not_report_symlinked_hook_installed(self):
        self.clean_hooks()
        outside = self.root / "outside"
        outside.mkdir()
        victim = outside / "victim"
        victim.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        victim.chmod(0o755)
        (self.hooks / "pre-push").symlink_to(victim)
        result = self.run_install("status")
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, combined)
        self.assertIn("not installed", combined)

    def test_audit_refuses_symlink_source_without_running_target(self):
        tool = self.root / "tool"
        hooks = tool / "hooks"
        hooks.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        marker = outside / "ran"
        victim = outside / "victim.sh"
        victim.write_text(
            "#!/usr/bin/env bash\n"
            "touch \"$MARKER\"\n"
            "exit 0\n",
            encoding="utf-8",
        )
        (hooks / "pre-push-audit.sh").symlink_to(victim)
        copied = tool / "install.sh"
        copied.write_text(INSTALL.read_text(encoding="utf-8"), encoding="utf-8")
        env = dict(self.env)
        env["MARKER"] = str(marker)
        result = self.run_install("audit", script=copied, env=env)
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, combined)
        self.assertIn("symbolic link", combined)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
