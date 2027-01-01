"""Tests for rule P61: scheduled workflow run health across repositories."""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(HERE, "fixtures", "schedule_health")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import schedule_health  # noqa: E402
import schedule_map  # noqa: E402


def fixture_dir(case):
    return os.path.join(FIXTURES, case)


def allow_fixture(name):
    return os.path.join(FIXTURES, "allowlists", name)


def fixture_tarball(case):
    """Pack one fixture checkout into a GitHub-style gzip tarball."""
    root = os.path.join(fixture_dir(case), "repo")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for filename in sorted(filenames):
                path = os.path.join(dirpath, filename)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                archive.add(path, arcname="KingVacua-Fixture-abc123/" + rel)
    return buffer.getvalue()


class FixtureClient:
    """Return recorded tarballs and run lists for one fixture."""

    def __init__(self, case):
        self.case = case
        with open(
            os.path.join(fixture_dir(case), "recorded.json"), encoding="utf-8"
        ) as handle:
            self.recorded = json.load(handle)
        self.repo = self.recorded["repo"]
        self.now = schedule_health.parse_time(self.recorded["now"])
        self.runs = self.recorded.get("runs", {})
        self.errors = self.recorded.get("errors", {})
        self.calls = []

    def get_tarball(self, repo):
        self.calls.append(("tarball", repo))
        if repo != self.repo:
            raise schedule_health.ApiError("HTTP 404 on GET /repos/%s/tarball" % repo)
        return fixture_tarball(self.case)

    def list_runs(self, repo, workflow_file):
        self.calls.append(("runs", repo, workflow_file))
        if workflow_file in self.errors:
            raise schedule_health.ApiError(self.errors[workflow_file])
        payload = self.runs.get(workflow_file, {"workflow_runs": []})
        return payload["workflow_runs"]

    def first_commit_date(self, repo, workflow_file):
        self.calls.append(("first_commit", repo, workflow_file))
        value = self.recorded.get("first_commits", {}).get(workflow_file)
        if value is None:
            return None
        return schedule_health.parse_time(value)


class Response:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class ScheduleHealthTest(unittest.TestCase):
    def run_main(self, case, args=None, json_output=False):
        client = FixtureClient(case)
        argv = list(args or ["--repo", client.repo])
        if json_output and "--json" not in argv:
            argv.append("--json")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = schedule_health.main(argv, client=client, now=client.now)
        return code, out.getvalue(), err.getvalue(), client

    def test_ok_fixture_reports_all_fields_and_passes(self):
        code, out, err, client = self.run_main("ok")
        self.assertEqual(code, 0, out + err)
        self.assertIn("KingVacua/Fixture .github/workflows/nightly.yml", out)
        self.assertIn("cron='0 11 * * *'", out)
        self.assertIn("expected_gap=1d", out)
        self.assertIn("last_run=2026-12-20T11:00:00Z", out)
        self.assertIn("last_success=2026-12-20T11:00:00Z", out)
        self.assertIn("state=OK", out)
        self.assertIn(
            "1 scheduled workflows across 1 repositories: 1 OK, 0 STALE, "
            "0 FAILING, 0 NEVER RAN, 0 UNKNOWN, 0 parse errors, 0 API errors.",
            out,
        )
        self.assertEqual(
            client.calls,
            [("tarball", "KingVacua/Fixture"), ("runs", "KingVacua/Fixture", ".github/workflows/nightly.yml")],
        )
        code, out, err, client = self.run_main("ok", json_output=True)
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        self.assertEqual(payload["rule"], "P61")
        self.assertEqual(payload["cause"], "K-80")
        self.assertEqual(payload["summary"]["scheduled_workflows"], 1)
        self.assertEqual(payload["summary"]["OK"], 1)
        self.assertEqual(payload["repos"][0]["workflows"][0]["expected_gap"], "1d")

    def test_stale_by_time_fails(self):
        code, out, err, _client = self.run_main("stale")
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=STALE", out)
        self.assertIn("last_run=2026-12-17T11:00:00Z", out)
        self.assertIn("last_success=2026-12-17T11:00:00Z", out)
        self.assertIn("older than 2 expected gaps", out)
        self.assertIn("1h grace", out)
        self.assertIn("1 STALE", out)
        self.assertIn("Allow-list hid 0 workflows.", out)
        code, out, err, _client = self.run_main("stale", json_output=True)
        self.assertEqual(code, 1, out + err)
        payload = json.loads(out)
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["state"], "STALE")
        self.assertEqual(record["last_run"], "2026-12-17T11:00:00Z")
        self.assertEqual(record["grace_minutes"], 60)
        self.assertEqual(record["stale_after_minutes"], 2 * 1440 + 60)

    def test_late_run_inside_grace_passes(self):
        code, out, err, client = self.run_main("late_within_grace")
        self.assertEqual(code, 0, out + err)
        self.assertIn("expected_gap=15m", out)
        self.assertIn("last_run=2026-12-20T09:40:00Z", out)
        self.assertIn("state=OK", out)
        self.assertIn("1 OK, 0 STALE", out)
        payload = json.loads(self.run_main("late_within_grace", json_output=True)[1])
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["state"], "OK")
        self.assertEqual(record["grace_minutes"], 120)
        self.assertEqual(record["stale_after_minutes"], 150)
        self.assertEqual(
            client.calls,
            [
                ("tarball", "KingVacua/Fixture"),
                ("runs", "KingVacua/Fixture", ".github/workflows/frequent.yml"),
            ],
        )

    def test_run_just_outside_grace_is_stale(self):
        code, out, err, _client = self.run_main("late_outside_grace")
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=STALE", out)
        self.assertIn("last run is 2h 31m old", out)
        self.assertIn("2h grace (2h 30m)", out)
        self.assertIn("1 STALE", out)
        payload = json.loads(self.run_main("late_outside_grace", json_output=True)[1])
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["state"], "STALE")
        self.assertEqual(record["stale_after_minutes"], 150)

    def test_stale_grace_thresholds(self):
        self.assertEqual(schedule_health.stale_grace_minutes(15), 120)
        self.assertEqual(schedule_health.stale_threshold_minutes(15), 150)
        self.assertEqual(schedule_health.stale_grace_minutes(30), 120)
        self.assertEqual(schedule_health.stale_threshold_minutes(30), 180)
        self.assertEqual(schedule_health.stale_grace_minutes(60), 120)
        self.assertEqual(schedule_health.stale_threshold_minutes(60), 240)
        self.assertEqual(schedule_health.stale_grace_minutes(360), 60)
        self.assertEqual(schedule_health.stale_threshold_minutes(360), 780)
        self.assertEqual(schedule_health.stale_grace_minutes(1440), 60)
        self.assertEqual(schedule_health.stale_threshold_minutes(1440), 2940)

    def test_observed_scheduler_cadence_prevents_false_stale(self):
        now = schedule_health.parse_time("2026-12-28T09:58:00Z")
        text = (
            "name: fixture\non:\n  schedule:\n    - cron: \"*/15 * * * *\"\n"
            "jobs:\n  run:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
            "    steps:\n      - run: echo ok\n"
        )
        entries, errors = schedule_health._workflow_entries(
            "KingVacua/Fixture",
            {".github/workflows/frequent.yml": text.encode("utf-8")},
            [],
            now,
        )
        self.assertEqual(errors, [])
        entry = entries[0]
        runs = self.run_list(
            ("2026-12-28T06:05:00Z", "success"),
            ("2026-12-28T02:42:26Z", "success"),
            ("2026-12-28T00:04:14Z", "success"),
            ("2026-12-28T00:03:38Z", "success"),
            ("2026-12-27T22:47:39Z", "success"),
        )
        record = schedule_health.classify_runs(entry, runs, now)
        self.assertEqual(record["observed_gap_minutes"], 158)
        self.assertEqual(record["stale_after_minutes"], 376)
        self.assertEqual(record["state"], "OK")
        dead_runs = self.run_list(
            ("2026-12-28T07:00:00Z", "success"),
            ("2026-12-28T06:45:00Z", "success"),
            ("2026-12-28T06:30:00Z", "success"),
            ("2026-12-28T06:15:00Z", "success"),
            ("2026-12-28T06:00:00Z", "success"),
        )
        dead = schedule_health.classify_runs(entry, dead_runs, now)
        self.assertEqual(dead["observed_gap_minutes"], 15)
        self.assertEqual(dead["state"], "STALE")

    @staticmethod
    def make_tarball(files):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for rel, text in files.items():
                data = text.encode("utf-8") if isinstance(text, str) else text
                info = tarfile.TarInfo("KingVacua-Fixture-abc123/" + rel)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return buffer.getvalue()

    def test_canon_real_cadence_is_still_stale_without_new_runs(self):
        now = schedule_health.parse_time("2026-12-29T08:48:00Z")
        for cron, gap in (("1,31 * * * *", 30), ("9,24,39,54 * * * *", 15)):
            text = (
                "name: fixture\non:\n  schedule:\n    - cron: \"%s\"\n"
                "jobs:\n  run:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
                "    steps:\n      - run: echo ok\n" % cron
            )
            entries, errors = schedule_health._workflow_entries(
                "KingVacua/Fixture",
                {".github/workflows/check.yml": text.encode("utf-8")},
                [],
                now,
            )
            self.assertEqual(errors, [])
            entry = entries[0]
            self.assertEqual(entry["crons"][0]["gap_minutes"], gap)
            runs = self.run_list(
                ("2026-12-29T03:53:17Z", "success"),
                ("2026-12-29T03:16:08Z", "success"),
                ("2026-12-28T21:20:56Z", "success"),
                ("2026-12-28T20:43:40Z", "success"),
                ("2026-12-28T10:49:29Z", "success"),
            )
            record = schedule_health.classify_runs(entry, runs, now)
            self.assertEqual(record["observed_gap_minutes"], 37)
            self.assertEqual(record["stale_after_minutes"], 194)
            self.assertEqual(record["state"], "STALE")

    def test_self_heal_after_check_start_forgives_stale_once(self):
        workflow_text = (
            "name: fixture\non:\n  schedule:\n    - cron: \"*/30 * * * *\"\n"
            "jobs:\n  run:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
            "    steps:\n      - run: echo ok\n"
        )
        workflow = ".github/workflows/nightly.yml"
        healer = ".github/workflows/heal-schedules.yml"
        files = {workflow: workflow_text, healer: workflow_text}
        now = schedule_health.parse_time("2026-12-29T08:47:00Z")

        class HealClient:
            def __init__(self, heal_at, fresh=False):
                self.heal_at = heal_at
                self.fresh = fresh
                self.nightly_calls = 0

            def get_tarball(self, repo):
                return ScheduleHealthTest.make_tarball(files)

            def first_commit_date(self, repo, workflow_file):
                return None

            def list_runs(self, repo, workflow_file):
                if workflow_file == healer:
                    return ScheduleHealthTest.run_list((self.heal_at, "success"))
                self.nightly_calls += 1
                runs = [
                    ("2026-12-29T03:53:00Z", "success"),
                    ("2026-12-29T03:23:00Z", "success"),
                    ("2026-12-29T02:53:00Z", "success"),
                    ("2026-12-29T02:23:00Z", "success"),
                    ("2026-12-29T01:53:00Z", "success"),
                ]
                if self.fresh and self.nightly_calls > 1:
                    runs.insert(0, ("2026-12-29T08:47:30Z", "success"))
                return ScheduleHealthTest.run_list(*runs)

        def nightly(result):
            return [
                item for item in result["workflows"] if item["workflow"] == workflow
            ][0]

        before = schedule_health.scan_api_repo(
            "KingVacua/Fixture", HealClient("2026-12-29T08:40:00Z"), now=now
        )
        record = nightly(before)
        self.assertEqual(record["state"], "STALE")
        self.assertIsNone(record["self_heal_after_start"])

        forgiven = schedule_health.scan_api_repo(
            "KingVacua/Fixture", HealClient("2026-12-29T08:47:30Z"), now=now
        )
        record = nightly(forgiven)
        self.assertEqual(record["state"], "OK")
        self.assertIn("self-heal ran after the check started", record["reason"])
        self.assertIn("heal-schedules.yml at 2026-12-29T08:47:30Z", record["self_heal_after_start"])

        rechecked = schedule_health.scan_api_repo(
            "KingVacua/Fixture", HealClient("2026-12-29T08:47:30Z", fresh=True), now=now
        )
        record = nightly(rechecked)
        self.assertEqual(record["state"], "OK")
        self.assertIn("recheck shows OK", record["reason"])

    def gated_entry(self, state="gated", gate=True):
        header = "# Purpose: Fixture workflow for schedule health.\n# State: %s\n" % state
        if gate:
            header += "# Gate: vars.POLLING_ENABLED\n"
        text = (
            header
            + "name: gated\non:\n  schedule:\n    - cron: \"*/15 * * * *\"\n"
            + "permissions:\n  contents: read\njobs:\n  run:\n"
            + "    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
            + "    steps:\n      - run: echo ok\n"
        )
        now = schedule_health.parse_time("2026-12-25T07:00:00Z")
        entries, errors = schedule_health._workflow_entries(
            "KingVacua/Fixture",
            {".github/workflows/frequent.yml": text.encode("utf-8")},
            [],
            now,
        )
        self.assertEqual(errors, [])
        self.assertEqual(len(entries), 1)
        return entries[0], now

    @staticmethod
    def run_list(*pairs):
        return [
            {
                "id": index,
                "status": "completed",
                "conclusion": conclusion,
                "event": "schedule",
                "head_branch": "main",
                "created_at": when,
                "updated_at": when,
            }
            for index, (when, conclusion) in enumerate(pairs)
        ]

    def test_gated_workflow_with_old_skipped_run_is_ok(self):
        entry, now = self.gated_entry()
        runs = self.run_list(("2026-12-25T03:28:06Z", "skipped"))
        record = schedule_health.classify_runs(entry, runs, now)
        self.assertTrue(record["gated"])
        self.assertEqual(record["state"], "OK")
        self.assertIn("gated workflow", record["reason"])

    def test_gated_workflow_with_three_failures_still_fails(self):
        entry, now = self.gated_entry()
        runs = self.run_list(
            ("2026-12-25T03:28:06Z", "failure"),
            ("2026-12-25T03:18:06Z", "failure"),
            ("2026-12-25T03:08:06Z", "failure"),
        )
        record = schedule_health.classify_runs(entry, runs, now)
        self.assertEqual(record["state"], "FAILING")

    def test_live_workflow_with_old_skipped_run_is_still_stale(self):
        entry, now = self.gated_entry(state="live", gate=False)
        runs = self.run_list(("2026-12-25T03:28:06Z", "skipped"))
        record = schedule_health.classify_runs(entry, runs, now)
        self.assertFalse(record["gated"])
        self.assertEqual(record["state"], "STALE")

    def test_gated_workflow_without_a_gate_line_is_not_excused(self):
        entry, now = self.gated_entry(gate=False)
        runs = self.run_list(("2026-12-25T03:28:06Z", "skipped"))
        record = schedule_health.classify_runs(entry, runs, now)
        self.assertFalse(record["gated"])
        self.assertEqual(record["state"], "STALE")

    def test_grace_window_constants_are_not_widened(self):
        self.assertEqual(schedule_health.GRACE_MINUTES, 60)
        self.assertEqual(schedule_health.SHORT_GAP_GRACE_MINUTES, 120)
        self.assertEqual(schedule_health.SHORT_GAP_LIMIT_MINUTES, 60)
        self.assertEqual(schedule_health.stale_grace_minutes(15), 120)
        self.assertEqual(schedule_health.stale_grace_minutes(60), 120)
        self.assertEqual(schedule_health.stale_grace_minutes(61), 60)
        self.assertEqual(schedule_health.stale_threshold_minutes(15), 150)
        self.assertEqual(schedule_health.stale_threshold_minutes(60), 240)
        self.assertEqual(schedule_health.stale_threshold_minutes(61), 182)

    def known_failing_workflows(self):
        """Return the three known external FAILING workflows explained by K-208."""
        return [
            (
                "KingVacua/pre-push-audit",
                ".github/workflows/check-workflows.yml",
                "FAILING",
            ),
            (
                "KingVacua/pre-push-audit",
                ".github/workflows/customer-trial.yml",
                "FAILING",
            ),
            ("KingVacua/vacua-site", ".github/workflows/live-watch.yml", "FAILING"),
        ]

    def known_failing_results(self):
        """Return one synthetic P61 result per known FAILING workflow."""
        results = []
        for repo, workflow, state in self.known_failing_workflows():
            entry = {
                "repo": repo,
                "workflow": workflow,
                "line": 1,
                "crons": [{"cron": "0 0 * * *", "line": 1, "gap_minutes": 1440}],
            }
            record = schedule_health._base_record(entry)
            record["state"] = state
            record["reason"] = "last 3 runs all failed"
            results.append(
                {
                    "repo": repo,
                    "error": None,
                    "parse_errors": [],
                    "workflows": [record],
                    "api_errors": 0,
                }
            )
        return results

    def test_shipped_allowlist_explains_known_failing_workflows(self):
        entries, errors = schedule_health.load_allowlist(
            schedule_health.DEFAULT_ALLOWLIST
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            [(item["repo"], item["workflow"], item["state"]) for item in entries],
            self.known_failing_workflows(),
        )
        for item in entries:
            self.assertIn("K-208", item["reason"])
        report = schedule_health.build_report(
            self.known_failing_results(),
            allow_entries=entries,
            allow_errors=errors,
            allow_path=schedule_health.DEFAULT_ALLOWLIST,
        )
        self.assertEqual(schedule_health.report_exit_code(report), 0)
        self.assertEqual(report["summary"]["FAILING"], 0)
        self.assertEqual(report["summary"]["hidden_by_allowlist"], 3)
        self.assertEqual(report["summary"]["allowlist_errors"], 0)
        for item in report["repos"]:
            record = item["workflows"][0]
            self.assertEqual(record["state"], "FAILING")
            self.assertTrue(record["allowlisted"])

    def test_break_real_allowlist_dropped_entry_or_blank_reason_fails(self):
        with open(
            schedule_health.DEFAULT_ALLOWLIST, encoding="utf-8"
        ) as handle:
            shipped = json.load(handle)
        self.assertEqual(len(shipped["entries"]), 3)
        with tempfile.TemporaryDirectory() as tmp:
            dropped = os.path.join(tmp, "dropped.json")
            broken = dict(shipped)
            broken["entries"] = shipped["entries"][1:]
            with open(dropped, "w", encoding="utf-8") as handle:
                json.dump(broken, handle)
            entries, errors = schedule_health.load_allowlist(dropped)
            self.assertEqual(errors, [])
            report = schedule_health.build_report(
                self.known_failing_results(),
                allow_entries=entries,
                allow_errors=errors,
                allow_path=dropped,
            )
            self.assertEqual(schedule_health.report_exit_code(report), 1)
            self.assertEqual(report["summary"]["FAILING"], 1)
            self.assertEqual(report["summary"]["hidden_by_allowlist"], 2)
            blank = os.path.join(tmp, "blank.json")
            no_reason = json.loads(json.dumps(shipped))
            no_reason["entries"][0]["reason"] = ""
            with open(blank, "w", encoding="utf-8") as handle:
                json.dump(no_reason, handle)
            entries, errors = schedule_health.load_allowlist(blank)
            self.assertTrue(errors)
            self.assertIn("one-line reason is missing", errors[0]["message"])
            report = schedule_health.build_report(
                self.known_failing_results(),
                allow_entries=entries,
                allow_errors=errors,
                allow_path=blank,
            )
            self.assertEqual(schedule_health.report_exit_code(report), 1)

    def test_three_failures_in_a_row_fail(self):
        code, out, err, _client = self.run_main("failing")
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=FAILING", out)
        self.assertIn("last 3 runs all failed", out)
        self.assertIn("last_success=2026-12-20T11:05:00Z", out)
        self.assertIn("1 FAILING", out)
        payload = self.runs_json("failing")
        self.assertEqual(payload["repos"][0]["workflows"][0]["state"], "FAILING")

    def runs_json(self, case):
        code, out, err, _client = self.run_main(case, json_output=True)
        self.assertEqual(code, 1, out + err)
        return json.loads(out)

    def test_never_ran_fails(self):
        code, out, err, client = self.run_main("never_ran")
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=NEVER RAN", out)
        self.assertIn("last_run=-", out)
        self.assertIn("last_success=-", out)
        self.assertIn("1 NEVER RAN", out)
        self.assertIn("since the file first landed 2026-12-01T00:00:00Z", out)
        self.assertIn("last scheduled time was 2026-12-14T09:30:00Z", out)
        self.assertEqual(
            client.calls,
            [
                ("tarball", "KingVacua/Fixture"),
                ("runs", "KingVacua/Fixture", ".github/workflows/new.yml"),
                ("first_commit", "KingVacua/Fixture", ".github/workflows/new.yml"),
            ],
        )
        payload = self.runs_json("never_ran")
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["state"], "NEVER RAN")
        self.assertEqual(record["first_commit"], "2026-12-01T00:00:00Z")
        self.assertEqual(record["last_scheduled"], "2026-12-14T09:30:00Z")

    def test_weekly_workflow_not_due_is_ok_not_never_ran(self):
        code, out, err, client = self.run_main("weekly_not_due")
        self.assertEqual(code, 0, out + err)
        self.assertIn("state=OK", out)
        self.assertNotIn("state=NEVER RAN", out)
        self.assertIn("1 OK, 0 STALE, 0 FAILING, 0 NEVER RAN", out)
        self.assertEqual(
            client.calls,
            [
                ("tarball", "KingVacua/Fixture"),
                ("runs", "KingVacua/Fixture", ".github/workflows/weekly.yml"),
                ("first_commit", "KingVacua/Fixture", ".github/workflows/weekly.yml"),
            ],
        )
        payload = json.loads(self.run_main("weekly_not_due", json_output=True)[1])
        record = payload["repos"][0]["workflows"][0]
        self.assertEqual(record["state"], "OK")
        self.assertIn("has not passed yet", record["reason"])
        self.assertEqual(record["first_commit"], "2026-12-18T12:00:00Z")
        self.assertEqual(record["last_scheduled"], "2026-12-14T09:30:00Z")

    def test_allow_entry_with_no_reason_fails(self):
        code, out, err, _client = self.run_main(
            "stale",
            args=[
                "--repo",
                "KingVacua/Fixture",
                "--allow-list",
                allow_fixture("no_reason.json"),
            ],
        )
        self.assertEqual(code, 1, out + err)
        self.assertIn("allow-list entry KingVacua/Fixture .github/workflows/quiet.yml", out)
        self.assertIn("one-line reason is missing", out)
        self.assertIn("Allow-list hid 0 workflows.", out)
        self.assertNotIn("Traceback", out + err)
        payload = json.loads(
            self.run_main(
                "stale",
                args=[
                    "--repo",
                    "KingVacua/Fixture",
                    "--allow-list",
                    allow_fixture("no_reason.json"),
                ],
                json_output=True,
            )[1]
        )
        self.assertEqual(payload["summary"]["allowlist_errors"], 1)
        self.assertEqual(payload["summary"]["hidden_by_allowlist"], 0)

    def test_allow_entry_whose_job_is_healthy_fails(self):
        code, out, err, _client = self.run_main(
            "ok",
            args=[
                "--repo",
                "KingVacua/Fixture",
                "--allow-list",
                allow_fixture("healthy.json"),
            ],
        )
        self.assertEqual(code, 1, out + err)
        self.assertIn("allow-list entry KingVacua/Fixture .github/workflows/nightly.yml", out)
        self.assertIn("workflow now reports OK (healthy)", out)
        self.assertIn("remove the stale entry", out)
        self.assertIn("Allow-list hid 0 workflows.", out)
        payload = json.loads(
            self.run_main(
                "ok",
                args=[
                    "--repo",
                    "KingVacua/Fixture",
                    "--allow-list",
                    allow_fixture("healthy.json"),
                ],
                json_output=True,
            )[1]
        )
        self.assertEqual(payload["summary"]["allowlist_errors"], 1)
        self.assertEqual(payload["summary"]["hidden_by_allowlist"], 0)

    def test_allow_entry_whose_job_is_still_broken_passes_quietly(self):
        code, out, err, _client = self.run_main(
            "stale",
            args=[
                "--repo",
                "KingVacua/Fixture",
                "--allow-list",
                allow_fixture("broken.json"),
            ],
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("state=STALE", out)
        self.assertIn("0 STALE", out)
        self.assertIn("Allow-list hid 1 workflow:", out)
        self.assertIn("KingVacua/Fixture .github/workflows/quiet.yml STALE", out)
        self.assertIn("known quiet job", out)
        self.assertEqual(
            out.strip().splitlines()[-1],
            "Allow-list hid 1 workflow: KingVacua/Fixture .github/workflows/quiet.yml STALE reason='known quiet job'",
        )
        payload = json.loads(
            self.run_main(
                "stale",
                args=[
                    "--repo",
                    "KingVacua/Fixture",
                    "--allow-list",
                    allow_fixture("broken.json"),
                ],
                json_output=True,
            )[1]
        )
        self.assertEqual(payload["summary"]["hidden_by_allowlist"], 1)
        self.assertEqual(payload["summary"]["allowlist_errors"], 0)
        self.assertEqual(payload["summary"]["STALE"], 0)
        self.assertEqual(payload["allowlist"]["hidden"][0]["reason"], "known quiet job")
        record = payload["repos"][0]["workflows"][0]
        self.assertTrue(record["allowlisted"])
        self.assertEqual(record["allowlist_reason"], "known quiet job")

    def test_api_error_prints_plain_unknown_line_and_fails(self):
        code, out, err, _client = self.run_main("api_error")
        self.assertEqual(code, 1, out + err)
        self.assertIn("state=UNKNOWN", out)
        self.assertIn("HTTP 500", out)
        self.assertIn("1 scheduled workflows across 1 repositories", out)
        self.assertIn("1 UNKNOWN", out)
        self.assertNotIn("Traceback", out + err)
        payload = self.runs_json("api_error")
        self.assertEqual(payload["summary"]["UNKNOWN"], 1)
        self.assertEqual(payload["summary"]["api_errors"], 1)
        self.assertNotIn("Traceback", json.dumps(payload))

    def test_manual_only_workflow_is_excluded(self):
        code, out, err, client = self.run_main("manual_only")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("manual.yml", out)
        self.assertIn("0 scheduled workflows across 1 repositories", out)
        self.assertEqual(client.calls, [("tarball", "KingVacua/Fixture")])
        code, out, err, _client = self.run_main("manual_only", json_output=True)
        self.assertEqual(code, 0, out + err)
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["scheduled_workflows"], 0)
        self.assertEqual(payload["repos"][0]["parse_errors"], [])

    def test_unparsable_cron_is_a_plain_line_without_crash(self):
        code, out, err, client = self.run_main("unparsable_cron")
        self.assertEqual(code, 1, out + err)
        self.assertIn(
            "KingVacua/Fixture: P61 .github/workflows/bad.yml cannot parse workflow schedule:",
            out,
        )
        self.assertIn("bad step '0' in minute field", out)
        self.assertIn("state=OK", out)
        self.assertIn("1 scheduled workflows across 1 repositories: 1 OK", out)
        self.assertIn("1 parse errors", out)
        self.assertNotIn("Traceback", out + err)
        self.assertNotIn(("runs", "KingVacua/Fixture", ".github/workflows/bad.yml"), client.calls)
        payload = self.runs_json("unparsable_cron")
        self.assertEqual(payload["summary"]["parse_errors"], 1)

    def test_expected_gap_reuses_schedule_map_expansion(self):
        self.assertIs(schedule_health.schedule_map, schedule_map)
        now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
        with mock.patch.object(
            schedule_map, "parse_cron", wraps=schedule_map.parse_cron
        ) as parse_cron, mock.patch.object(
            schedule_map, "expand_field", wraps=schedule_map.expand_field
        ) as expand_field:
            self.assertEqual(schedule_health.expected_gap_minutes("9,24,39,54 * * * *", now), 15)
            self.assertEqual(schedule_health.expected_gap_minutes("57 */6 * * *", now), 360)
            self.assertEqual(schedule_health.expected_gap_minutes("57 3 * * *", now), 1440)
            self.assertEqual(schedule_health.expected_gap_minutes("40 6 * * 1", now), 10080)
            self.assertIn(
                schedule_health.expected_gap_minutes("7 4 1 * *", now),
                (43200, 44640),
            )
            self.assertEqual(schedule_health.expected_gap_minutes("0 0 1 1 *", now), 525600)
            self.assertEqual(
                schedule_health.last_scheduled_before("30 9 * * 1", now),
                dt.datetime(2026, 12, 14, 9, 30, tzinfo=dt.timezone.utc),
            )
            self.assertTrue(parse_cron.called)
            self.assertTrue(expand_field.called)
        with self.assertRaises(schedule_map.CronError):
            schedule_health.expected_gap_minutes("*/0 * * * *", now)

    def test_check_all_wires_p61(self):
        self.assertIn(("P61", "schedule_health.py"), check_all.RULE_SCRIPTS)
        fake = FixtureClient("stale")
        findings = check_all.check_repo(
            os.path.join(fixture_dir("stale"), "repo"),
            "KingVacua/Fixture",
            include_state=False,
            include_freshness=False,
            token="test-token",
            client=fake,
            now=fake.now,
        )
        p61 = [item for item in findings if item[2] == "P61"]
        self.assertTrue(p61, findings)
        self.assertIn("STALE", p61[0][3])
        self.assertIn(".github/workflows/quiet.yml", p61[0][0])


class ClientRequestTest(unittest.TestCase):
    def test_one_bounded_call_per_workflow_with_small_timeout_and_token_header(self):
        captured = []
        seen = {}

        def opener(request, timeout=10):
            captured.append((request, timeout))
            return Response(
                {
                    "workflow_runs": [
                        {
                            "id": 1,
                            "status": "completed",
                            "conclusion": "success",
                            "created_at": "2026-12-20T11:00:00Z",
                        }
                    ]
                }
            )

        client = schedule_health.Client("test-token", opener=opener)
        runs = client.list_runs("KingVacua/Orca", ".github/workflows/heartbeat.yml")
        self.assertEqual(client.calls, 1)
        self.assertEqual(len(captured), 1)
        request, timeout = captured[0]
        self.assertEqual(timeout, schedule_health.REQUEST_TIMEOUT)
        self.assertLessEqual(timeout, 10)
        url = request.full_url
        self.assertIn(
            "/repos/KingVacua/Orca/actions/workflows/.github%2Fworkflows%2Fheartbeat.yml/runs?",
            url,
        )
        self.assertIn("branch=main", url)
        self.assertIn("per_page=5", url)
        self.assertNotIn("page=2", url)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertNotIn("test-token", url)
        self.assertIsInstance(runs, list)

    def test_first_commit_lookup_is_one_bounded_cached_call(self):
        captured = []

        def opener(request, timeout=10):
            captured.append((request, timeout))
            return Response(
                [
                    {
                        "commit": {
                            "committer": {"date": "2026-12-18T12:00:00Z"},
                            "author": {"date": "2026-12-18T11:00:00Z"},
                        }
                    }
                ]
            )

        client = schedule_health.Client("test-token", opener=opener)
        first = client.first_commit_date("KingVacua/Orca", ".github/workflows/weekly.yml")
        second = client.first_commit_date("KingVacua/Orca", ".github/workflows/weekly.yml")
        self.assertEqual(first, second)
        self.assertEqual(first, schedule_health.parse_time("2026-12-18T12:00:00Z"))
        self.assertEqual(client.calls, 1)
        self.assertEqual(len(captured), 1)
        request, timeout = captured[0]
        self.assertLessEqual(timeout, schedule_health.REQUEST_TIMEOUT)
        url = request.full_url
        self.assertIn(
            "/repos/KingVacua/Orca/commits?",
            url,
        )
        self.assertIn("path=.github%2Fworkflows%2Fweekly.yml", url)
        self.assertIn("sha=main", url)
        self.assertIn("per_page=100", url)
        self.assertNotIn("page=2", url)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_short_retry_succeeds_and_final_failure_is_plain(self):
        attempts = []

        def opener(request, timeout=10):
            attempts.append(timeout)
            if len(attempts) == 1:
                raise urllib.error.HTTPError(
                    request.full_url, 500, "Server Error", {}, io.BytesIO(b"")
                )
            return Response({"workflow_runs": []})

        client = schedule_health.Client(
            "t", opener=opener, retry_attempts=2, retry_delay=0
        )
        self.assertEqual(client.list_runs("KingVacua/Orca", "heartbeat.yml"), [])
        self.assertEqual(client.calls, 2)
        self.assertEqual(attempts, [schedule_health.REQUEST_TIMEOUT, schedule_health.REQUEST_TIMEOUT])

        class Failing:
            def __call__(self, request, timeout=10):
                raise urllib.error.HTTPError(
                    request.full_url, 500, "Server Error", {}, io.BytesIO(b"")
                )

        client = schedule_health.Client(
            "t", opener=Failing(), retry_attempts=2, retry_delay=0
        )
        with self.assertRaises(schedule_health.ApiError) as caught:
            client.list_runs("KingVacua/Orca", "heartbeat.yml")
        self.assertEqual(client.calls, 2)
        self.assertIn("HTTP 500", str(caught.exception))

    def test_repeated_runs_with_same_input_are_stable_and_use_one_timestamp(self):
        class TickingDateTime(dt.datetime):
            ticks = 0

            @classmethod
            def now(cls, tz=None):
                TickingDateTime.ticks += 1
                moment = cls(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
                return moment + dt.timedelta(minutes=TickingDateTime.ticks)

        class Clock:
            datetime = TickingDateTime
            timedelta = dt.timedelta
            timezone = dt.timezone

        outputs = []
        for _ in range(3):
            TickingDateTime.ticks = 0
            client = FixtureClient("late_outside_grace")
            out = io.StringIO()
            with mock.patch.object(schedule_health, "dt", Clock):
                with contextlib.redirect_stdout(out):
                    code = schedule_health.main(
                        ["--repo", client.repo, "--json"], client=client
                    )
            self.assertEqual(TickingDateTime.ticks, 1)
            outputs.append((code, out.getvalue()))
        self.assertEqual(len(set(outputs)), 1)
        payload = json.loads(outputs[0][1])
        self.assertEqual(payload["generated_at"], "2026-12-20T12:01:00Z")
        self.assertEqual(payload["repos"][0]["workflows"][0]["state"], "STALE")

    def test_scan_timestamp_tolerance_rule(self):
        now = schedule_health.parse_time("2026-12-20T12:00:00Z")
        self.assertEqual(schedule_health.FUTURE_TOLERANCE_MINUTES, 1)
        self.assertFalse(
            schedule_health.beyond_future_tolerance(
                now + dt.timedelta(minutes=1), now
            )
        )
        self.assertTrue(
            schedule_health.beyond_future_tolerance(
                now + dt.timedelta(minutes=1, seconds=1), now
            )
        )
        self.assertFalse(schedule_health.is_stale_age(150, 150))
        self.assertTrue(schedule_health.is_stale_age(150.01, 150))

    def test_api_refusal_is_an_error_with_clear_message(self):
        class Refusing:
            def __call__(self, request, timeout=10):
                raise urllib.error.HTTPError(
                    request.full_url,
                    403,
                    "Forbidden",
                    {"x-ratelimit-remaining": "0"},
                    io.BytesIO(b""),
                )

        client = schedule_health.Client(
            "t", opener=Refusing(), retry_attempts=1, retry_delay=0
        )
        with self.assertRaises(schedule_health.ApiError) as caught:
            client.list_runs("KingVacua/Canon", ".github/workflows/heal-schedules.yml")
        message = str(caught.exception)
        self.assertIn("GitHub API refused the request", message)
        self.assertIn("HTTP 403", message)
        self.assertIn("not marked clean or stale", message)
        self.assertIn("x-ratelimit-remaining=0", message)


if __name__ == "__main__":
    unittest.main()
