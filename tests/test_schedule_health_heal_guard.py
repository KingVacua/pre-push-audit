"""Tests for the auto-heal dispatch guard in scripts/schedule_health.py."""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import schedule_health  # noqa: E402

NOW = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Fixture"
HEALER = ".github/workflows/heal-schedules.yml"
QUIET = ".github/workflows/quiet.yml"


def workflow_text(name, cron="*/15 * * * *"):
    return """# Purpose: Fixture workflow for schedule health.
# State: live
name: %s
on:
  schedule:
    - cron: "%s"
  workflow_dispatch:
permissions:
  contents: read
jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo ok
""" % (name, cron)


def manual_workflow(name):
    return """# Purpose: Manual healer workflow for schedule health tests.
# State: live
name: %s
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo heal
""" % name


def run_json(run_id, minutes_ago=0, conclusion="success", created=None):
    if created is None:
        created = NOW - dt.timedelta(minutes=minutes_ago)
    stamp = created.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "id": run_id,
        "status": "completed",
        "conclusion": conclusion,
        "head_branch": "main",
        "created_at": stamp,
        "updated_at": stamp,
    }


def write_flow(root, rel, text):
    folder = os.path.join(root, ".github", "workflows")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, rel), "w", encoding="utf-8") as handle:
        handle.write(text)


class LocalClient:
    def __init__(self, runs=None, dispatch_error=None, token_marker=None):
        self.runs = runs or {}
        self.dispatch_error = dispatch_error
        if token_marker is not None:
            self.token = token_marker
        self.calls = []
        self.dispatches = []
        self.dispatch_attempts = []

    def list_runs(self, repo, workflow):
        self.calls.append(("runs", repo, workflow))
        value = self.runs.get(workflow, [])
        return value() if callable(value) else value

    def first_commit_date(self, repo, workflow):
        self.calls.append(("first", repo, workflow))
        return None

    def dispatch_workflow(self, repo, workflow, ref="main"):
        self.dispatch_attempts.append((repo, workflow, ref))
        if self.dispatch_error is not None:
            raise self.dispatch_error
        self.dispatches.append((repo, workflow, ref))
        return True


class HealerRunClient(LocalClient):
    """Fake API that records a healer run when a dispatch succeeds."""

    def __init__(self, runs=None, healer_runs=None, dispatch_error=None):
        super().__init__(runs=runs, dispatch_error=dispatch_error)
        self.healer_runs = list(healer_runs or [])
        self.dispatch_time = NOW

    def list_runs(self, repo, workflow):
        self.calls.append(("runs", repo, workflow))
        if workflow == HEALER:
            return list(self.healer_runs)
        value = self.runs.get(workflow, [])
        return value() if callable(value) else value

    def dispatch_workflow(self, repo, workflow, ref="main"):
        self.dispatch_attempts.append((repo, workflow, ref))
        if self.dispatch_error is not None:
            raise self.dispatch_error
        self.dispatches.append((repo, workflow, ref))
        self.healer_runs.append(
            run_json(500 + len(self.dispatches), created=self.dispatch_time)
        )
        return True


class HealGuardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "repo")
        os.makedirs(self.root)
        self.allow = os.path.join(self.temp.name, "allow.json")
        with open(self.allow, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "entries": []}, handle)

    def run_health(self, client, now=NOW, json_output=False):
        argv = [
            self.root,
            "--repo-name",
            REPO,
            "--allow-list",
            self.allow,
            "--auto-heal",
        ]
        if json_output:
            argv.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = schedule_health.main(argv, client=client, now=now)
        return code, out.getvalue(), err.getvalue()

    def test_repeated_scan_does_not_dispatch_twice_within_expected_gap(self):
        """Re-dispatch is allowed after one expected gap, or for a fresh STALE after success."""
        write_flow(self.root, "quiet.yml", workflow_text("quiet"))
        write_flow(self.root, "heal-schedules.yml", manual_workflow("heal"))
        stale = run_json(1, minutes_ago=180)
        client = HealerRunClient({QUIET: [stale]})

        # First scan: stale facts with no healer run yet. Dispatch once.
        client.dispatch_time = NOW
        code, out, err = self.run_health(client, now=NOW)
        self.assertEqual(code, 1, out + err)
        self.assertIn("heal_action=dispatched", out)
        self.assertEqual(client.dispatches, [(REPO, HEALER, "main")])

        # Second scan 5 minutes later sees the same stale facts and the healer
        # run from scan one. One 15m expected gap has not elapsed, so no dispatch.
        client.dispatch_time = NOW + dt.timedelta(minutes=5)
        code, out, err = self.run_health(
            client, now=NOW + dt.timedelta(minutes=5), json_output=True
        )
        self.assertEqual(code, 1, out + err)
        payload = json.loads(out)
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["state"], "STALE")
        self.assertEqual(record["heal_action"], "skipped")
        self.assertIn("expected gap window", record["heal_reason"])
        self.assertIn("15m", record["heal_reason"])
        self.assertEqual(payload["summary"]["heal_skipped"], 1)
        self.assertEqual(payload["summary"]["heal_dispatched"], 0)
        self.assertEqual(len(client.dispatches), 1)

        # Third scan 16 minutes after the first healer run: one 15m expected gap
        # has elapsed, so a new dispatch is allowed.
        client.dispatch_time = NOW + dt.timedelta(minutes=16)
        code, out, err = self.run_health(client, now=NOW + dt.timedelta(minutes=16))
        self.assertEqual(code, 1, out + err)
        self.assertIn("heal_action=dispatched", out)
        self.assertEqual(len(client.dispatches), 2)

    def test_fresh_stale_after_success_allows_redispatch_inside_gap(self):
        write_flow(self.root, "quiet.yml", workflow_text("quiet"))
        write_flow(self.root, "heal-schedules.yml", manual_workflow("heal"))
        stale = run_json(1, minutes_ago=180)
        client = HealerRunClient({QUIET: [stale]}, healer_runs=[run_json(77, minutes_ago=5)])
        result = schedule_health.scan_local(self.root, REPO, client=client, now=NOW)
        report = schedule_health.build_report(
            [result],
            NOW,
            allow_entries=[],
            allow_errors=[],
            allow_path=self.allow,
        )
        record = report["repos"][0]["workflows"][0]
        # A success landed after the healer run, then the workflow went STALE
        # again. That is a fresh STALE finding, not the same stale facts.
        record["state"] = "STALE"
        record["last_run"] = schedule_health.format_time(NOW - dt.timedelta(minutes=1))
        record["last_success"] = record["last_run"]
        dispatched, failed = schedule_health.auto_heal_report(report, client)
        self.assertEqual((dispatched, failed), (1, 0))
        self.assertEqual(len(client.dispatches), 1)
        self.assertEqual(record["heal_action"], "dispatched")

    def test_three_stale_workflows_dispatch_three_times_once_each(self):
        repos = ["KingVacua/One", "KingVacua/Two", "KingVacua/Three"]
        stale = run_json(1, minutes_ago=180)
        client = LocalClient({QUIET: [stale]})
        results = []
        for name in repos:
            root = os.path.join(self.temp.name, name.rsplit("/", 1)[-1])
            write_flow(root, "quiet.yml", workflow_text("quiet"))
            write_flow(root, "heal-schedules.yml", manual_workflow("heal"))
            results.append(schedule_health.scan_local(root, name, client=client, now=NOW))
        report = schedule_health.build_report(
            results,
            NOW,
            allow_entries=[],
            allow_errors=[],
            allow_path=self.allow,
        )
        dispatched, failed = schedule_health.auto_heal_report(report, client)
        self.assertEqual((dispatched, failed), (3, 0))
        self.assertEqual(len(client.dispatches), 3)
        self.assertEqual(len(set(client.dispatches)), 3)
        self.assertEqual(
            {entry[0] for entry in client.dispatches},
            set(repos),
        )
        for item in report["repos"]:
            record = item["workflows"][0]
            self.assertEqual(record["state"], "STALE")
            self.assertEqual(record["heal_action"], "dispatched")
            self.assertEqual(record["heal_target"], HEALER)
        self.assertEqual(report["summary"]["heal_dispatched"], 3)

    def test_same_scan_does_not_dispatch_one_healer_twice_for_two_stale_workflows(self):
        write_flow(self.root, "one.yml", workflow_text("one"))
        write_flow(self.root, "two.yml", workflow_text("two"))
        write_flow(self.root, "heal-schedules.yml", manual_workflow("heal"))
        stale = run_json(1, minutes_ago=180)
        client = LocalClient(
            {
                ".github/workflows/one.yml": [stale],
                ".github/workflows/two.yml": [stale],
            }
        )
        result = schedule_health.scan_local(self.root, REPO, client=client, now=NOW)
        report = schedule_health.build_report(
            [result],
            NOW,
            allow_entries=[],
            allow_errors=[],
            allow_path=self.allow,
        )
        dispatched, failed = schedule_health.auto_heal_report(report, client)
        self.assertEqual((dispatched, failed), (1, 0))
        self.assertEqual(client.dispatches, [(REPO, HEALER, "main")])
        records = {r["workflow"]: r for r in report["repos"][0]["workflows"]}
        self.assertEqual(records[".github/workflows/one.yml"]["heal_action"], "dispatched")
        self.assertEqual(records[".github/workflows/two.yml"]["heal_action"], "skipped")
        self.assertIn("already dispatched in this scan", records[".github/workflows/two.yml"]["heal_reason"])

    def test_blocked_or_missing_token_dispatches_nothing_and_prints_line_per_workflow(self):
        names = ["a", "b", "c"]
        stale = run_json(1, minutes_ago=180)
        runs = {}
        for name in names:
            rel = ".github/workflows/%s.yml" % name
            write_flow(self.root, "%s.yml" % name, workflow_text(name))
            runs[rel] = [stale]
        write_flow(self.root, "heal-schedules.yml", manual_workflow("heal"))

        missing = LocalClient(runs, token_marker="")
        code, out, err = self.run_health(missing)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(missing.dispatch_attempts, [])
        self.assertIn("3 STALE", out)
        self.assertEqual(out.count("heal_action=failed"), 3)
        self.assertIn("no token with workflow dispatch permission", out)
        self.assertNotIn("heal_action=dispatched", out)
        self.assertNotIn("Traceback", out + err)
        for name in names:
            workflow = ".github/workflows/%s.yml" % name
            line = next(line for line in out.splitlines() if workflow in line)
            self.assertIn("heal_action=failed", line)
            self.assertIn("state=STALE", line)
            self.assertIn("no token with workflow dispatch permission", line)

        blocked = LocalClient(
            runs,
            dispatch_error=schedule_health.ApiError(
                "GitHub API refused the request (HTTP 403); not marked clean or stale: Forbidden"
            ),
        )
        code, out, err = self.run_health(blocked)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(blocked.dispatches, [])
        self.assertEqual(len(blocked.dispatch_attempts), 1)
        self.assertIn("3 STALE", out)
        self.assertEqual(out.count("heal_action=failed"), 3)
        self.assertEqual(out.count("GitHub API refused the request (HTTP 403)"), 3)
        self.assertNotIn("heal_action=dispatched", out)
        self.assertNotIn("Traceback", out + err)
        for name in names:
            workflow = ".github/workflows/%s.yml" % name
            line = next(line for line in out.splitlines() if workflow in line)
            self.assertIn("heal_action=failed", line)
            self.assertIn("state=STALE", line)
            self.assertIn("GitHub API refused the request (HTTP 403)", line)


if __name__ == "__main__":
    unittest.main()
