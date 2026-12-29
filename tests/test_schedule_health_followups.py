"""Tests for the schedule health follow-up behavior and automations."""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(HERE, "fixtures", "schedule_health")
sys.path.insert(0, SCRIPTS)

import schedule_health  # noqa: E402

NOW = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Fixture"


def workflow_text(name, cron="0 11 * * *", state="live"):
    return """# Purpose: Fixture workflow for schedule health.
# State: %s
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
""" % (state, name, cron)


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


class LocalClient:
    def __init__(self, runs=None, dispatch_error=None):
        self.runs = runs or {}
        self.dispatch_error = dispatch_error
        self.calls = []
        self.dispatches = []

    def list_runs(self, repo, workflow):
        self.calls.append(("runs", repo, workflow))
        value = self.runs.get(workflow, [])
        return value() if callable(value) else value

    def first_commit_date(self, repo, workflow):
        self.calls.append(("first", repo, workflow))
        return None

    def dispatch_workflow(self, repo, workflow, ref="main"):
        self.calls.append(("dispatch", repo, workflow))
        if self.dispatch_error is not None:
            raise self.dispatch_error
        self.dispatches.append((repo, workflow, ref))
        return True


class ScheduleHealthFollowupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.allow = os.path.join(self.root, "allow.json")
        with open(self.allow, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "entries": []}, handle)
        os.makedirs(os.path.join(self.root, "repo", ".github", "workflows"))

    def write(self, rel, text):
        path = os.path.join(self.root, "repo", ".github", "workflows", rel)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_health(self, client, args=None, now=NOW, json_output=False):
        argv = [
            os.path.join(self.root, "repo"),
            "--repo-name",
            REPO,
            "--allow-list",
            self.allow,
        ] + list(args or [])
        if json_output:
            argv.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = schedule_health.main(argv, client=client, now=now)
        return code, out.getvalue(), err.getvalue()

    def test_stale_line_and_json_have_scan_time_age_and_next_action(self):
        self.write("quiet.yml", workflow_text("quiet"))
        self.write("heal-schedules.yml", manual_workflow("heal"))
        stale = run_json(1, minutes_ago=3 * 24 * 60)
        client = LocalClient({".github/workflows/quiet.yml": [stale]})
        code, out, err = self.run_health(client)
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=STALE", out)
        self.assertIn("scan_time=2026-12-20T12:00:00Z", out)
        self.assertIn("age=3d", out)
        self.assertIn("next_action=", out)
        self.assertIn("dispatch .github/workflows/heal-schedules.yml", out)
        code, out, err = self.run_health(client, json_output=True)
        payload = json.loads(out)
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["scan_time"], "2026-12-20T12:00:00Z")
        self.assertEqual(record["age_minutes"], 4320.0)
        self.assertEqual(record["age"], "3d")
        self.assertEqual(record["heal_target"], ".github/workflows/heal-schedules.yml")
        self.assertIn("dispatch .github/workflows/heal-schedules.yml", record["next_action"])
        self.assertEqual(record["heal_action"], None)

    def test_auto_heal_dispatches_healer_once_and_stale_still_fails(self):
        self.write("quiet.yml", workflow_text("quiet"))
        self.write("heal-schedules.yml", manual_workflow("heal"))
        stale = run_json(1, minutes_ago=3 * 24 * 60)
        client = LocalClient({".github/workflows/quiet.yml": [stale]})
        code, out, err = self.run_health(client, ["--auto-heal"])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(
            client.dispatches,
            [(REPO, ".github/workflows/heal-schedules.yml", "main")],
        )
        self.assertEqual(client.calls.count(("dispatch", REPO, ".github/workflows/heal-schedules.yml")), 1)
        self.assertIn("heal_action=dispatched", out)
        self.assertIn("heal_target=.github/workflows/heal-schedules.yml", out)
        self.assertIn("state=STALE", out)

    def test_auto_heal_reports_blocked_dispatch_plainly(self):
        self.write("quiet.yml", workflow_text("quiet"))
        self.write("heal-schedules.yml", manual_workflow("heal"))
        stale = run_json(1, minutes_ago=3 * 24 * 60)
        client = LocalClient(
            {".github/workflows/quiet.yml": [stale]},
            dispatch_error=schedule_health.ApiError(
                "GitHub API refused the request (HTTP 403); not marked clean or stale: Forbidden"
            ),
        )
        code, out, err = self.run_health(client, ["--auto-heal"])
        self.assertEqual(code, 1, out + err)
        self.assertIn("heal_action=failed", out)
        self.assertIn("GitHub API refused the request (HTTP 403)", out)
        self.assertIn("state=STALE", out)
        self.assertNotIn("Traceback", out + err)

    def test_auto_heal_without_healer_workflow_names_the_gap(self):
        self.write("quiet.yml", workflow_text("quiet"))
        stale = run_json(1, minutes_ago=3 * 24 * 60)
        client = LocalClient({".github/workflows/quiet.yml": [stale]})
        code, out, err = self.run_health(client, ["--auto-heal"])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("heal_action=failed", out)
        self.assertIn("no healer workflow found in repository", out)

    def test_run_appearing_mid_scan_still_uses_one_start_timestamp(self):
        self.write("a.yml", workflow_text("a"))
        self.write("b.yml", workflow_text("b"))
        seen = []

        def late_run():
            # This run appears after the scan began. The real clock is much
            # later than NOW, so a second clock read would treat it as old.
            seen.append(True)
            return [run_json(2, created=NOW + dt.timedelta(minutes=5))]

        client = LocalClient(
            {
                ".github/workflows/a.yml": [run_json(1, minutes_ago=1)],
                ".github/workflows/b.yml": late_run,
            }
        )
        code, out, err = self.run_health(client, json_output=True)
        self.assertEqual(code, 1, out + err)
        payload = json.loads(out)
        records = {r["workflow"]: r for r in payload["repos"][0]["workflows"]}
        self.assertEqual(records[".github/workflows/a.yml"]["state"], "OK")
        self.assertEqual(records[".github/workflows/b.yml"]["state"], "UNKNOWN")
        self.assertIn("future (clock skew)", records[".github/workflows/b.yml"]["reason"])
        self.assertEqual(payload["generated_at"], "2026-12-20T12:00:00Z")
        self.assertEqual(records[".github/workflows/b.yml"]["scan_time"], "2026-12-20T12:00:00Z")
        self.assertEqual(len(seen), 1)

    def test_new_workflow_in_tarball_is_discovered_without_a_hand_list(self):
        folder = os.path.join(self.root, "repo")
        with open(
            os.path.join(folder, ".github", "workflows", "brand-new.yml"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(workflow_text("brand-new", cron="15 6 * * *"))
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            archive.add(folder, arcname="KingVacua-Fixture-abc123")
        tarball = buffer.getvalue()

        class ApiClient:
            def __init__(self):
                self.workflows = []

            def get_tarball(self, repo):
                return tarball

            def list_runs(self, repo, workflow):
                self.workflows.append(workflow)
                return [run_json(9, minutes_ago=60)]

        contract = os.path.join(self.root, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {REPO: {}}}, handle)
        client = ApiClient()
        report = schedule_health.scan_contract(
            contract,
            client=client,
            now=NOW,
            allowlist_path=self.allow,
            allow_entries=[],
            allow_errors=[],
        )
        self.assertEqual(client.workflows, [".github/workflows/brand-new.yml"])
        workflows = report["repos"][0]["workflows"]
        self.assertEqual(len(workflows), 1)
        self.assertEqual(workflows[0]["workflow"], ".github/workflows/brand-new.yml")
        self.assertEqual(workflows[0]["state"], "OK")

    def test_multi_cron_fixture_reports_both_crons_and_the_shorter_gap(self):
        root = os.path.join(FIXTURES, "multi_cron", "repo")
        with open(os.path.join(FIXTURES, "multi_cron", "recorded.json"), encoding="utf-8") as handle:
            recorded = json.load(handle)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            archive.add(root, arcname="KingVacua-Fixture-abc123")
        tarball = buffer.getvalue()
        now = schedule_health.parse_time(recorded["now"])

        class Fixture:
            def get_tarball(self, repo):
                return tarball

            def list_runs(self, repo, workflow):
                return recorded["runs"][workflow]["workflow_runs"]

        contract = os.path.join(self.root, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {REPO: {}}}, handle)
        report = schedule_health.scan_contract(
            contract,
            client=Fixture(),
            now=now,
            allowlist_path=self.allow,
            allow_entries=[],
            allow_errors=[],
        )
        record = report["repos"][0]["workflows"][0]
        self.assertEqual(record["cron"], "9,24,39,54 * * * *; 7 4 1 * *")
        self.assertEqual(record["crons"], ["9,24,39,54 * * * *", "7 4 1 * *"])
        self.assertEqual(record["expected_gap_minutes"], 15)
        self.assertEqual(record["expected_gap"], "15m")
        self.assertEqual(record["state"], "OK")
        self.assertEqual(record["age"], "6m")


if __name__ == "__main__":
    unittest.main()
