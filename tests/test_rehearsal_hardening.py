#!/usr/bin/env python3
"""Adversarial hardening tests for the customer lifecycle rehearsal scripts."""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURE = os.path.join(HERE, "fixtures", "site_payload", "app_intake.py")
sys.path.insert(0, SCRIPTS)

import cancel_customer  # noqa: E402
import customer_rehearsal  # noqa: E402
import intake_rehearsal  # noqa: E402
import lifecycle_rehearsal  # noqa: E402
import month_rehearsal  # noqa: E402

SKIP_COPY = shutil.ignore_patterns(
    ".git", "__pycache__", ".pytest_cache", ".work"
)


def snapshot(root):
    """Map every path under root, including folders and symlinks, to its shape."""
    found = {}
    if not os.path.isdir(root):
        return found
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in list(dirs):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if os.path.islink(path):
                found[rel] = ("link", os.readlink(path))
                dirs.remove(name)
            else:
                found[rel] = ("dir",)
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if os.path.islink(path):
                found[rel] = ("link", os.readlink(path))
                continue
            with open(path, "rb") as handle:
                found[rel] = handle.read()
    return found


def run_main(module, args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = module.main(list(args))
        except SystemExit as error:
            code = error.code if isinstance(error.code, int) else 1
        except Exception as error:  # noqa: BLE001 - a test helper must not crash
            code = 99
            err.write("raised %s: %s" % (type(error).__name__, error))
    return code, out.getvalue(), err.getvalue()


def repo_copy(tmp):
    target = os.path.join(tmp, "repo-copy")
    shutil.copytree(ROOT, target, ignore=SKIP_COPY)
    return target


def isolated_temp(tmp, name):
    path = os.path.join(tmp, name)
    os.makedirs(path)
    return path


def run_script(root, script_name, args, temp_root, seed="1", extra_env=None):
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.update(
        {
            "TMPDIR": temp_root,
            "TEMP": temp_root,
            "TMP": temp_root,
            "PYTHONHASHSEED": seed,
            "HOME": os.path.join(temp_root, "home"),
        }
    )
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, os.path.join("scripts", script_name)] + list(args),
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


class NoClockDateTime:
    @staticmethod
    def now(*_args, **_kwargs):
        raise AssertionError("the rehearsal read the host clock")


class NoClockModule:
    datetime = NoClockDateTime
    date = dt.date
    timezone = dt.timezone
    timedelta = dt.timedelta


class RehearsalHardeningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def assert_plain_error(self, result, needle=None):
        code, out, err = result
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out, "", out)
        self.assertNotIn("Traceback (most recent call last)", out + err)
        self.assertNotIn("usage:", (out + err).lower())
        lines = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])
        if needle is not None:
            self.assertIn(needle.lower(), lines[0].lower())
        return lines[0]

    def test_bad_flags_fail_plain_and_create_nothing(self):
        cases = (
            ("customer", customer_rehearsal, ["--bogus"]),
            ("customer", customer_rehearsal, ["--month"]),
            ("customer", customer_rehearsal, ["--month", ""]),
            ("customer", customer_rehearsal, ["--keep=maybe"]),
            ("customer", customer_rehearsal, []),
            ("month", month_rehearsal, ["--bogus"]),
            ("month", month_rehearsal, ["--month"]),
            ("month", month_rehearsal, ["--month", ""]),
            ("month", month_rehearsal, ["--keep=maybe"]),
            ("month", month_rehearsal, []),
            ("lifecycle", lifecycle_rehearsal, ["--bogus"]),
            ("lifecycle", lifecycle_rehearsal, ["--month"]),
            ("lifecycle", lifecycle_rehearsal, ["--month", ""]),
            ("lifecycle", lifecycle_rehearsal, ["--keep=maybe"]),
            ("lifecycle", lifecycle_rehearsal, []),
            ("intake", intake_rehearsal, ["--bogus"]),
            ("intake", intake_rehearsal, ["--date"]),
            ("intake", intake_rehearsal, ["--date", ""]),
            ("intake", intake_rehearsal, ["--keep=maybe"]),
            ("intake", intake_rehearsal, []),
        )
        with mock.patch.object(
            tempfile,
            "mkdtemp",
            side_effect=AssertionError("temp folder created before input check"),
        ) as mkdtemp:
            for label, module, args in cases:
                with self.subTest(label=label, args=args):
                    self.assert_plain_error(run_main(module, args))
        self.assertEqual(mkdtemp.call_count, 0)

    def test_bad_input_paths_fail_plain_before_creating_temp(self):
        folder = os.path.join(self.root, "not-a-file")
        os.makedirs(folder)
        with open(os.path.join(folder, "inside.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        link = os.path.join(self.root, "site-link.py")
        os.symlink(FIXTURE, link)
        missing = os.path.join(self.root, "missing.py")
        cases = (
            (intake_rehearsal, ["--date", "2026-12-18", "--site-file", missing]),
            (intake_rehearsal, ["--date", "2026-12-18", "--site-file", folder]),
            (intake_rehearsal, ["--date", "2026-12-18", "--site-file", ROOT]),
            (intake_rehearsal, ["--date", "2026-12-18", "--site-file", link]),
            (intake_rehearsal, ["--date", "2026-12-18", "--intake-file", missing]),
            (intake_rehearsal, ["--date", "2026-12-18", "--intake-file", folder]),
            (lifecycle_rehearsal, ["--month", "2026-12", "--site-file", missing]),
            (lifecycle_rehearsal, ["--month", "2026-12", "--site-file", folder]),
            (lifecycle_rehearsal, ["--month", "2026-12", "--site-file", link]),
        )
        with mock.patch.object(
            tempfile,
            "mkdtemp",
            side_effect=AssertionError("temp folder created before input check"),
        ) as mkdtemp:
            for module, args in cases:
                with self.subTest(args=args):
                    self.assert_plain_error(run_main(module, args))
        self.assertEqual(mkdtemp.call_count, 0)

        # A symlink that points at a valid fixture must still be refused.
        code, out, err = run_main(
            intake_rehearsal,
            ["--date", "2026-12-18", "--site-file", link],
        )
        self.assert_plain_error((code, out, err), "symlink")

    def test_bad_temp_targets_fail_plain_and_change_nothing(self):
        fixtures = os.path.join(ROOT, "tests", "fixtures", "site_payload", "app_intake.py")
        cases = (
            ("customer", customer_rehearsal, ["--month", "2026-12"]),
            ("month", month_rehearsal, ["--month", "2026-12"]),
            (
                "lifecycle",
                lifecycle_rehearsal,
                ["--month", "2026-12", "--site-file", fixtures],
            ),
            (
                "intake",
                intake_rehearsal,
                ["--date", "2026-12-18", "--site-file", fixtures],
            ),
        )
        for label, module, args in cases:
            for kind in ("non-empty", "symlink"):
                with self.subTest(label=label, kind=kind):
                    base = tempfile.mkdtemp(dir=self.root)
                    target = os.path.join(base, "target")
                    if kind == "non-empty":
                        os.makedirs(target)
                        marker = os.path.join(target, "keep.txt")
                        with open(marker, "w", encoding="utf-8") as handle:
                            handle.write("keep\n")
                    else:
                        real = os.path.join(base, "real")
                        os.makedirs(real)
                        marker = os.path.join(real, "keep.txt")
                        with open(marker, "w", encoding="utf-8") as handle:
                            handle.write("keep\n")
                        os.symlink(real, target)
                    before = snapshot(base)
                    with mock.patch.object(tempfile, "mkdtemp", return_value=target):
                        result = run_main(module, args)
                    self.assert_plain_error(result)
                    self.assertEqual(snapshot(base), before)

    def test_bad_step_timeout_fails_plain_and_creates_nothing(self):
        fixtures = os.path.join(ROOT, "tests", "fixtures", "site_payload", "app_intake.py")
        cases = (
            (customer_rehearsal, ["--month", "2026-12"]),
            (month_rehearsal, ["--month", "2026-12"]),
            (
                lifecycle_rehearsal,
                ["--month", "2026-12", "--site-file", fixtures],
            ),
            (
                intake_rehearsal,
                ["--date", "2026-12-18", "--site-file", fixtures],
            ),
        )
        with mock.patch.object(
            tempfile,
            "mkdtemp",
            side_effect=AssertionError("temp folder created before timeout check"),
        ) as mkdtemp:
            for module, args in cases:
                with self.subTest(module=module.__name__):
                    self.assert_plain_error(
                        run_main(module, args + ["--step-timeout", "0"])
                    )
        self.assertEqual(mkdtemp.call_count, 0)

    def test_cli_temp_dir_rejects_bad_targets_and_cleans_valid_folder(self):
        fixtures = os.path.join(ROOT, "tests", "fixtures", "site_payload", "app_intake.py")
        cases = (
            (customer_rehearsal, ["--month", "2026-12"]),
            (month_rehearsal, ["--month", "2026-12"]),
            (
                lifecycle_rehearsal,
                ["--month", "2026-12", "--site-file", fixtures],
            ),
            (
                intake_rehearsal,
                ["--date", "2026-12-18", "--site-file", fixtures],
            ),
        )
        for module, args in cases:
            for kind in ("non-empty", "symlink"):
                with self.subTest(module=module.__name__, kind=kind):
                    base = tempfile.mkdtemp(dir=self.root)
                    target = os.path.join(base, "target")
                    if kind == "non-empty":
                        os.makedirs(target)
                        with open(
                            os.path.join(target, "keep.txt"), "w", encoding="utf-8"
                        ) as handle:
                            handle.write("keep\n")
                    else:
                        real = os.path.join(base, "real")
                        os.makedirs(real)
                        with open(
                            os.path.join(real, "keep.txt"), "w", encoding="utf-8"
                        ) as handle:
                            handle.write("keep\n")
                        os.symlink(real, target)
                    before = snapshot(base)
                    result = run_main(module, args + ["--temp-dir", target])
                    self.assert_plain_error(result)
                    self.assertEqual(snapshot(base), before)
        outside = os.path.join(
            os.path.dirname(tempfile.gettempdir()), "outside-rehearsal-cli-target"
        )
        result = run_main(
            customer_rehearsal,
            ["--month", "2026-12", "--temp-dir", outside],
        )
        self.assert_plain_error(result)
        self.assertFalse(os.path.exists(outside))
        result = run_main(
            customer_rehearsal,
            ["--month", "2026-12", "--temp-dir", ROOT],
        )
        self.assert_plain_error(result)
        empty = tempfile.mkdtemp(dir=self.root)
        result = run_main(
            customer_rehearsal,
            ["--month", "2026-12", "--temp-dir", empty],
        )
        self.assertEqual(result[0], 0, result[1] + result[2])
        self.assertFalse(os.path.exists(empty))

    def test_temp_target_helper_refuses_repo_symlink_nonempty_and_outside(self):
        import rehearsal_safety

        nonempty = os.path.join(self.root, "nonempty")
        os.makedirs(nonempty)
        with open(os.path.join(nonempty, "x.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        link = os.path.join(self.root, "link")
        os.symlink(nonempty, link)
        outside = os.path.join(
            os.path.dirname(tempfile.gettempdir()), "outside-rehearsal-target"
        )
        for path in (ROOT, os.path.join(ROOT, "scripts"), link, nonempty, outside):
            with self.subTest(path=path):
                with self.assertRaises(rehearsal_safety.RehearsalInputError):
                    rehearsal_safety.validate_temp_target(path, ROOT)

    def test_cancel_customer_bad_args_are_plain_exit_one_and_redacted(self):
        token = "ghp_ABCDEF1234567890"
        result = run_main(
            cancel_customer,
            ["--customers-dir", self.root, "--customer", "acme-widgets", "--month", token],
        )
        self.assert_plain_error(result)
        self.assertNotIn(token, result[2])
        self.assertNotIn("/home/", result[2])
        result = run_main(cancel_customer, ["--bogus"])
        self.assert_plain_error(result)

    def _customer_store_break(self, action):
        created = []
        real_mkdtemp = tempfile.mkdtemp

        def record(*args, **kwargs):
            path = real_mkdtemp(*args, **kwargs)
            created.append(path)
            return path

        real_trial = customer_rehearsal.customer_trial.main

        def trial(*args, **kwargs):
            folder = os.path.join(created[0], "customers", "acme-widgets")
            action(folder)
            return (
                0,
                "Trial passed: no repository got worse.\n%s: now 0" % customer_rehearsal.CUSTOMER,
                "",
            )

        with mock.patch.object(tempfile, "mkdtemp", side_effect=record):
            with mock.patch.object(
                customer_rehearsal.customer_trial, "main", side_effect=trial
            ):
                result = run_main(
                    customer_rehearsal, ["--month", "2026-12"]
                )
        self.assertTrue(created)
        self.addCleanup(shutil.rmtree, created[0], True)
        return result, created[0]

    def test_missing_corrupt_or_changed_store_fails_at_the_step_and_cleans(self):
        def corrupt_index(folder):
            with open(os.path.join(folder, "..", "index.json"), "w", encoding="utf-8") as handle:
                handle.write("{not json\n")

        def missing_state(folder):
            os.remove(os.path.join(folder, "state.txt"))

        def changed_state(folder):
            with open(os.path.join(folder, "state.txt"), "w", encoding="utf-8") as handle:
                handle.write("changed by a silent step\n")

        for label, action in (
            ("corrupt", corrupt_index),
            ("missing", missing_state),
            ("changed", changed_state),
        ):
            with self.subTest(label=label):
                result, temp_dir = self._customer_store_break(action)
                code, out, err = result
                self.assertEqual(code, 1, out + err)
                combined = out + err
                self.assertIn("customer rehearsal failed at step customer_trial", combined)
                self.assertNotIn("Traceback (most recent call last)", combined)
                self.assertFalse(os.path.exists(temp_dir))

    def test_read_only_store_fails_at_the_writing_step_and_cleans(self):
        created = []
        real_mkdtemp = tempfile.mkdtemp

        def record(*args, **kwargs):
            path = real_mkdtemp(*args, **kwargs)
            created.append(path)
            return path

        real_trial = customer_rehearsal.customer_trial.main

        def trial(*args, **kwargs):
            folder = os.path.join(created[0], "customers", "acme-widgets")
            for name in ("README.md", "state.txt"):
                os.chmod(os.path.join(folder, name), 0o444)
            os.chmod(
                os.path.join(created[0], "customers", "index.json"),
                0o444,
            )
            return real_trial(*args, **kwargs)

        with mock.patch.object(tempfile, "mkdtemp", side_effect=record):
            with mock.patch.object(
                customer_rehearsal.customer_trial, "main", side_effect=trial
            ):
                code, out, err = run_main(
                    customer_rehearsal, ["--month", "2026-12"]
                )
        self.assertTrue(created)
        self.addCleanup(shutil.rmtree, created[0], True)
        combined = out + err
        self.assertEqual(code, 1, combined)
        self.assertIn("customer rehearsal failed at step customer_trial", combined)
        self.assertNotIn("Traceback (most recent call last)", combined)
        self.assertFalse(os.path.exists(created[0]))

    def test_child_nonzero_without_output_fails_and_cleans(self):
        created = []
        real_mkdtemp = tempfile.mkdtemp

        def record(*args, **kwargs):
            path = real_mkdtemp(*args, **kwargs)
            created.append(path)
            return path

        with mock.patch.object(tempfile, "mkdtemp", side_effect=record):
            with mock.patch.object(
                customer_rehearsal.owner_dues, "main", return_value=(1, "", "")
            ):
                result = run_main(
                    customer_rehearsal, ["--month", "2026-12"]
                )
        code, out, err = result
        self.assertEqual(code, 1, out + err)
        combined = out + err
        self.assertIn("customer rehearsal failed at step owner_dues", combined)
        self.assertIn("no output", combined.lower())
        self.assertFalse(os.path.exists(created[0]))

    def test_child_timeout_fails_named_step_and_cleanup_runs(self):
        def slow(*_args, **_kwargs):
            # Deliver the alarm signal the step timer would send. This avoids
            # a real sleep and a short wall-clock limit for the earlier steps.
            os.kill(os.getpid(), signal.SIGALRM)
            return 0, "late", ""

        cases = (
            (
                "customer",
                customer_rehearsal,
                {"month": "2026-12"},
                (customer_rehearsal.owner_dues, "main"),
                "owner_dues",
            ),
            (
                "month",
                month_rehearsal,
                {"month": "2026-12"},
                (month_rehearsal.customers_watch, "main"),
                "customers_watch",
            ),
            (
                "lifecycle",
                lifecycle_rehearsal,
                {"month": "2026-12", "site_file": FIXTURE},
                (lifecycle_rehearsal.cancel_customer, "main"),
                "cancel",
            ),
            (
                "intake",
                intake_rehearsal,
                {"date": "2026-12-18", "site_file": FIXTURE},
                (intake_rehearsal.first_report, "main"),
                "first_report",
            ),
        )
        for label, module, kwargs, target, step in cases:
            with self.subTest(label=label):
                created = []
                real_mkdtemp = tempfile.mkdtemp

                def record(*args, **kwargs):
                    path = real_mkdtemp(*args, **kwargs)
                    created.append(path)
                    return path

                with mock.patch.object(tempfile, "mkdtemp", side_effect=record):
                    with mock.patch.object(target[0], target[1], side_effect=slow):
                        # The signal arrives immediately in the mocked step, so
                        # this wide timeout never depends on host load.
                        outcome = module.rehearse(step_timeout=10, **kwargs)
                self.assertFalse(outcome["passed"])
                self.assertEqual(outcome.get("failed_step"), step)
                self.assertIn("timed out", outcome["message"].lower())
                if label == "lifecycle":
                    self.assertIn("cancel_customer", outcome["message"])
                else:
                    self.assertIn(step, outcome["message"])
                self.assertTrue(created)
                self.assertFalse(os.path.exists(created[-1]))

    def test_clock_helpers_and_missing_dates_require_explicit_values(self):
        import rehearsal_safety

        for module in (customer_rehearsal, month_rehearsal):
            with self.subTest(module=module.__name__):
                with self.assertRaises(ValueError):
                    module.current_month()
        with self.assertRaises(ValueError):
            lifecycle_rehearsal._current_month()
        for module, args in (
            (customer_rehearsal, []),
            (month_rehearsal, []),
            (lifecycle_rehearsal, []),
            (intake_rehearsal, []),
        ):
            with self.subTest(module=module.__name__):
                with mock.patch.object(module, "dt", NoClockModule), mock.patch.object(
                    tempfile,
                    "mkdtemp",
                    side_effect=AssertionError("temp created before date check"),
                ):
                    self.assert_plain_error(run_main(module, args))
        self.assertTrue(hasattr(rehearsal_safety, "validate_temp_target"))

    def test_fixed_dates_across_month_end_and_leap_day_ignore_host_clock(self):
        for date in ("2026-01-31", "2026-02-01", "2024-02-29"):
            with self.subTest(date=date):
                with mock.patch.object(intake_rehearsal, "dt", NoClockModule):
                    outcome = intake_rehearsal.rehearse(
                        date=date,
                        site_file=FIXTURE,
                        keep=True,
                    )
                self.addCleanup(shutil.rmtree, outcome["temp_dir"], True)
                self.assertTrue(outcome["passed"], outcome["message"])
                readme_path = os.path.join(
                    outcome["temp_dir"], "customers", "acme-widgets", "README.md"
                )
                with open(readme_path, encoding="utf-8") as handle:
                    readme = handle.read()
                self.assertIn("- Start date: %s" % date, readme)
        for module, extra in (
            (customer_rehearsal, {}),
            (month_rehearsal, {}),
            (lifecycle_rehearsal, {"site_file": FIXTURE}),
        ):
            for month in ("2026-01", "2026-02"):
                with self.subTest(module=module.__name__, month=month):
                    with mock.patch.object(module, "dt", NoClockModule):
                        outcome = module.rehearse(month=month, **extra)
                    self.assertTrue(outcome["passed"], outcome["message"])
                    self.assertEqual(outcome["month"], month)

    def test_only_temp_folder_changes_and_failures_clean_up(self):
        copy = repo_copy(self.root)
        temp_root = isolated_temp(self.root, "tmp-pass")
        before_repo = snapshot(copy)
        before_temp = snapshot(temp_root)
        result = run_script(
            copy, "customer_rehearsal.py", ["--month", "2026-12"], temp_root
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(snapshot(copy), before_repo)
        self.assertEqual(snapshot(temp_root), before_temp)

        keep_root = isolated_temp(self.root, "tmp-keep")
        before_keep = snapshot(keep_root)
        result = run_script(
            copy,
            "month_rehearsal.py",
            ["--month", "2026-12", "--keep"],
            keep_root,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(snapshot(copy), before_repo)
        after_keep = snapshot(keep_root)
        added = sorted(set(after_keep) - set(before_keep))
        top = sorted({name.split("/", 1)[0] for name in added})
        self.assertEqual(len(top), 1, after_keep)
        self.assertTrue(top[0].startswith("month-rehearsal-"), top)
        self.assertTrue(os.path.isdir(os.path.join(keep_root, top[0])))
        self.addCleanup(shutil.rmtree, os.path.join(keep_root, top[0]), True)

        bad_copy = repo_copy(os.path.join(self.root, "bad-repo"))
        script = os.path.join(bad_copy, "scripts", "customers_watch.py")
        with open(script, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace("def render_mail(", "def render_mail_unused(")
        if broken == text:
            broken = text.replace("return ", "return ", 1)
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(broken)
        fail_root = isolated_temp(self.root, "tmp-fail")
        before_fail_repo = snapshot(bad_copy)
        before_fail_temp = snapshot(fail_root)
        result = run_script(
            bad_copy, "month_rehearsal.py", ["--month", "2026-12"], fail_root
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("failed at step", result.stdout + result.stderr)
        self.assertEqual(snapshot(bad_copy), before_fail_repo)
        self.assertEqual(snapshot(fail_root), before_fail_temp)

    def test_error_lines_redact_tokens_home_paths_and_secrets(self):
        token = "ghp_ABCDEF1234567890"
        secret = "supersecretvalue"
        message = "boom %s /home/alice/private/report.txt token=%s" % (
            token,
            secret,
        )
        cases = (
            (
                "customer",
                customer_rehearsal,
                ["--month", "2026-12"],
                (customer_rehearsal.customer_trial, "main"),
            ),
            (
                "month",
                month_rehearsal,
                ["--month", "2026-12"],
                (month_rehearsal.customers_watch, "main"),
            ),
            (
                "lifecycle",
                lifecycle_rehearsal,
                ["--month", "2026-12", "--site-file", FIXTURE],
                (lifecycle_rehearsal.first_report, "main"),
            ),
            (
                "intake",
                intake_rehearsal,
                ["--date", "2026-12-18", "--site-file", FIXTURE],
                (intake_rehearsal.first_report, "main"),
            ),
        )
        for label, module, args, target in cases:
            with self.subTest(label=label):
                with mock.patch.object(
                    target[0], target[1], side_effect=RuntimeError(message)
                ):
                    code, out, err = run_main(module, args)
                combined = out + err
                self.assertEqual(code, 1, combined)
                self.assertNotIn(token, combined)
                self.assertNotIn("/home/alice", combined)
                self.assertNotIn("token=%s" % secret, combined)
                self.assertIn("failed at step", combined)
                error_lines = [
                    line for line in err.splitlines() if line.startswith("Error:")
                ]
                self.assertEqual(len(error_lines), 1, err)
                self.assertNotIn(token, error_lines[0])
                self.assertNotIn("/home/alice", error_lines[0])

        result = run_main(
            customer_rehearsal, ["--month", token]
        )
        self.assert_plain_error(result)
        self.assertNotIn(token, result[2])
        result = run_main(
            intake_rehearsal,
            ["--date", "2026-12-18", "--site-file", "/home/alice/secret.py"],
        )
        self.assert_plain_error(result)
        self.assertNotIn("/home/alice", result[2])

    def test_two_runs_are_byte_identical_across_hash_seeds_and_temp_roots(self):
        copy = repo_copy(self.root)
        commands = (
            ("customer_rehearsal.py", ["--month", "2026-12"]),
            ("month_rehearsal.py", ["--month", "2026-12"]),
            (
                "lifecycle_rehearsal.py",
                [
                    "--month",
                    "2026-12",
                    "--site-file",
                    "tests/fixtures/site_payload/app_intake.py",
                ],
            ),
            (
                "intake_rehearsal.py",
                [
                    "--site-file",
                    "tests/fixtures/site_payload/app_intake.py",
                    "--date",
                    "2026-12-18",
                ],
            ),
        )
        for script, args in commands:
            with self.subTest(script=script):
                tmp1 = isolated_temp(self.root, "seed1-" + script)
                tmp2 = isolated_temp(self.root, "seed2-" + script)
                first = run_script(copy, script, args, tmp1, seed="1")
                second = run_script(copy, script, args, tmp2, seed="2")
                self.assertEqual(
                    first.returncode, 0, first.stdout + first.stderr
                )
                self.assertEqual(
                    second.returncode, 0, second.stdout + second.stderr
                )
                self.assertEqual(first.stdout, second.stdout)
                self.assertEqual(first.stderr, second.stderr)
                self.assertNotIn(self.root, first.stdout + first.stderr)


if __name__ == "__main__":
    unittest.main()
