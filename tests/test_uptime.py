#!/usr/bin/env python3
"""Unit tests for scripts/uptime.py: the combined report, read without a token."""

import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import uptime  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)
CONTRACT = {"schema_version": 1, "repos": {"KingVacua/Orca": {}, "KingVacua/automations": {}}}


def answer(payload, status=200):
    """A fake urlopen that returns this JSON body."""

    def opener(request, timeout=30):
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "no", {}, None)
        return contextlib.closing(io.BytesIO(json.dumps(payload).encode()))

    return opener


def status_file(repo, failed=0, healed=0):
    return {
        "schema_version": 1,
        "repo": repo,
        "repos": [{
            "repo": repo,
            "checked_at": "2026-12-14T11:45:00Z",
            "maintenance": False,
            "newest": {"workflow": "x", "sha": "abc1234", "conclusion": "success"},
            "failed": [{"workflow": "x", "run_id": 1}] * failed,
            "late": [],
            "healed": [{"workflow": "x", "action": "rerun"}] * healed,
            "skipped": [],
        }],
    }


class WindowTest(unittest.TestCase):
    def test_the_window_is_one_hour_of_the_local_day(self):
        start, end = uptime.local_day_range(NOW, "02:00-03:00", "America/Chicago")
        self.assertEqual(uptime.window_label(start, end), "08:00-09:00 UTC")

    def test_inside_and_outside_the_window(self):
        inside = dt.datetime(2026, 12, 14, 8, 30, tzinfo=dt.timezone.utc)
        self.assertTrue(uptime.in_window(inside, "02:00-03:00", "America/Chicago"))
        self.assertFalse(uptime.in_window(NOW, "02:00-03:00", "America/Chicago"))

    def test_a_bad_window_is_refused(self):
        with self.assertRaises(ValueError):
            uptime.parse_window("2 to 3")


class TableTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def write(self, repo, name, body):
        folder = os.path.join(self.root, repo, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent(body))

    def test_only_scheduled_workflows_are_listed(self):
        self.write("Orca", "heartbeat.yml", """
            name: Apollyon heartbeat
            on:
              schedule:
                - cron: '13 */6 * * *'
            jobs:
              a:
                runs-on: ubuntu-latest
                steps:
                  - run: echo ok
            """)
        self.write("Orca", "ci.yml", """
            name: ci
            on: [push]
            jobs:
              a:
                runs-on: ubuntu-latest
                steps:
                  - run: echo ok
            """)
        table = uptime.build_table(self.root, now=NOW)
        self.assertEqual(len(table["repos"]), 1)
        self.assertEqual(table["repos"][0]["repo"], "KingVacua/Orca")
        self.assertEqual(len(table["repos"][0]["workflows"]), 1)
        self.assertEqual(table["repos"][0]["workflows"][0]["period_minutes"], 360)

    def test_the_hand_edited_plan_survives_a_rebuild(self):
        self.write("Orca", "heartbeat.yml", """
            name: h
            on:
              schedule:
                - cron: '13 */6 * * *'
            jobs:
              a:
                runs-on: ubuntu-latest
                steps:
                  - run: echo ok
            """)
        old = {"repos": [{"repo": "KingVacua/Orca", "self_check": {"cron": "9,24,39,54 * * * *"}}]}
        fresh = uptime.keep_plans(old, uptime.build_table(self.root, now=NOW))
        self.assertEqual(fresh["repos"][0]["self_check"]["cron"], "9,24,39,54 * * * *")


class ReportTest(unittest.TestCase):
    def test_a_repo_with_a_status_file_is_read(self):
        row = uptime.fetch_status("KingVacua/Orca", opener=answer(status_file("KingVacua/Orca")))
        self.assertEqual(row["state"], "ok")
        self.assertEqual(row["newest"]["conclusion"], "success")

    def test_a_missing_status_file_is_named_not_failed(self):
        row = uptime.fetch_status("KingVacua/Orca", opener=answer({}, status=404))
        self.assertEqual(row["state"], "missing")
        self.assertIn("status/health.json", row["reason"])
        self.assertIn("status branch", row["reason"])

    def test_the_status_file_is_read_from_the_status_branch(self):
        seen = []

        def opener(request, timeout=30):
            seen.append(request.full_url)
            return contextlib.closing(io.BytesIO(json.dumps(status_file("KingVacua/Orca")).encode()))

        row = uptime.fetch_status("KingVacua/Orca", opener=opener)
        self.assertEqual(row["state"], "ok")
        self.assertTrue(seen[0].startswith("https://raw.githubusercontent.com/KingVacua/Orca/status/"))
        self.assertIn("/status/status/health.json", seen[0])

    def test_an_unreadable_status_file_is_named(self):
        def opener(request, timeout=30):
            return contextlib.closing(io.BytesIO(b"not json"))

        row = uptime.fetch_status("KingVacua/Orca", opener=opener)
        self.assertEqual(row["state"], "unreadable")
        self.assertIn("not JSON", row["reason"])

    def test_a_status_file_without_repos_is_unreadable(self):
        row = uptime.fetch_status("KingVacua/Orca", opener=answer({"schema_version": 1}))
        self.assertEqual(row["state"], "unreadable")

    def test_a_network_error_is_a_report_line(self):
        def opener(request, timeout=30):
            raise OSError("no route to host")

        row = uptime.fetch_status("KingVacua/Orca", opener=opener)
        self.assertEqual(row["state"], "unreadable")
        self.assertIn("no route", row["reason"])

    def test_the_report_lists_every_repo_in_the_contract(self):
        payload = uptime.build_report(CONTRACT, NOW, "02:00-03:00", "America/Chicago",
                                      opener=answer(status_file("KingVacua/Orca")))
        self.assertEqual([row["repo"] for row in payload["repos"]],
                         ["KingVacua/Orca", "KingVacua/automations"])
        text = uptime.summary_text(payload)
        self.assertIn("Repositories in the contract: 2", text)
        self.assertIn("missing: 0", text)

    def test_the_summary_names_a_missing_file(self):
        def opener(request, timeout=30):
            raise urllib.error.HTTPError(request.full_url, 404, "no", {}, None)

        payload = uptime.build_report(CONTRACT, NOW, "02:00-03:00", "America/Chicago", opener=opener)
        text = uptime.summary_text(payload)
        self.assertIn("missing: 2", text)
        self.assertIn("no status file: KingVacua/Orca", text)

    def test_the_report_is_written_as_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "status", "health-report.json")
            payload = uptime.build_report(CONTRACT, NOW, "02:00-03:00", "America/Chicago",
                                          opener=answer(status_file("KingVacua/Orca")))
            uptime.write_report(path, payload)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(len(json.load(handle)["repos"]), 2)


class NoTokenTest(unittest.TestCase):
    def test_the_script_never_reads_a_secret(self):
        with open(os.path.join(HERE, "..", "scripts", "uptime.py"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("UPTIME_TOKEN", text)
        self.assertNotIn("Authorization", text)


if __name__ == "__main__":
    unittest.main()
