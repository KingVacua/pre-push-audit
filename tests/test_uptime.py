#!/usr/bin/env python3
"""Unit tests for scripts/uptime.py. No network: a fake client stands in."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import uptime  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)


class Fake:
    """Records the calls it gets and returns canned answers."""

    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer or {}

    def get(self, path):
        self.calls.append(("GET", path, None))
        return self.answer.get(path)

    def post(self, path, data=None):
        self.calls.append(("POST", path, data))
        return {}

    def put(self, path, data):
        self.calls.append(("PUT", path, data))
        return {}


def run(name="heartbeat", conclusion="success", minutes_ago=5, run_id=99,
        path=".github/workflows/heartbeat.yml"):
    started = NOW - dt.timedelta(minutes=minutes_ago)
    return {
        "id": run_id,
        "name": name,
        "path": path,
        "head_sha": "abcdef1234567890",
        "conclusion": conclusion,
        "created_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def entry(period=360, requires=None, missing=None):
    return {
        "repo": "KingVacua/Orca",
        "workflows": [{
            "name": "heartbeat", "path": ".github/workflows/heartbeat.yml",
            "cron": "13 */6 * * *", "period_minutes": period,
            "requires": requires or [],
        }],
        "missing_secrets": missing or [],
    }


class WindowTest(unittest.TestCase):
    def test_winter_day_gives_08_to_09_utc(self):
        # 2026-01-15 is CST, UTC-6: 02:00-03:00 local is 08:00-09:00 UTC.
        start, end = uptime.local_day_range(
            dt.datetime(2026, 1, 15, 12, 0, tzinfo=dt.timezone.utc), "02:00-03:00", "America/Chicago"
        )
        self.assertEqual(start.hour, 8)
        self.assertEqual(end.hour, 9)
        self.assertEqual(uptime.window_label(start, end), "08:00-09:00 UTC")

    def test_summer_day_gives_07_to_08_utc(self):
        # 2026-07-15 is CDT, UTC-5: 02:00-03:00 local is 07:00-08:00 UTC.
        start, end = uptime.local_day_range(
            dt.datetime(2026, 7, 15, 12, 0, tzinfo=dt.timezone.utc), "02:00-03:00", "America/Chicago"
        )
        self.assertEqual(start.hour, 7)
        self.assertEqual(end.hour, 8)
        self.assertEqual(uptime.window_label(start, end), "07:00-08:00 UTC")

    def test_inside_and_outside_in_both_seasons(self):
        window, tz = "02:00-03:00", "America/Chicago"
        winter = dt.datetime(2026, 1, 15, 8, 30, tzinfo=dt.timezone.utc)
        summer = dt.datetime(2026, 7, 15, 7, 30, tzinfo=dt.timezone.utc)
        self.assertTrue(uptime.in_window(winter, window, tz))
        self.assertTrue(uptime.in_window(summer, window, tz))
        # 08:30 UTC is 03:30 CDT in summer, so it is outside the window.
        self.assertFalse(uptime.in_window(dt.datetime(2026, 7, 15, 8, 30, tzinfo=dt.timezone.utc), window, tz))
        self.assertFalse(uptime.in_window(dt.datetime(2026, 1, 15, 9, 0, tzinfo=dt.timezone.utc), window, tz))
        self.assertFalse(uptime.in_window(dt.datetime(2026, 1, 15, 7, 59, tzinfo=dt.timezone.utc), window, tz))

    def test_bad_window_is_loud(self):
        with self.assertRaises(ValueError):
            uptime.parse_window("2am")

    def test_bad_time_zone_is_loud(self):
        with self.assertRaises(ValueError):
            uptime.local_day_range(NOW, "02:00-03:00", "Mars/Olympus")


class CronTest(unittest.TestCase):
    def test_period_of_each_shape(self):
        self.assertEqual(uptime.period_minutes("13 */6 * * *", NOW), 360)
        self.assertEqual(uptime.period_minutes("2,17,32,47 * * * *", NOW), 15)
        self.assertEqual(uptime.period_minutes("23 3 * * *", NOW), 1440)

    def test_monthly_period(self):
        self.assertGreaterEqual(uptime.period_minutes("7 4 1 * *", NOW), 40000)


class AssessTest(unittest.TestCase):
    def test_newest_run_is_reported(self):
        report = uptime.assess(entry(), [run()], NOW)
        self.assertEqual(report["newest"]["conclusion"], "success")
        self.assertEqual(report["failed"], [])

    def test_failure_is_flagged(self):
        report = uptime.assess(entry(), [run(conclusion="failure")], NOW)
        self.assertEqual(len(report["failed"]), 1)
        self.assertEqual(report["failed"][0]["run_id"], 99)

    def test_quiet_workflow_is_late_after_twice_the_period(self):
        report = uptime.assess(entry(period=60), [run(minutes_ago=200)], NOW)
        self.assertEqual(len(report["late"]), 1)

    def test_missing_secret_skips_the_workflow(self):
        report = uptime.assess(entry(requires=["NOTION_TOKEN"], missing=["NOTION_TOKEN"]),
                               [run(conclusion="failure")], NOW)
        self.assertEqual(report["failed"], [])
        self.assertEqual(report["skipped"][0]["needs"], ["NOTION_TOKEN"])

    def test_no_run_is_late(self):
        report = uptime.assess(entry(), [], NOW)
        self.assertEqual(report["newest"], None)
        self.assertEqual(report["late"][0]["reason"], "no run on main")


class HealTest(unittest.TestCase):
    def test_one_rerun_and_never_twice(self):
        client = Fake()
        state = {"reruns": {}, "dispatches": {}}
        report = {"repo": "KingVacua/Orca", "failed": [{"workflow": "heartbeat", "run_id": 7}],
                  "late": [], "healed": []}
        self.assertEqual(uptime.heal(client, report, state, NOW), 1)
        report["healed"] = []
        self.assertEqual(uptime.heal(client, report, state, NOW), 0)
        self.assertEqual(len(client.calls), 1)
        self.assertIn("/actions/runs/7/rerun", client.calls[0][1])

    def test_late_workflow_gets_one_dispatch_per_day(self):
        client = Fake()
        state = {"reruns": {}, "dispatches": {}}
        report = {"repo": "KingVacua/Orca", "failed": [],
                  "late": [{"workflow": ".github/workflows/heartbeat.yml"}], "healed": []}
        self.assertEqual(uptime.heal(client, report, state, NOW), 1)
        report["healed"] = []
        self.assertEqual(uptime.heal(client, report, state, NOW), 0)
        self.assertIn("/actions/workflows/heartbeat.yml/dispatches", client.calls[0][1])

    def test_heals_are_capped(self):
        client = Fake()
        state = {"reruns": {}, "dispatches": {}}
        report = {"repo": "KingVacua/Orca", "healed": [],
                  "failed": [{"workflow": "w%d" % i, "run_id": i} for i in range(12)], "late": []}
        self.assertEqual(uptime.heal(client, report, state, NOW), uptime.MAX_HEALS_PER_RUN)


class HealthRunTest(unittest.TestCase):
    def test_maintenance_window_writes_but_never_heals(self):
        with tempfile.TemporaryDirectory() as workdir:
            out = os.path.join(workdir, "health.json")
            state = os.path.join(workdir, "heal.json")
            summary = os.path.join(workdir, "summary.md")
            client = Fake({"/repos/KingVacua/Orca/actions/runs?branch=main&per_page=30":
                           {"workflow_runs": [run(conclusion="failure")]}})
            # 08:30 UTC on 2026-12-14 is 02:30 in Chicago: inside the window.
            payload, limit = uptime.run_health(
                client, {"repos": [entry()]},
                dt.datetime(2026, 12, 14, 8, 30, tzinfo=dt.timezone.utc),
                "02:00-03:00", "America/Chicago",
                {"out": out, "state": state, "summary": summary},
            )
            self.assertTrue(payload["maintenance"])
            self.assertEqual(payload["window_utc"], "08:00-09:00 UTC")
            self.assertEqual(payload["window_tz"], "America/Chicago")
            self.assertFalse(limit)
            self.assertEqual(len(payload["repos"]), 1)
            self.assertEqual(payload["repos"][0]["healed"], [])
            self.assertEqual([call for call in client.calls if call[0] == "POST"], [])
            with open(out, encoding="utf-8") as handle:
                text = handle.read()
            json.loads(text)
            self.assertEqual(len([line for line in text.splitlines() if '"repo"' in line]), 1)


class StatusTest(unittest.TestCase):
    def test_file_changes_only_when_the_repos_change(self):
        with tempfile.TemporaryDirectory() as workdir:
            path = os.path.join(workdir, "health.json")
            first = {"window_local": "02:00-03:00", "window_tz": "America/Chicago",
                     "window_utc": "08:00-09:00 UTC", "maintenance": False,
                     "changed_at": "2026-12-14T12:00:00Z",
                     "repos": [{"repo": "KingVacua/Orca", "late": []}]}
            self.assertTrue(uptime.write_status(path, first))
            second = dict(first, changed_at="2026-12-14T12:15:00Z")
            self.assertFalse(uptime.write_status(path, second))
            with open(path, encoding="utf-8") as handle:
                self.assertIn("2026-12-14T12:00:00Z", handle.read())


class TableTest(unittest.TestCase):
    def test_reads_crons_and_secrets(self):
        with tempfile.TemporaryDirectory() as workdir:
            folder = os.path.join(workdir, "repo", ".github", "workflows")
            os.makedirs(folder)
            with open(os.path.join(folder, "keep.yml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: keep\non:\n  schedule:\n    - cron: '23 3 * * *'\n"
                    "env:\n  T: ${{ secrets.SOME_TOKEN }}\n"
                )
            table = uptime.build_table(os.path.dirname(os.path.dirname(os.path.dirname(folder))))
            self.assertEqual(len(table["repos"]), 1)
            workflow = table["repos"][0]["workflows"][0]
            self.assertEqual(workflow["cron"], "23 3 * * *")
            self.assertEqual(workflow["requires"], ["SOME_TOKEN"])
            self.assertEqual(workflow["period_minutes"], 1440)


class KeepaliveTest(unittest.TestCase):
    def test_first_line_then_idempotent(self):
        first = uptime.keepalive_text("", "2026-12-14")
        self.assertIn("- 2026-12-14 monthly keepalive", first)
        self.assertIsNone(uptime.keepalive_text(first, "2026-12-14"))
        second = uptime.keepalive_text(first, "2027-01-14")
        self.assertIn("2027-01-14", second)


if __name__ == "__main__":
    unittest.main()
