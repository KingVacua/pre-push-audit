"""Tests for scripts/schedule_reliability.py."""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import schedule_reliability as sr  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, 0, tzinfo=dt.timezone.utc)


def workflow_text(name, cron):
    return (
        "# Purpose: Test schedule.\n"
        "# State: live\n"
        "name: %s\n"
        "on:\n"
        "  schedule:\n"
        "    - cron: '%s'\n"
        "  workflow_dispatch:\n"
        "jobs:\n"
        "  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo ok\n"
    ) % (name, cron)


def daily_runs(count, hour=0):
    """Return `count` daily runs ending on NOW's date, at the given UTC hour."""
    runs = []
    for index in range(count):
        moment = (NOW - dt.timedelta(days=index)).replace(hour=hour, minute=0, second=0, microsecond=0)
        runs.append(
            {
                "event": "schedule",
                "created_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "conclusion": "success",
            }
        )
    return list(reversed(runs))


class FakeClient:
    def __init__(self, repos, limit_after=None):
        self.repos = repos
        self.limit_after = limit_after
        self.runs_calls = 0
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos":
            raise AssertionError("unexpected API path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        data = self.repos[repo]
        if rest == "contents/.github/workflows":
            return [
                {"name": name, "path": ".github/workflows/" + name, "type": "file"}
                for name in sorted(data.get("workflows", {}))
            ]
        if rest.startswith("contents/.github/workflows/"):
            name = rest.split("/")[-1]
            text = data.get("workflows", {}).get(name)
            if text is None:
                raise sr.ApiError("HTTP 404 on GET %s" % path)
            import base64

            return {
                "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                "encoding": "base64",
            }
        if rest.startswith("actions/workflows/") and rest.endswith("/runs"):
            self.runs_calls += 1
            if self.limit_after is not None and self.runs_calls > self.limit_after:
                raise sr.LimitReached("GitHub API rate limit reached (HTTP 403, remaining 0)")
            filename = rest.split("/")[2]
            runs = data.get("runs", {}).get(filename, [])
            return {"total_count": len(runs), "workflow_runs": runs}
        raise AssertionError("unexpected API path: %s" % path)


class ScheduleReliabilityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.contract_path = os.path.join(self.tmp, "contract.json")
        with open(self.contract_path, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {"KingVacua/Alpha": {}}}, handle)
        self.contract = {"repos": {"KingVacua/Alpha": {}}}

    def measure(self, workflows, runs, limit_after=None):
        client = FakeClient(
            {"KingVacua/Alpha": {"workflows": workflows, "runs": runs}},
            limit_after=limit_after,
        )
        return sr.measure_contract(self.contract, client, NOW), client

    def test_workflow_that_ran_every_time_is_reliable(self):
        payload, _client = self.measure(
            {"daily.yml": workflow_text("daily", "0 0 * * *")},
            {"daily.yml": daily_runs(30)},
        )
        row = payload["workflows"][0]
        self.assertEqual(row["expected"], 30)
        self.assertEqual(row["actual"], 30)
        self.assertEqual(row["percent"], 100)
        self.assertEqual(row["longest_gap_minutes"], 1440)
        self.assertEqual(row["newest_gap_minutes"], 1440)
        self.assertEqual(row["verdict"], "reliable")

    def test_workflow_at_70_percent_is_late(self):
        payload, _client = self.measure(
            {"daily.yml": workflow_text("daily", "0 0 * * *")},
            {"daily.yml": daily_runs(21)},
        )
        row = payload["workflows"][0]
        self.assertEqual(row["expected"], 30)
        self.assertEqual(row["actual"], 21)
        self.assertEqual(row["percent"], 70)
        self.assertEqual(row["verdict"], "late")

    def test_workflow_at_20_percent_is_dropped(self):
        payload, _client = self.measure(
            {"daily.yml": workflow_text("daily", "0 0 * * *")},
            {"daily.yml": daily_runs(6)},
        )
        row = payload["workflows"][0]
        self.assertEqual(row["expected"], 30)
        self.assertEqual(row["actual"], 6)
        self.assertEqual(row["percent"], 20)
        self.assertEqual(row["verdict"], "dropped")

    def test_single_expected_run_is_no_data(self):
        runs = [
            {
                "event": "schedule",
                "created_at": "2026-12-01T00:00:00Z",
                "conclusion": "success",
            }
        ]
        payload, _client = self.measure(
            {"monthly.yml": workflow_text("monthly", "0 0 1 * *")},
            {"monthly.yml": runs},
        )
        row = payload["workflows"][0]
        self.assertEqual(row["expected"], 1)
        self.assertEqual(row["actual"], 1)
        self.assertEqual(row["verdict"], "no data")

    def test_single_missed_tick_is_not_dropped(self):
        self.assertEqual(sr.verdict_for(3, 2), "late")
        self.assertEqual(sr.verdict_for(2, 1), "no data")

    def test_rate_limit_prints_line_and_still_writes_table(self):
        workflows = {
            "a.yml": workflow_text("alpha", "0 0 * * *"),
            "b.yml": workflow_text("beta", "0 0 * * *"),
        }
        runs = {"a.yml": daily_runs(30), "b.yml": daily_runs(30)}
        client = FakeClient(
            {"KingVacua/Alpha": {"workflows": workflows, "runs": runs}},
            limit_after=1,
        )
        summary = os.path.join(self.tmp, "summary.md")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sr.main(
                ["--contract", self.contract_path, "--summary", summary],
                client=client,
                now=NOW,
            )
        self.assertEqual(code, 0, err.getvalue())
        text = out.getvalue()
        self.assertIn("Rate limit hit:", text)
        self.assertIn("| Repo | Workflow | Expected | Actual | Percent |", text)
        self.assertIn("KingVacua/Alpha | alpha", text)
        self.assertIn("Missing: KingVacua/Alpha/beta.", text)
        with open(summary, encoding="utf-8") as handle:
            summary_text = handle.read()
        self.assertIn("Rate limit hit:", summary_text)
        self.assertIn("KingVacua/Alpha | alpha", summary_text)

    def test_worst_ten_are_ordered_correctly(self):
        records = []
        for percent in (10, 20, 30, 40, 45, 49):
            records.append(
                {"repo": "r", "workflow": "d%d" % percent, "percent": percent, "verdict": "dropped"}
            )
        for percent in (50, 70, 89):
            records.append(
                {"repo": "r", "workflow": "l%d" % percent, "percent": percent, "verdict": "late"}
            )
        records.append({"repo": "r", "workflow": "none", "percent": 0, "verdict": "no data"})
        records.append({"repo": "r", "workflow": "ok90", "percent": 90, "verdict": "reliable"})
        records.append({"repo": "r", "workflow": "ok100", "percent": 100, "verdict": "reliable"})
        worst = sr.worst_workflows(records, 10)
        self.assertEqual(len(worst), 10)
        self.assertEqual([row["percent"] for row in worst[:6]], [10, 20, 30, 40, 45, 49])
        self.assertEqual([row["percent"] for row in worst[6:9]], [50, 70, 89])
        self.assertEqual(worst[9]["verdict"], "no data")
        self.assertNotIn("ok90", [row["workflow"] for row in worst])
        section = sr.render_section({"window_days": 30, "workflows": records, "total": sr.total_of(records)})
        self.assertIn("## Schedules", section)
        self.assertLess(section.index("d10"), section.index("d20"))
        self.assertNotIn("ok90", section)


if __name__ == "__main__":
    unittest.main()
