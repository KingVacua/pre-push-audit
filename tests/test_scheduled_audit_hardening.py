#!/usr/bin/env python3
"""Adversarial tests for the scheduled audit health and healing capability.

Proof tests for docs/audits/scheduled-audit-hardening.md. They use temporary
folders and fake clients only. A socket guard stops every real network call.
"""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import heal_missed_schedules as heal  # noqa: E402
import schedule_health as health  # noqa: E402

REPO = "KingVacua/Fixture"
NOW = dt.datetime(2026, 12, 28, 12, 0, tzinfo=dt.timezone.utc)
CRON = "*/15 * * * *"
WORKFLOW = """# Purpose: Attacked workflow.
# State: %s
# Bring back: when needed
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
"""


def make_run(minutes_ago=40, status="completed", conclusion="success", created=None):
    if created is None:
        created = NOW - dt.timedelta(minutes=minutes_ago)
    stamp = created.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "id": 1,
        "status": status,
        "conclusion": conclusion,
        "created_at": stamp,
        "updated_at": stamp,
    }


class ScheduleClient:
    def __init__(self, runs=None, first_commit=None):
        self.runs = runs or {}
        self.first_commit = first_commit
        self.calls = []

    def list_runs(self, repo, workflow_file):
        self.calls.append(("runs", workflow_file))
        return self.runs.get(
            workflow_file, self.runs.get(workflow_file.rsplit("/", 1)[-1], [])
        )

    def first_commit_date(self, repo, workflow_file):
        self.calls.append(("first", workflow_file))
        return self.first_commit


class HealClient:
    def __init__(self, runs=None, dispatch_error=None):
        self.runs = runs or {}
        self.dispatch_error = dispatch_error
        self.calls = []
        self.dispatches = []
        self.issue_posts = []
        self.comments = []
        self.patches = []

    def get(self, path):
        self.calls.append(("GET", path))
        if "/issues?" in path:
            return []
        decoded = urllib.parse.unquote(path)
        for key, runs in self.runs.items():
            if "/actions/workflows/%s/runs" % key in decoded:
                return {"workflow_runs": runs}
        return {"workflow_runs": []}

    def post(self, path, data=None):
        self.calls.append(("POST", path))
        if path.endswith("/dispatches"):
            if self.dispatch_error is not None:
                raise self.dispatch_error
            self.dispatches.append((path, data))
            return {}
        if path.endswith("/comments"):
            self.comments.append((path, data))
            return {"id": 1}
        if "/issues" in path:
            self.issue_posts.append((path, data))
            return {"number": 1}
        return {}

    def patch(self, path, data=None):
        self.calls.append(("PATCH", path))
        self.patches.append((path, data))
        return {}


class ScheduledAuditHardeningTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        guard = mock.patch(
            "socket.create_connection",
            side_effect=AssertionError("network call in hardening test"),
        )
        guard.start()
        self.addCleanup(guard.stop)
        self.root = self.temp.name

    def write_workflows(self, workflows, root=None):
        root = root or self.root
        folder = os.path.join(root, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        for name, text in workflows.items():
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write(text)

    def allow_path(self, content):
        path = os.path.join(self.root, "allow.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def run_schedule_health(self, workflows, allow=None, runs=None, first_commit=None):
        checkout = os.path.join(self.root, "checkout")
        self.write_workflows(workflows, checkout)
        allow_path = (
            self.allow_path(allow)
            if allow is not None
            else os.path.join(ROOT, "contract", "schedule-health-allow.json")
        )
        client = ScheduleClient(runs, first_commit)
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = health.main(
                    [
                        checkout,
                        "--repo-name",
                        REPO,
                        "--allow-list",
                        allow_path,
                    ],
                    client=client,
                    now=NOW,
                )
            exc = None
        except Exception as error:  # noqa: BLE001 - a crash must fail the test
            code, exc = None, error
        return code, out.getvalue(), err.getvalue(), client, exc

    def run_heal_own(self, workflows, runs=None, client=None, state_text=None):
        checkout = os.path.join(self.root, "heal-checkout")
        self.write_workflows(workflows, checkout)
        state = os.path.join(checkout, "status", "heal.json")
        if state_text is not None:
            os.makedirs(os.path.dirname(state), exist_ok=True)
            with open(state, "w", encoding="utf-8") as handle:
                handle.write(state_text)
        client = client or HealClient(runs)
        args = heal.argparse.Namespace(
            repo=REPO,
            root=checkout,
            state=state,
            dry_run=False,
            own_repo=True,
            cooldown_minutes=60,
            self_workflow=".github/workflows/heal-schedules.yml",
            self_name="heal missed schedules",
            event="workflow_dispatch",
        )
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}, clear=False):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = heal.run(args, now=NOW, client=client)
        return code, out.getvalue(), err.getvalue(), client

    def test_extra_allowlist_fields_are_refused_and_do_not_hide_workflow(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        runs = {"w.yml": [make_run(minutes_ago=20 * 60)]}
        cases = [
            {
                "schema_version": 1,
                "entries": [],
                "surprise": True,
            },
            {
                "schema_version": 1,
                "entries": [
                    {
                        "repo": REPO,
                        "workflow": ".github/workflows/w.yml",
                        "state": "STALE",
                        "reason": "old",
                        "surprise": True,
                    }
                ],
            },
        ]
        for content in cases:
            with self.subTest(content=content):
                code, out, err, _client, exc = self.run_schedule_health(
                    workflows, allow=content, runs=runs
                )
                self.assertIsNone(exc)
                self.assertEqual(code, 1, out + err)
                self.assertNotIn("Traceback", out + err)
                self.assertIn("unknown field surprise", out)
                self.assertIn("Allow-list hid 0 workflows.", out)

    def test_malformed_and_empty_allowlist_are_plain_refusals(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        for content in ("not json {{", "", {"schema_version": 1, "entries": ["oops"]}):
            with self.subTest(content=content):
                code, out, err, _client, exc = self.run_schedule_health(
                    workflows, allow=content, runs={"w.yml": [make_run()]}
                )
                self.assertIsNone(exc)
                self.assertEqual(code, 1, out + err)
                self.assertNotIn("Traceback", out + err)
                self.assertIn("allow-list error", out)

    def test_allowlist_entry_for_missing_workflow_is_refused(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        allow = {
            "schema_version": 1,
            "entries": [
                {
                    "repo": REPO,
                    "workflow": ".github/workflows/gone.yml",
                    "state": "STALE",
                    "reason": "old entry",
                }
            ],
        }
        code, out, err, _client, exc = self.run_schedule_health(
            workflows, allow=allow, runs={"w.yml": [make_run()]}
        )
        self.assertIsNone(exc)
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("matches no scheduled workflow; remove the stale entry", out)
        self.assertIn("Allow-list hid 0 workflows.", out)

    def test_malformed_empty_or_extra_heal_state_is_refused(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        cases = [
            ("malformed", "{bad"),
            ("empty", ""),
            ("extra", '{"reruns": {}, "dispatches": {}, "surprise": 1}'),
        ]
        for label, content in cases:
            with self.subTest(label=label):
                code, out, err, client = self.run_heal_own(
                    workflows,
                    runs={"w.yml": [make_run(minutes_ago=40)]},
                    state_text=content,
                )
                self.assertEqual(code, 1, out + err)
                self.assertEqual(client.dispatches, [])
                self.assertIn("Error:", err)
                self.assertNotIn("Traceback", out + err)

    def test_workflow_with_schedule_trigger_but_no_cron_is_refused(self):
        texts = {
            "null-schedule.yml": (
                "name: null schedule\non:\n  schedule:\n  workflow_dispatch:\n"
                "jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
            ),
            "empty-schedule.yml": (
                "name: empty schedule\non:\n  schedule: []\n  workflow_dispatch:\n"
                "jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
            ),
        }
        for name, text in texts.items():
            with self.subTest(name=name):
                code, out, err, _client, exc = self.run_schedule_health(
                    {name: text}, runs={name: [make_run()]}
                )
                self.assertIsNone(exc)
                self.assertEqual(code, 1, out + err)
                self.assertIn("cannot parse workflow schedule: on.schedule has no cron lines", out)
                self.assertNotIn("state=OK", out)
                code, out, err, client = self.run_heal_own({name: text})
                self.assertEqual(code, 0, err)
                self.assertEqual(client.dispatches, [])
                self.assertIn("has a schedule trigger with no cron line", out)
                self.assertNotIn("Traceback", out + err)

    def test_parked_workflow_is_skipped_and_not_dispatched(self):
        workflows = {"w.yml": WORKFLOW % ("parked", "w", CRON)}
        code, out, err, client = self.run_heal_own(
            workflows, runs={"w.yml": [make_run(minutes_ago=40)]}
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertIn("workflow is parked (State: parked); not a missed schedule", out)
        code, out, err, client, exc = self.run_schedule_health(
            workflows, runs={"w.yml": [make_run(minutes_ago=20 * 60)]}
        )
        self.assertIsNone(exc)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client.calls, [])
        self.assertIn("skipped .github/workflows/w.yml: workflow is parked", out)
        self.assertIn("0 scheduled workflows across 1 repositories", out)
        self.assertNotIn("state=OK", out)
        self.assertNotIn("state=STALE", out)

    def test_future_run_timestamp_is_unknown_not_ok(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        future = make_run(created=NOW + dt.timedelta(hours=2))
        code, out, err, _client, exc = self.run_schedule_health(
            workflows, runs={"w.yml": [future]}
        )
        self.assertIsNone(exc)
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=UNKNOWN", out)
        self.assertIn("future (clock skew)", out)
        self.assertNotIn("state=OK", out)
        code, out, err, client = self.run_heal_own(
            workflows, runs={"w.yml": [future]}
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("unreadable or future timestamp", out)

    def test_missing_or_future_first_commit_date_is_unknown(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        code, out, err, _client, exc = self.run_schedule_health(
            workflows, runs={"w.yml": []}, first_commit=None
        )
        self.assertIsNone(exc)
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=UNKNOWN", out)
        self.assertIn("date is missing", out)
        self.assertNotIn("state=NEVER RAN", out)
        code, out, err, _client, exc = self.run_schedule_health(
            workflows,
            runs={"w.yml": []},
            first_commit=NOW + dt.timedelta(days=2),
        )
        self.assertIsNone(exc)
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=UNKNOWN", out)
        self.assertIn("future (clock skew)", out)
        self.assertNotIn("state=OK", out)

    def test_old_heal_inside_gap_prints_one_skip_line(self):
        checkout = os.path.join(self.root, "old-heal")
        self.write_workflows({"w.yml": WORKFLOW % ("live", "w", CRON)}, checkout)
        state = os.path.join(checkout, "status", "heal.json")
        runs = {"w.yml": [make_run(minutes_ago=29, created=NOW - dt.timedelta(seconds=30 * 60 - 2))]}
        client = HealClient(runs)
        args = heal.argparse.Namespace(
            repo=REPO,
            root=checkout,
            state=state,
            dry_run=False,
            own_repo=False,
            cooldown_minutes=60,
            self_workflow=".github/workflows/self-check.yml",
            self_name="",
            event="schedule",
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = heal.run(args, now=NOW, client=client)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(client.dispatches, [])
        self.assertIn("inside expected gap 30m; skipped.", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue() + err.getvalue())

    def test_huge_workflow_set_stops_after_dispatch_limit(self):
        workflows = {
            "w%02d.yml" % index: WORKFLOW % ("live", "w%02d" % index, CRON)
            for index in range(10)
        }
        runs = {name: [make_run(minutes_ago=40)] for name in workflows}
        code, out, err, client = self.run_heal_own(workflows, runs=runs)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.dispatches), heal.MAX_DISPATCHES_PER_RUN)
        self.assertIn("dispatch limit 6 reached for this run", out)
        self.assertIn("dispatched 6; skipped 4", out)

    def test_many_workflows_schedule_health_reports_all_without_crash(self):
        workflows = {
            "w%02d.yml" % index: WORKFLOW % ("live", "w%02d" % index, CRON)
            for index in range(60)
        }
        runs = {name: [make_run(minutes_ago=1)] for name in workflows}
        code, out, err, client, exc = self.run_schedule_health(workflows, runs=runs)
        self.assertIsNone(exc)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(client.calls), 60)
        self.assertEqual(out.count("state=OK"), 60)
        self.assertIn("60 scheduled workflows across 1 repositories: 60 OK", out)

    def test_dispatch_500_and_timeout_are_plain_and_write_no_issue(self):
        workflows = {"w.yml": WORKFLOW % ("live", "w", CRON)}
        runs = {"w.yml": [make_run(minutes_ago=40)]}
        errors = [
            urllib.error.HTTPError("x", 500, "Server Error", {}, None),
            TimeoutError("timed out"),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                client = HealClient(runs, dispatch_error=error)
                code, out, err, client = self.run_heal_own(workflows, client=client)
                self.assertEqual(code, 0, err)
                self.assertEqual(client.dispatches, [])
                self.assertEqual(client.issue_posts, [])
                self.assertEqual(client.patches, [])
                self.assertIn("dispatch failed for w.yml", out)
                self.assertIn("skipped.", out)
                self.assertNotIn("Traceback", out + err)


if __name__ == "__main__":
    unittest.main()
