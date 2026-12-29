#!/usr/bin/env python3
"""Headless tests for scripts/carrier_sync_guard.py (K-162 / P115)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import carrier_sync_guard as guard  # noqa: E402

REPO = "KingVacua/automations"
SHARED = ".github/self-check/heal_missed_schedules.py"


def git(args, cwd):
    result = subprocess.run(
        ["git"] + list(args),
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def write(root, path, text):
    full = os.path.join(root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as handle:
        handle.write(text)


def make_fixture(root, extra_files=None, test_script=None):
    """Create a local git repo with main and sync/test branches."""
    git(["init", "-q"], root)
    git(["config", "user.email", "guard@example.invalid"], root)
    git(["config", "user.name", "Guard Test"], root)
    git(["checkout", "-q", "-b", "main"], root)
    write(root, SHARED, "print('shared v1')\n")
    if test_script is not None:
        write(
            root,
            "package.json",
            json.dumps({"name": "fixture", "scripts": {"test": test_script}}),
        )
    for path, text in (extra_files or {}).items():
        write(root, path, text)
    git(["add", "-A"], root)
    git(["commit", "-q", "-m", "main"], root)
    git(["checkout", "-q", "-b", "sync/test"], root)
    write(root, SHARED, "print('shared v2')\n")
    git(["add", "-A"], root)
    git(["commit", "-q", "-m", "sync shared file"], root)
    return git(["rev-parse", "HEAD"], root)


def cleanup(scope):
    shutil.rmtree(scope["workdir"], ignore_errors=True)


class CarrierSyncGuardTests(unittest.TestCase):
    def test_extra_changed_file_fails_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            make_fixture(repo, test_script="python3 -c \"print('ok')\"")
            write(repo, "src/second-file.txt", "not allowed\n")
            git(["add", "-A"], repo)
            git(["commit", "-q", "-m", "second file"], repo)
            with self.assertRaises(guard.GuardError) as caught:
                guard.scope_branch(REPO, "sync/test", remote=repo)
            message = str(caught.exception)
            self.assertIn("step a failed", message)
            self.assertIn("outside the shared file", message)
            self.assertIn("src/second-file.txt", message)

    def test_missing_test_command_fails_plainly(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            make_fixture(repo, test_script=None)
            with self.assertRaises(guard.GuardError) as caught:
                guard.run_branch_tests(REPO, "sync/test", repo, timeout=30)
            message = str(caught.exception)
            self.assertIn("step b failed", message)
            self.assertIn("no test command found", message)
            self.assertIn("package.json scripts.test", message)
            self.assertIn("Makefile test target", message)
            self.assertIn("pytest config", message)

    def test_red_run_on_new_main_fails(self):
        sha = "a" * 40
        for conclusion in ("failure", "timed_out", "startup_failure"):
            runs = [
                {
                    "name": "audit",
                    "status": "completed",
                    "conclusion": conclusion,
                    "head_sha": sha,
                    "head_branch": "main",
                    "html_url": "https://example.invalid/run/1",
                }
            ]
            with mock.patch.object(guard, "fetch_runs", return_value=runs):
                with self.assertRaises(guard.GuardError) as caught:
                    guard.check_main_runs(REPO, sha)
            message = str(caught.exception)
            self.assertIn("step c failed", message)
            self.assertIn("audit=%s" % conclusion, message)
            self.assertIn(sha, message)

    def test_green_main_runs_pass(self):
        sha = "b" * 40
        runs = [
            {"name": "audit", "status": "completed", "conclusion": "success", "head_sha": sha, "head_branch": "main"},
            {"name": "optional", "status": "completed", "conclusion": "skipped", "head_sha": sha, "head_branch": "main"},
        ]
        with mock.patch.object(guard, "fetch_runs", return_value=runs):
            self.assertEqual(guard.check_main_runs(REPO, sha), 2)

    def test_dry_run_prints_three_steps_without_running_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            make_fixture(repo, test_script="python3 -c \"import sys; sys.exit(1)\"")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = guard.main(
                    [
                        "--repo",
                        REPO,
                        "--branch",
                        "sync/test",
                        "--remote",
                        repo,
                        "--dry-run",
                    ]
                )
            self.assertEqual(code, 0)
            text = out.getvalue()
            self.assertIn("step a ok", text)
            self.assertIn("step b would run", text)
            self.assertIn("npm test", text)
            self.assertIn("step c would read", text)

    def test_drift_rows_marks_in_sync_behind_missing_and_unreadable(self):
        repos = ["KingVacua/a", "KingVacua/b", "KingVacua/c", "KingVacua/d"]
        findings = [
            (
                "KingVacua/b/hooks/pre-push-audit.sh",
                4,
                "P57",
                "hooks/pre-push-audit.sh differs from the canonical copy hooks/pre-push-audit.sh (10 bytes here, 12 bytes there). Sync through a PR after scripts/check_all.py <repo> --repo-name KingVacua/<name> --skip-p26 passes (K-73).",
            ),
            (
                "KingVacua/c/install.sh",
                1,
                "P57",
                "install.sh is missing from KingVacua/c. The shared-files table lists this repo. Copy install.sh from KingVacua/pre-push-audit into it (K-73).",
            ),
            (
                "KingVacua/d/scripts/check_workflows.py",
                1,
                "P57",
                "scripts/check_workflows.py cannot be read (Permission denied); drift cannot be checked (K-73).",
            ),
        ]
        rows = guard.drift_rows(findings, repos)
        self.assertEqual(
            [row["state"] for row in rows],
            ["in sync", "behind", "missing file", "unreadable"],
        )
        self.assertEqual(rows[0]["first_problem"], "none")
        self.assertIn("differs from the canonical", rows[1]["first_problem"])
        self.assertIn("is missing from", rows[2]["first_problem"])
        self.assertIn("cannot be read", rows[3]["first_problem"])
        self.assertNotIn("Sync through a PR", rows[1]["first_problem"])

    def test_drift_rows_unreadable_reason_wins(self):
        rows = guard.drift_rows(
            [],
            ["KingVacua/a"],
            {"KingVacua/a": "repository could not be cloned: HTTP 500"},
        )
        self.assertEqual(rows[0]["state"], "unreadable")
        self.assertIn("HTTP 500", rows[0]["first_problem"])

    def test_drift_report_refuses_without_dry_run(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = guard.main(["--drift-report", "--clones", "/nonexistent"])
        self.assertEqual(code, 1)
        self.assertIn("read-only", err.getvalue())
        self.assertIn("--dry-run", err.getvalue())

    def test_drift_scan_reads_every_contract_repository(self):
        repos = guard.known_repositories(guard.load_table())
        self.assertEqual(len(repos), 18)
        with tempfile.TemporaryDirectory() as tmp:
            clones = os.path.join(tmp, "clones")
            for repo in repos[1:]:
                os.makedirs(os.path.join(clones, repo.split("/", 1)[1]))
            scanned = []

            def scan(clone, **kwargs):
                scanned.append(kwargs["repo_name"])
                return []

            rows = guard.drift_scan(clones, scan=scan)
            self.assertEqual(len(rows), 18)
            self.assertEqual(scanned, sorted(repos[1:]))
            self.assertEqual(rows[0]["repo"], sorted(repos)[0])
            self.assertEqual(rows[0]["state"], "unreadable")
            self.assertIn("missing", rows[0]["first_problem"])
            self.assertTrue(all(row["state"] == "in sync" for row in rows[1:]))

    def test_self_break_extra_file_fails_then_restored_check_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(repo)
            clean_sha = make_fixture(repo, test_script="python3 -c \"print('ok')\"")

            scope = guard.scope_branch(REPO, "sync/test", remote=repo)
            try:
                command, _source, elapsed = guard.run_branch_tests(
                    REPO, "sync/test", repo, timeout=30
                )
                self.assertEqual(command, ["npm", "test"])
                self.assertIsNotNone(elapsed)
            finally:
                cleanup(scope)

            write(repo, "src/self-break.txt", "deliberately wrong extra change\n")
            git(["add", "-A"], repo)
            git(["commit", "-q", "-m", "self-break extra file"], repo)
            with self.assertRaises(guard.GuardError) as caught:
                guard.scope_branch(REPO, "sync/test", remote=repo)
            self.assertIn("src/self-break.txt", str(caught.exception))

            git(["reset", "--hard", "-q", clean_sha], repo)
            scope = guard.scope_branch(REPO, "sync/test", remote=repo)
            try:
                command, _source, elapsed = guard.run_branch_tests(
                    REPO, "sync/test", repo, timeout=30
                )
                self.assertEqual(command, ["npm", "test"])
                self.assertIsNotNone(elapsed)
            finally:
                cleanup(scope)
            print(
                "self-break proof: clean branch passed; extra file failed with: %s; restored branch passed"
                % caught.exception
            )


if __name__ == "__main__":
    unittest.main()
