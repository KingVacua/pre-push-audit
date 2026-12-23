#!/usr/bin/env python3
"""Tests for scripts/heal_missed_schedules.py: a repo heals its missed ticks."""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import textwrap
import unittest
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import heal_missed_schedules as heal  # noqa: E402

REPO = "KingVacua/Orca"
NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc)
CRON = "9,24,39,54 * * * *"


class FakeClient:
    """Answers like the Actions API and records every call."""

    def __init__(
        self,
        runs_by_file=None,
        get_error=None,
        dispatch_error=None,
        rate_limit_get=False,
        rate_limit_post=False,
    ):
        self.calls = []
        self.dispatches = []
        self.runs_by_file = runs_by_file or {}
        self.get_error = get_error
        self.dispatch_error = dispatch_error
        self.rate_limit_get = rate_limit_get
        self.rate_limit_post = rate_limit_post

    def get(self, path):
        self.calls.append(("GET", path))
        if self.rate_limit_get:
            raise heal.LimitReached("rate limit")
        if self.get_error is not None:
            raise self.get_error
        decoded = urllib.parse.unquote(path)
        for filename, runs in self.runs_by_file.items():
            if "/actions/workflows/%s/runs" % filename in decoded:
                return {"workflow_runs": runs}
        return {"workflow_runs": []}

    def post(self, path, data=None):
        self.calls.append(("POST", path))
        if self.rate_limit_post:
            raise heal.LimitReached("rate limit")
        if self.dispatch_error is not None:
            raise self.dispatch_error
        self.dispatches.append((path, data))
        return {}


def completed_run(minutes_ago, now=NOW):
    stamp = (now - dt.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{
        "id": 7,
        "status": "completed",
        "conclusion": "success",
        "created_at": stamp,
        "updated_at": stamp,
    }]


class HealTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.state = os.path.join(self.root, "status", "heal.json")
        self.write_workflow("heartbeat.yml", "Apollyon heartbeat", CRON)

    def write_workflow(self, filename, name, cron):
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, filename), "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent("""
                name: %s
                on:
                  schedule:
                    - cron: '%s'
                  workflow_dispatch:
                jobs:
                  a:
                    runs-on: ubuntu-latest
                    steps:
                      - run: echo ok
                """ % (name, cron)))

    def args(self, self_workflow=".github/workflows/self-check.yml", event="schedule", self_name=""):
        return heal.argparse.Namespace(
            repo=REPO,
            root=self.root,
            state=self.state,
            event=event,
            self_workflow=self_workflow,
            self_name=self_name,
            cooldown_minutes=60,
        )

    def run_heal(self, client, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = heal.run(self.args(**kwargs), now=NOW, client=client)
        return code, out.getvalue()

    def test_fresh_workflow_does_nothing(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=10)})
        code, output = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(client.dispatches, [])
        self.assertNotIn("dispatched", output)

    def test_stale_workflow_is_dispatched_once_with_its_age(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, output = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(len(client.dispatches), 1)
        path, data = client.dispatches[0]
        self.assertEqual(path, "/repos/%s/actions/workflows/heartbeat.yml/dispatches" % REPO)
        self.assertEqual(data, {"ref": "main"})
        lines = [line for line in output.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("Apollyon heartbeat", lines[0])
        self.assertIn("40", lines[0])
        self.assertIn("dispatched", lines[0])

    def test_a_second_stale_workflow_in_the_same_run_also_dispatches_once(self):
        self.write_workflow("cleanup.yml", "Nightly cleanup", CRON)
        client = FakeClient({
            "heartbeat.yml": completed_run(minutes_ago=40),
            "cleanup.yml": completed_run(minutes_ago=50),
        })
        code, output = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(len(client.dispatches), 2)
        targets = [path for path, _ in client.dispatches]
        self.assertEqual(len(set(targets)), 2)
        self.assertIn("heartbeat.yml", targets[0] + targets[1])
        self.assertIn("cleanup.yml", targets[0] + targets[1])
        self.assertEqual(len([line for line in output.splitlines() if "dispatched" in line]), 2)

    def test_the_running_workflow_is_skipped(self):
        self.write_workflow("self-check.yml", "self-check", CRON)
        client = FakeClient({
            "heartbeat.yml": completed_run(minutes_ago=40),
            "self-check.yml": completed_run(minutes_ago=400),
        })
        code, output = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(len(client.dispatches), 1)
        self.assertIn("heartbeat.yml", client.dispatches[0][0])
        got = [path for method, path in client.calls if method == "GET"]
        self.assertFalse(any("self-check.yml" in urllib.parse.unquote(path) for path in got))
        self.assertNotIn("self-check is", output)

    def test_cooldown_stops_a_second_dispatch_in_a_storm(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, _ = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(len(client.dispatches), 1)
        again = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, _ = self.run_heal(again)
        self.assertEqual(code, 0)
        self.assertEqual(again.dispatches, [])
        with open(self.state, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertIn("heal|%s|.github/workflows/heartbeat.yml" % REPO, state["dispatches"])
        self.assertIn("%s|Apollyon heartbeat|2026-12-16" % REPO, state["dispatches"])

    def test_only_a_scheduled_run_acts(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=400)})
        code, output = self.run_heal(client, event="workflow_dispatch")
        self.assertEqual(code, 0)
        self.assertEqual(client.calls, [])
        self.assertIn("not schedule", output)

    def test_a_no_completed_run_workflow_is_not_dispatched(self):
        client = FakeClient({"heartbeat.yml": []})
        code, output = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(client.dispatches, [])
        self.assertIn("no run history on main yet", output)
        self.assertIn("new workflows are left alone", output)

    def test_a_skipped_run_is_not_counted_as_a_missed_schedule(self):
        runs = completed_run(minutes_ago=400)
        runs[0]["conclusion"] = "skipped"
        client = FakeClient({"heartbeat.yml": runs})
        code, output = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(client.dispatches, [])
        self.assertIn("skipped by the runner quota or billing", output)
        self.assertIn("not counted as a missed schedule", output)


class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.state = os.path.join(self.root, "status", "heal.json")
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(folder)
        with open(os.path.join(folder, "heartbeat.yml"), "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent("""
                name: Apollyon heartbeat
                on:
                  schedule:
                    - cron: '9,24,39,54 * * * *'
                  workflow_dispatch:
                jobs:
                  a:
                    runs-on: ubuntu-latest
                    steps:
                      - run: echo ok
                """))

    def argv(self):
        return [
            "--repo", REPO,
            "--root", self.root,
            "--state", self.state,
            "--event", "schedule",
            "--self-workflow", ".github/workflows/self-check.yml",
        ]

    def main_with(self, client, env_token="token"):
        env = {"GH_TOKEN": env_token, "GITHUB_EVENT_NAME": "schedule"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(heal, "Client", return_value=client), \
                contextlib.redirect_stdout(out):
            code = heal.main(self.argv())
        return code, out.getvalue()

    def test_dispatch_error_prints_its_line_and_exits_zero(self):
        live_now = dt.datetime.now(dt.timezone.utc)
        client = FakeClient(
            {"heartbeat.yml": completed_run(minutes_ago=40, now=live_now)},
            dispatch_error=RuntimeError("HTTP 500 on POST dispatch"),
        )
        code, output = self.main_with(client)
        self.assertEqual(code, 0)
        self.assertIn("dispatch failed", output)
        self.assertIn("Apollyon heartbeat", output)

    def test_rate_limit_prints_its_line_and_exits_zero(self):
        live_now = dt.datetime.now(dt.timezone.utc)
        client = FakeClient(
            {"heartbeat.yml": completed_run(minutes_ago=40, now=live_now)}, rate_limit_get=True
        )
        code, output = self.main_with(client)
        self.assertEqual(code, 0)
        self.assertIn("rate limit", output.lower())
        self.assertEqual(client.dispatches, [])

    def test_missing_token_prints_its_line_and_exits_zero(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(heal, "Client") as factory, \
                contextlib.redirect_stdout(out):
            code = heal.main(self.argv())
        self.assertEqual(code, 0)
        self.assertIn("GH_TOKEN", out.getvalue())
        factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
