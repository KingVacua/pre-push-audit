"""Tests for scripts/schedule_health_trend.py."""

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

import schedule_health_trend as trend  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 12, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/pre-push-audit"


class TrendClient:
    def __init__(self, runs=None, logs=None, error=None):
        self.runs = runs or []
        self.logs = logs or {}
        self.error = error
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        if self.error is not None:
            raise self.error
        if "/workflows/" in path and path.endswith("/runs?branch=main&created=%3E%3D2026-11-29T12%3A00%3A00Z&per_page=100&status=completed"):
            return {"workflow_runs": self.runs}
        if "/runs/" in path and path.endswith("/jobs?filter=latest&per_page=100"):
            run_id = int(path.split("/runs/")[1].split("/")[0])
            return {"jobs": [{"id": 9000 + run_id, "conclusion": "failure", "completed_at": "2026-12-28T12:00:00Z"}]}
        raise AssertionError("unexpected GET %s" % path)

    def download(self, path):
        self.paths.append(path)
        job_id = int(path.split("/jobs/")[1].split("/")[0])
        run_id = job_id - 9000
        if run_id not in self.logs:
            raise RuntimeError("HTTP 404 on GET %s" % path)
        return self.logs[run_id].encode("utf-8")


def run_entry(run_id, created, conclusion):
    stamp = created.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "id": run_id,
        "head_sha": "a" * 40,
        "name": "schedule health",
        "status": "completed",
        "conclusion": conclusion,
        "head_branch": "main",
        "created_at": stamp,
        "updated_at": stamp,
    }


class ScheduleHealthTrendTest(unittest.TestCase):
    def test_trend_counts_red_green_stale_items_and_recovery(self):
        red_time = NOW - dt.timedelta(days=2)
        green_time = red_time + dt.timedelta(minutes=12)
        runs = [
            run_entry(2, green_time, "success"),
            run_entry(1, red_time, "failure"),
            run_entry(3, NOW - dt.timedelta(days=1), "success"),
        ]
        logs = {1: "repo wf state=STALE reason='old'\nrepo wf2 state=STALE reason='old'\n"}
        client = TrendClient(runs, logs)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        md = os.path.join(temp.name, "trend.md")
        js = os.path.join(temp.name, "trend.json")
        summary = os.path.join(temp.name, "summary.txt")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = trend.main(
                ["--repo", REPO, "--write", md, "--json", js, "--summary", summary],
                client=client,
                now=NOW,
            )
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["runs_checked"], 3)
        self.assertEqual(report["green_runs"], 2)
        self.assertEqual(report["red_runs"], 1)
        self.assertEqual(report["stale_findings"], 2)
        self.assertEqual(report["recovered_reds"], 1)
        self.assertEqual(report["unrecovered_reds"], 0)
        self.assertEqual(report["red_details"][0]["recovery_minutes"], 12.0)
        self.assertEqual(report["days"], 30)
        self.assertTrue(client.paths[0].startswith("/repos/%s/actions/workflows/" % REPO))
        with open(md, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("# Schedule health trend (last 30 days)", markdown)
        self.assertIn("| Date (UTC) | Runs | Green | Red | STALE items | Recovered (median min) |", markdown)
        self.assertIn("| 2026-12-27 | 2 | 1 | 1 | 2 | 12.0 |", markdown)
        with open(summary, encoding="utf-8") as handle:
            self.assertIn("30-day schedule health trend for %s" % REPO, handle.read())
        self.assertIn("30-day schedule health trend", out.getvalue())

    def test_unrecovered_red_is_shown(self):
        runs = [run_entry(1, NOW - dt.timedelta(days=1), "failure")]
        client = TrendClient(runs, {1: "x state=STALE\n"})
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        js = os.path.join(temp.name, "trend.json")
        code = trend.main(
            ["--repo", REPO, "--json", js], client=client, now=NOW
        )
        self.assertEqual(code, 0)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["unrecovered_reds"], 1)
        self.assertEqual(report["recovered_reds"], 0)
        self.assertIn("unrecovered", trend.summary_text(report))

    def test_api_error_still_writes_report_and_exits_zero(self):
        client = TrendClient(error=RuntimeError("HTTP 403 on runs"))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        md = os.path.join(temp.name, "trend.md")
        js = os.path.join(temp.name, "trend.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = trend.main(
                ["--repo", REPO, "--write", md, "--json", js],
                client=client,
                now=NOW,
            )
        self.assertEqual(code, 0, out.getvalue())
        with open(md, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("Error: HTTP 403 on runs", markdown)
        self.assertIn("| _none_ | 0 | 0 | 0 | 0 | - |", markdown)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["error"], "HTTP 403 on runs")
        self.assertIn("Error: HTTP 403 on runs", out.getvalue())

    def test_missing_log_is_a_warning_not_a_crash(self):
        runs = [run_entry(1, NOW - dt.timedelta(days=1), "failure")]
        client = TrendClient(runs, logs={})
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        js = os.path.join(temp.name, "trend.json")
        code = trend.main(["--repo", REPO, "--json", js], client=client, now=NOW)
        self.assertEqual(code, 0)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["red_details"][0]["stale_items"], None)
        self.assertTrue(report["errors"])
        self.assertFalse(report["daily"][0]["stale_known"])


if __name__ == "__main__":
    unittest.main()
