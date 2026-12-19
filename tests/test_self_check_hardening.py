"""Tests for the P22 self-check hardening promoted from automations."""

import contextlib
import datetime as dt
import errno
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
NOW = dt.datetime(2026, 12, 19, 12, 0, tzinfo=dt.timezone.utc)


def load_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, REPO / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SC = load_module("self_check_hardening_sc", "scripts/self_check.py")
HM = load_module("self_check_hardening_hm", "scripts/heal_missed_schedules.py")


def workflow_text(name="schedule", crons=("7 * * * *",), extra="", run_text="echo ok"):
    text = "name: %s\non:\n  schedule:\n" % name
    for cron in crons:
        text += '    - cron: "%s"\n' % cron
    text += extra
    text += (
        "jobs:\n"
        "  check:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 20\n"
        "    steps:\n"
        "      - run: %s\n" % run_text
    )
    return text


def write_workflow(root, filename="scheduled-job.yml", **kwargs):
    folder = Path(root) / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    path.write_text(workflow_text(**kwargs), encoding="utf-8")
    return path


def run_entry(minutes_ago=300, name="schedule", file="scheduled-job.yml"):
    started = NOW - dt.timedelta(minutes=minutes_ago)
    return {
        "id": 1,
        "name": name,
        "path": ".github/workflows/" + file,
        "head_sha": "abcdef1234567890",
        "status": "completed",
        "conclusion": "success",
        "created_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


class FakeClient:
    def __init__(self, runs=None):
        self.runs = runs or []
        self.calls = []

    def get(self, path):
        self.calls.append(("GET", path))
        if "/actions/workflows?" in path:
            return {"workflows": []}
        if "/runs?" in path:
            return {"workflow_runs": self.runs}
        return {}

    def post(self, path, data=None):
        self.calls.append(("POST", path, data))
        return {}

    def put(self, path, data=None):
        self.calls.append(("PUT", path, data))
        return {}


class PromotedHardeningTest(unittest.TestCase):
    def test_secret_redaction_and_safe_name_bounds(self):
        root = tempfile.mkdtemp(prefix="selfcheck-secret-")
        secret = "ghp_SECRETSECRET1234567890"
        old = os.environ.get("GH_TOKEN")
        os.environ["GH_TOKEN"] = secret
        try:
            hostile = '"$(touch x)" %s\nsecond %s' % (secret, "A" * 4000)
            write_workflow(root, name=hostile)
            for module in (SC, HM):
                errors = []
                workflows = module.scheduled_workflows(root, NOW, errors)
                self.assertEqual(errors, [])
                name = workflows[0]["name"]
                self.assertLessEqual(len(name), 120)
                self.assertNotIn("\n", name)
                self.assertNotIn(secret, name)
                self.assertIn("[redacted]", name)
            for module in (SC, HM):
                text = module._short(secret + " " + "B" * 500, 300)
                self.assertLessEqual(len(text), 300)
                self.assertNotIn(secret, text)
                self.assertNotIn("\n", text)
        finally:
            if old is None:
                os.environ.pop("GH_TOKEN", None)
            else:
                os.environ["GH_TOKEN"] = old

    def test_shared_state_lock_is_non_blocking_and_released(self):
        root = tempfile.mkdtemp(prefix="selfcheck-lock-")
        state = os.path.join(root, "heal.json")
        lock = SC.acquire_state_lock(state)
        self.assertIsNotNone(lock)
        try:
            self.assertIsNone(HM.acquire_state_lock(state))
            self.assertIsNone(SC.acquire_state_lock(state))
        finally:
            SC.release_state_lock(lock)
        second = HM.acquire_state_lock(state)
        self.assertIsNotNone(second)
        HM.release_state_lock(second)

    def test_dst_repeated_and_missing_hours(self):
        start, end = SC.local_day_range(
            dt.datetime(2027, 11, 7, 12, 0, tzinfo=dt.timezone.utc),
            "01:00-02:00",
            "America/Chicago",
        )
        self.assertEqual(start, dt.datetime(2027, 11, 7, 6, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(end, dt.datetime(2027, 11, 7, 8, 0, tzinfo=dt.timezone.utc))
        self.assertTrue(SC.in_window(dt.datetime(2027, 11, 7, 7, 30, tzinfo=dt.timezone.utc), "01:00-02:00", "America/Chicago"))
        start, end = SC.local_day_range(
            dt.datetime(2027, 3, 14, 12, 0, tzinfo=dt.timezone.utc),
            "02:00-03:00",
            "America/Chicago",
        )
        self.assertEqual(start, end)
        self.assertFalse(SC.in_window(dt.datetime(2027, 3, 14, 8, 30, tzinfo=dt.timezone.utc), "02:00-03:00", "America/Chicago"))

    def test_bad_schedule_and_script_are_refused_plainly(self):
        cases = (
            ("timezone", {"extra": "    timezone: America/Chicago\n"}, "UTC"),
            ("unknown field", {"extra": "    extra: value\n"}, "unknown schedule field"),
            ("duplicate", {"crons": ("7 * * * *", "7 * * * *")}, "duplicate"),
            ("four fields", {"crons": ("7 * * *",)}, "5 fields"),
            ("minute range", {"crons": ("60 * * * *",)}, "out of range"),
            ("missing script", {"run_text": "node jobs/missing.mjs"}, "does not exist"),
        )
        for label, kwargs, expected in cases:
            for module in (SC, HM):
                with self.subTest(label=label, module=module.__name__):
                    root = tempfile.mkdtemp(prefix="selfcheck-schedule-")
                    write_workflow(root, filename="bad.yml", name="bad", **kwargs)
                    errors = []
                    self.assertEqual(module.scheduled_workflows(root, NOW, errors), [])
                    self.assertEqual(len(errors), 1)
                    self.assertIn(expected, errors[0][1])
        for module in (SC, HM):
            with self.subTest(module=module.__name__, label="not executable"):
                root = tempfile.mkdtemp(prefix="selfcheck-noexec-")
                script = Path(root) / "jobs" / "run.sh"
                script.parent.mkdir(parents=True)
                script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
                os.chmod(script, stat.S_IRUSR | stat.S_IWUSR)
                write_workflow(root, filename="bad.yml", name="bad", run_text="./jobs/run.sh")
                errors = []
                self.assertEqual(module.scheduled_workflows(root, NOW, errors), [])
                self.assertEqual(len(errors), 1)
                self.assertIn("not executable", errors[0][1])

    def test_strict_state_and_full_disk_write_are_plain(self):
        for module in (SC, HM):
            with self.subTest(module=module.__name__, case="unknown field"):
                root = tempfile.mkdtemp(prefix="selfcheck-state-")
                state = Path(root) / "heal.json"
                state.write_text(json.dumps({"reruns": {}, "dispatches": {}, "extra": 1}), encoding="utf-8")
                before = state.read_bytes()
                with self.assertRaises(module.InputError):
                    module.load_state(str(state), root, NOW)
                self.assertEqual(state.read_bytes(), before)
            with self.subTest(module=module.__name__, case="full disk"):
                root = tempfile.mkdtemp(prefix="selfcheck-disk-")
                state = Path(root) / "heal.json"
                old = json.dumps({"reruns": {}, "dispatches": {}}) + "\n"
                state.write_text(old, encoding="utf-8")
                with mock.patch("os.replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                    with self.assertRaises(module.InputError) as raised:
                        module.save_state(str(state), {"reruns": {}, "dispatches": {}}, root)
                self.assertIn("cannot be written", str(raised.exception))
                self.assertEqual(state.read_text(encoding="utf-8"), old)
                leftovers = [p.name for p in Path(root).iterdir() if p.name.startswith(".tmp-")]
                self.assertEqual(leftovers, [])

    def test_heal_failed_state_save_returns_one_and_keeps_old_state(self):
        root = tempfile.mkdtemp(prefix="selfcheck-heal-save-")
        write_workflow(root)
        state = Path(root) / "status" / "heal.json"
        state.parent.mkdir(parents=True)
        old = json.dumps({"reruns": {}, "dispatches": {}}) + "\n"
        state.write_text(old, encoding="utf-8")
        client = FakeClient(runs=[run_entry()])
        args = SimpleNamespace(
            repo="o/r",
            root=root,
            state=str(state),
            event="schedule",
            self_workflow="",
            self_name="",
            cooldown_minutes=60,
        )
        stderr = io.StringIO()
        with mock.patch("os.replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                result = HM.run(args, now=NOW, client=client)
        self.assertEqual(result, 1)
        self.assertEqual(state.read_text(encoding="utf-8"), old)
        lines = [line for line in stderr.getvalue().splitlines() if line.startswith("Error: ")]
        self.assertEqual(len(lines), 1)
        self.assertIn("cannot save state", lines[0])


if __name__ == "__main__":
    unittest.main()
