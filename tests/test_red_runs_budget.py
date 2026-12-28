"""Tests for the red-runs API request budget and jobs-call guards (K-153)."""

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

import red_runs  # noqa: E402

NOW = dt.datetime(2026, 12, 17, 10, 37, 6, tzinfo=dt.timezone.utc)
MAIN_SHA = "a" * 40
OTHER_SHA = "b" * 40
REPO = "KingVacua/Budget"
NEW_LOG = "Error: brand new check failed in widget parser\nProcess completed with exit code 1.\n"


def make_run(run_id, conclusion="failure"):
    return {
        "id": run_id,
        "name": "ci",
        "path": ".github/workflows/ci.yml",
        "event": "push",
        "head_branch": "work",
        "head_sha": OTHER_SHA,
        "status": "completed",
        "conclusion": conclusion,
        "created_at": "2026-12-16T10:00:00Z",
        "html_url": "https://github.com/%s/actions/runs/%s" % (REPO, run_id),
    }


def make_repo(run_ids, repo=REPO):
    return {
        "repo": repo,
        "main_head": MAIN_SHA,
        "runs": [make_run(run_id) for run_id in run_ids],
        "jobs": {
            str(run_id): [{"id": 9000 + run_id, "name": "checks", "conclusion": "failure"}]
            for run_id in run_ids
        },
        "logs": {str(9000 + run_id): NEW_LOG for run_id in run_ids},
    }


class TrackingClient(red_runs.FixtureClient):
    def __init__(self, folder):
        super().__init__(folder)
        self.paths = []

    def _get(self, path):
        self.paths.append(path)
        return super()._get(path)


class RedRunsBudgetTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def path(self, name):
        return os.path.join(self.temp.name, name)

    def make_fixture(self, repos):
        folder = self.path("fixture")
        os.makedirs(os.path.join(folder, "runs"))
        with open(os.path.join(folder, "repos.txt"), "w", encoding="utf-8") as handle:
            for repo in repos:
                handle.write(repo + "\n")
        for repo, data in repos.items():
            filename = os.path.join(folder, "runs", repo.replace("/", "__") + ".json")
            with open(filename, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
        return folder

    def make_config(self, request_cap=100, quota_floor=50):
        path = self.path("budget.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"request_cap": request_cap, "quota_floor": quota_floor}, handle)
        return path

    def invoke(self, fixture, client=None, config=None, write=True, extra=None):
        md = self.path("out.md")
        js = self.path("out.json")
        argv = [
            "--fixture",
            fixture,
            "--repos-file",
            os.path.join(fixture, "repos.txt"),
            "--budget-config",
            config or self.make_config(),
        ]
        if write:
            argv.extend(["--write", md, "--json", js])
        argv.extend(extra or [])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = red_runs.main(argv, client=client, now=NOW)
        return code, out.getvalue(), err.getvalue(), md, js

    def test_quota_floor_stop_writes_report_and_counts_skipped_runs(self):
        fixture = self.make_fixture({REPO: make_repo([7001, 7002, 7003])})
        client = TrackingClient(fixture)
        # Calls 1-4: main-head runs, main-head fallback and the two scope
        # queries. Calls 5-7: run 7001 jobs, quota-check log and collected log.
        # Call 8: run 7002 jobs.
        client.rate_limit_remaining_sequence = [500, 500, 500, 500, 500, 500, 500, 10]
        code, out, err, md, js = self.invoke(
            fixture,
            client=client,
            config=self.make_config(request_cap=100, quota_floor=50),
        )
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("No findings.", out)
        self.assertIn(
            "Skipped 2 runs for quota: remaining quota 10 is below floor 50.",
            out,
        )
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 1)
        self.assertEqual(report["runs_collected"], 3)
        self.assertEqual(report["included_runs"], 1)
        self.assertEqual(report["skipped_for_quota"], 2)
        self.assertEqual(report["quota_stop"]["requests"], 8)
        self.assertIn("below floor 50", report["quota_stop"]["reason"])
        with open(md, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("Skipped for quota budget: **2** runs", markdown)
        self.assertIn("7003", markdown)

    def test_request_cap_stop_writes_report_and_counts_skipped_runs(self):
        fixture = self.make_fixture({REPO: make_repo([7001, 7002, 7003])})
        client = TrackingClient(fixture)
        # Eight API calls finish run 7001; the cap stops before run 7002.
        code, out, err, md, js = self.invoke(
            fixture,
            client=client,
            config=self.make_config(request_cap=8, quota_floor=0),
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("Skipped 2 runs for quota: request cap reached (8 requests).", out)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 1)
        self.assertEqual(report["included_runs"], 1)
        self.assertEqual(report["skipped_for_quota"], 2)
        self.assertIn("request cap reached", report["quota_stop"]["reason"])

    def test_quota_floor_before_first_repo_exits_one_with_clear_error(self):
        fixture = self.make_fixture({REPO: make_repo([7001, 7002])})
        client = TrackingClient(fixture)
        client.rate_limit_remaining_sequence = [10]
        code, out, err, md, js = self.invoke(
            fixture,
            client=client,
            config=self.make_config(request_cap=100, quota_floor=50),
        )
        self.assertEqual(code, 1)
        self.assertIn(
            "quota budget stopped the audit before any repository was checked",
            err,
        )
        self.assertIn("below floor 50", err)
        self.assertNotIn("No findings.", out + err)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 0)
        self.assertEqual(report["skipped_for_quota"], 0)
        with open(md, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertNotIn("No findings.", markdown)

    def test_403_on_first_repo_still_exits_one_with_own_error_line(self):
        denied = "KingVacua/Denied"
        fixture = self.make_fixture(
            {
                denied: {
                    "repo": denied,
                    "api_error": {
                        "code": 403,
                        "message": "API rate limit exceeded",
                        "retry_after": 0,
                    },
                }
            }
        )
        code, out, err, md, js = self.invoke(
            fixture,
            config=self.make_config(request_cap=100, quota_floor=0),
        )
        self.assertEqual(code, 1)
        self.assertIn("HTTP 403", err)
        self.assertIn("Error:", err)
        self.assertNotIn("No findings.", out + err)
        self.assertFalse(os.path.exists(md))
        self.assertFalse(os.path.exists(js))

    def test_success_run_never_triggers_jobs_call_and_jobs_are_read_once(self):
        fixture = self.make_fixture(
            {
                REPO: {
                    "repo": REPO,
                    "main_head": MAIN_SHA,
                    "runs": [make_run(7001, conclusion="success"), make_run(7002)],
                    "jobs": {
                        "7002": [
                            {"id": 9702, "name": "checks", "conclusion": "failure"}
                        ]
                    },
                    "logs": {"9702": NEW_LOG},
                }
            }
        )
        client = TrackingClient(fixture)
        code, out, err, md, js = self.invoke(
            fixture,
            client=client,
            config=self.make_config(request_cap=100, quota_floor=0),
        )
        self.assertEqual(code, 0, out + err)
        jobs_paths = [path for path in client.paths if "/jobs" in path]
        self.assertEqual(len(jobs_paths), 1, jobs_paths)
        self.assertIn("/runs/7002/jobs", jobs_paths[0])
        self.assertFalse(any("/runs/7001/jobs" in path for path in client.paths))
        before = list(client.paths)
        self.assertEqual(
            red_runs.failed_jobs_of(
                client, REPO, {"id": 7001, "conclusion": "success"}
            ),
            [],
        )
        self.assertEqual(client.paths, before)


if __name__ == "__main__":
    unittest.main()
