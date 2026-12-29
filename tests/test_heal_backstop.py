#!/usr/bin/env python3
"""Tests for the heal schedule backstop and stale workflow dispatch (K-166, K-169)."""

import contextlib
import datetime as dt
import io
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

import dispatch_heal_schedule  # noqa: E402
import github_request  # noqa: E402
import heal_missed_schedules  # noqa: E402
import check_shared_drift  # noqa: E402
import workflow_text  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
TEMPLATE = os.path.join(ROOT, "templates", "heal-backstop.yml")
NOW = dt.datetime(2026, 12, 29, 12, 0, tzinfo=dt.timezone.utc)

CRON_FOR_PERIOD = {
    5: "0,5,10,15,20,25,30,35,40,45,50,55 * * * *",
    6: "4,10,16,22,28,34,40,46,52,58 * * * *",
    15: "4,19,34,49 * * * *",
    30: "0,30 * * * *",
    360: "0 0,6,12,18 * * *",
    1440: "0 0 * * *",
    10080: "0 0 * * 1",
}

REPO_WORKFLOWS = {
    "KingVacua/VacuaInterval-Canon": {
        "cron": "0,5,10,15,20,25,30,35,40,45,50,55 * * * *",
        "period": 5,
        "stale": ("self-check.yml", 40),
        "fresh": "heal-schedules.yml",
        "no_runs": "alert-guard.yml",
        "workflows": [
            ("alert-guard.yml", "Alert guard", 10080),
            ("heal-backstop.yml", "heal schedule backstop", 5),
            ("heal-schedules.yml", "heal missed schedules", 30),
            ("self-check.yml", "self-check", 15),
        ],
    },
    "KingVacua/vacua-site": {
        "cron": "4,10,16,22,28,34,40,46,52,58 * * * *",
        "period": 6,
        "stale": ("live-watch.yml", 144),
        "fresh": "audit-poll.yml",
        "no_runs": "tech-problems.yml",
        "workflows": [
            ("alert-guard.yml", "Alert guard", 10080),
            ("audit-poll.yml", "audit poll", 15),
            ("cutover.yml", "cutover", 360),
            ("fix-library-stale.yml", "fix library stale", 1440),
            ("fix-library-sync.yml", "fix library sync", 1440),
            ("heal-backstop.yml", "heal schedule backstop", 6),
            ("heal-schedules.yml", "heal missed schedules", 30),
            ("launch-readiness.yml", "launch readiness", 1440),
            ("live-watch.yml", "live watch", 15),
            ("owner-digest.yml", "owner digest", 1440),
            ("retention.yml", "retention", 1440),
            ("services-live.yml", "services live", 30),
            ("site-self-check.yml", "site self check", 10080),
            ("store-backup.yml", "store backup", 1440),
            ("store-integrity.yml", "store integrity", 1440),
            ("tech-problems.yml", "tech problems", 30),
        ],
    },
    "KingVacua/Orca": {
        "cron": "2,8,14,20,26,32,38,44,50,56 * * * *",
        "period": 5,
        "stale": ("heartbeat.yml", 750),
        "fresh": "self-check.yml",
        "no_runs": "alert-guard.yml",
        "workflows": [
            ("alert-guard.yml", "Alert guard", 10080),
            ("heal-backstop.yml", "heal schedule backstop", 5),
            ("heal-schedules.yml", "heal missed schedules", 30),
            ("heartbeat.yml", "heartbeat", 360),
            ("self-check.yml", "self-check", 15),
        ],
    },
    "KingVacua/vacua-bridge": {
        "cron": "3,8,13,18,23,28,33,38,43,48,53,58 * * * *",
        "period": 5,
        "stale": ("self-check.yml", 40),
        "fresh": "heal-schedules.yml",
        "no_runs": "alert-guard.yml",
        "workflows": [
            ("alert-guard.yml", "Alert guard", 10080),
            ("heal-backstop.yml", "heal schedule backstop", 5),
            ("heal-schedules.yml", "heal missed schedules", 30),
            ("self-check.yml", "self-check", 15),
        ],
    },
}


class Response:
    def __init__(self, status=204):
        self.status = status
        self.data = b""

    def read(self, size=None):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeClient:
    def __init__(self, runs_by_file=None, issues=None, unreadable=False):
        self.calls = []
        self.dispatches = []
        self.issue_posts = []
        self.patches = []
        self.runs_by_file = runs_by_file or {}
        self.issues = list(issues or [])
        self.unreadable = unreadable
        self._next = 500

    def get(self, path):
        self.calls.append(("GET", path))
        if self.unreadable:
            raise RuntimeError("HTTP 403 rate limit")
        if "/issues?" in path:
            return [dict(item) for item in self.issues if "pull_request" not in item]
        decoded = urllib.parse.unquote(path)
        for filename, runs in self.runs_by_file.items():
            if "/actions/workflows/%s/runs" % filename in decoded:
                if isinstance(runs, Exception):
                    raise runs
                return {"workflow_runs": list(runs)}
        return {"workflow_runs": []}

    def post(self, path, data=None):
        self.calls.append(("POST", path, data))
        if path.endswith("/dispatches"):
            self.dispatches.append((path, data))
            return {}
        if "/comments" in path:
            raise AssertionError("the backstop must never write a comment: %s" % path)
        if "/issues" in path:
            self.issue_posts.append((path, data))
            issue = {
                "number": self._next,
                "title": data.get("title"),
                "body": data.get("body"),
                "state": "open",
            }
            self._next += 1
            self.issues.append(issue)
            return issue
        raise AssertionError("unexpected POST path: %s" % path)

    def patch(self, path, data=None):
        self.calls.append(("PATCH", path, data))
        self.patches.append((path, data))
        number = int(path.rsplit("/", 1)[-1])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(data)
                return issue
        raise AssertionError("no issue #%s to update" % number)


def completed_run(minutes_ago, now=NOW, conclusion="success", run_id=7):
    stamp = (now - dt.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": conclusion,
            "created_at": stamp,
            "updated_at": stamp,
        }
    ]


def fake_workflows(repo):
    config = REPO_WORKFLOWS[repo]
    return [
        {
            "name": name,
            "file": filename,
            "path": ".github/workflows/" + filename,
            "crons": [CRON_FOR_PERIOD[period]],
            "period_minutes": period,
            "dispatchable": True,
            "parked": False,
        }
        for filename, name, period in config["workflows"]
    ]


class HealBackstopTest(unittest.TestCase):
    def test_check_workflows_backstop_job_dispatches_stale_workflows(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            doc = workflow_text.load_yaml(handle.read())
        triggers = doc.data.get("on")
        self.assertIsInstance(triggers, dict)
        self.assertIn("push", triggers)
        self.assertIn("schedule", triggers)
        jobs = doc.data.get("jobs")
        self.assertIn("heal-backstop", jobs)
        job = jobs["heal-backstop"]
        permissions = job.get("permissions", {})
        self.assertEqual(permissions.get("actions"), "write")
        self.assertEqual(permissions.get("issues"), "write")
        runs = "\n".join(workflow_text.run_text(step) for step in job.get("steps") or [])
        self.assertIn("scripts/dispatch_heal_schedule.py", runs)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', runs)
        self.assertIn("github.event_name != 'pull_request'", str(job.get("if")))

    def test_dropped_heal_schedule_still_gets_dispatched_from_check_workflows_backstop(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            doc = workflow_text.load_yaml(handle.read())
        triggers = doc.data.get("on")
        self.assertIsInstance(triggers, dict)
        self.assertIn("push", triggers)
        self.assertIn("schedule", triggers)
        jobs = doc.data.get("jobs")
        self.assertIn("heal-backstop", jobs)
        job = jobs["heal-backstop"]
        permissions = job.get("permissions", {})
        self.assertEqual(permissions.get("actions"), "write")
        self.assertEqual(permissions.get("issues"), "write")
        runs = "\n".join(workflow_text.run_text(step) for step in job.get("steps") or [])
        self.assertIn("scripts/dispatch_heal_schedule.py", runs)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', runs)
        self.assertIn("github.event_name != 'pull_request'", str(job.get("if")))

        # The high-frequency heal-schedules schedule can be dropped and have
        # no run at all. The check-workflows backstop must still dispatch it.
        workflows = [
            {
                "name": "heal missed schedules",
                "file": "heal-schedules.yml",
                "path": ".github/workflows/heal-schedules.yml",
                "crons": ["1,31 * * * *"],
                "period_minutes": 30,
                "dispatchable": True,
                "parked": False,
            }
        ]
        client = FakeClient({"heal-schedules.yml": completed_run(90)})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = dispatch_heal_schedule.run_backstop(
                "KingVacua/pre-push-audit", workflows, client, now=NOW
            )
        text = out.getvalue()
        self.assertEqual(result["code"], 0, text)
        self.assertEqual(len(client.dispatches), 1, text)
        path, data = client.dispatches[0]
        self.assertIn(
            "/repos/KingVacua/pre-push-audit/actions/workflows/"
            "heal-schedules.yml/dispatches",
            path,
        )
        self.assertEqual(data, {"ref": "main"})
        self.assertIn("dispatched heal-schedules.yml", text)

    def test_dispatch_retries_403_and_fails_loud_after_retries(self):
        calls = []
        sleeps = []

        def opener(request, timeout=30):
            calls.append(request.full_url)
            raise urllib.error.HTTPError(
                request.full_url,
                403,
                "Forbidden",
                {"x-ratelimit-remaining": "0", "retry-after": "0"},
                io.BytesIO(b'{"message": "rate limit"}'),
            )

        env = {"GITHUB_TOKEN": "test-token", "GH_TOKEN": "test-token"}
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch("time.sleep", sleeps.append):
                with self.assertRaises(dispatch_heal_schedule.DispatchError) as caught:
                    dispatch_heal_schedule.dispatch(
                        "KingVacua/pre-push-audit", opener=opener
                    )
        self.assertEqual(len(calls), github_request.DEFAULT_ATTEMPTS)
        self.assertIn("HTTP 403", str(caught.exception))
        self.assertIn("x-ratelimit-remaining=0", str(caught.exception))

    def test_backstop_template_is_short_cadence_and_dispatches_stale_workflows(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            doc = workflow_text.load_yaml(handle.read())
        triggers = doc.data.get("on")
        self.assertIsInstance(triggers, dict)
        self.assertIn("push", triggers)
        self.assertIn("schedule", triggers)
        self.assertIn("workflow_dispatch", triggers)
        crons = [item["cron"] for item in triggers["schedule"]]
        self.assertEqual(crons, ["1,11,21,31,41,51 * * * *"])
        jobs = doc.data.get("jobs")
        self.assertIn("backstop", jobs)
        job = jobs["backstop"]
        permissions = job.get("permissions", {})
        self.assertEqual(permissions.get("contents"), "read")
        self.assertEqual(permissions.get("actions"), "write")
        self.assertEqual(permissions.get("issues"), "write")
        runs = "\n".join(workflow_text.run_text(step) for step in job.get("steps") or [])
        self.assertIn("scripts/dispatch_heal_schedule.py", runs)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', runs)
        self.assertNotIn("pull_request", triggers)

    def _exercise_repo(self, repo):
        config = REPO_WORKFLOWS[repo]
        shortest = min(
            period
            for filename, _name, period in config["workflows"]
            if filename != "heal-backstop.yml"
        )
        backstop_period = heal_missed_schedules.period_minutes(config["cron"], NOW)
        self.assertLessEqual(backstop_period, shortest / 2.0)
        with open(TEMPLATE, encoding="utf-8") as handle:
            template_doc = workflow_text.load_yaml(handle.read())
        template_cron = template_doc.data["on"]["schedule"][0]["cron"]
        self.assertFalse(
            check_shared_drift._minute_set(config["cron"].split()[0])
            & check_shared_drift._minute_set(template_cron.split()[0])
        )
        workflows = fake_workflows(repo)
        self.assertEqual(
            sorted(item["file"] for item in workflows),
            sorted(filename for filename, _name, _period in config["workflows"]),
        )

        stale_file, stale_age = config["stale"]
        fresh_file = config["fresh"]
        no_runs_file = config["no_runs"]
        runs = {}
        for item in workflows:
            filename = item["file"]
            gap = item["period_minutes"]
            if filename == stale_file:
                runs[filename] = completed_run(stale_age)
            elif filename == fresh_file:
                runs[filename] = completed_run(2 * gap - 1)
            elif filename == no_runs_file:
                runs[filename] = []
            elif filename == "heal-backstop.yml":
                runs[filename] = completed_run(1)
            else:
                runs[filename] = completed_run(1)
        stale_gap = next(
            gap for filename, _name, gap in config["workflows"] if filename == stale_file
        )

        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        summary_path = os.path.join(temp_dir.name, "summary.md")
        client = FakeClient(runs)
        out = io.StringIO()
        with mock.patch.dict(
            os.environ, {"GITHUB_STEP_SUMMARY": summary_path}, clear=False
        ):
            with contextlib.redirect_stdout(out):
                result = dispatch_heal_schedule.run_backstop(
                    repo, workflows, client, now=NOW
                )
        text = out.getvalue()
        self.assertEqual(result["code"], 0, text)
        self.assertEqual(len(client.dispatches), 1, text)
        path, data = client.dispatches[0]
        self.assertIn(stale_file, path)
        self.assertEqual(data, {"ref": "main"})
        self.assertIn("dispatched " + stale_file, text)
        self.assertNotIn("dispatched " + fresh_file, text)
        self.assertNotIn("dispatched " + no_runs_file, text)
        self.assertIn("no completed run on main yet", text)
        self.assertEqual(len(result["dispatched"]), 1)

        with open(summary_path, encoding="utf-8") as handle:
            summary = handle.read()
        self.assertEqual(summary.count("last run age"), 1, summary)
        self.assertIn(repo, summary)
        self.assertIn(stale_file, summary)
        self.assertIn(dispatch_heal_schedule._duration(stale_age), summary)
        self.assertIn(dispatch_heal_schedule._duration(stale_gap), summary)

        self.assertEqual(len(client.issue_posts), 1, text)
        title = client.issue_posts[0][1]["title"]
        body = client.issue_posts[0][1]["body"]
        self.assertEqual(title, "Schedule drift dispatch")
        self.assertIn(dispatch_heal_schedule.ISSUE_MARKER, body)
        self.assertIn(repo, body)
        self.assertIn(stale_file, body)
        self.assertEqual(len(client.issues), 1)

        # A repository it cannot read is reported and does not fail the run.
        broken = FakeClient(runs, unreadable=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            broken_result = dispatch_heal_schedule.run_backstop(
                repo, workflows, broken, now=NOW
            )
        broken_text = out.getvalue()
        self.assertEqual(broken_result["code"], 0, broken_text)
        self.assertIn("cannot read repository", broken_text)
        self.assertIn(repo, broken_text)
        self.assertEqual(broken.dispatches, [])
        self.assertEqual(broken.issue_posts, [])
        return config

    def test_vacua_interval_canon_backstop_dispatches_only_stale_workflow(self):
        self._exercise_repo("KingVacua/VacuaInterval-Canon")

    def test_vacua_site_backstop_dispatches_only_stale_workflow(self):
        self._exercise_repo("KingVacua/vacua-site")

    def test_orca_backstop_dispatches_only_stale_workflow(self):
        self._exercise_repo("KingVacua/Orca")

    def test_vacua_bridge_backstop_dispatches_only_stale_workflow(self):
        self._exercise_repo("KingVacua/vacua-bridge")

    def test_backstop_updates_one_issue_in_place_and_never_comments(self):
        repo = "KingVacua/vacua-site"
        config = REPO_WORKFLOWS[repo]
        workflows = fake_workflows(repo)
        stale_file, stale_age = config["stale"]
        runs = {
            item["file"]: (
                completed_run(stale_age)
                if item["file"] == stale_file
                else completed_run(1)
            )
            for item in workflows
        }
        for state in ("open", "closed"):
            existing = {
                "number": 12,
                "title": "Schedule drift dispatch",
                "body": "old body",
                "state": state,
            }
            client = FakeClient(runs, issues=[existing])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                result = dispatch_heal_schedule.run_backstop(
                    repo, workflows, client, now=NOW
                )
            self.assertEqual(result["code"], 0, out.getvalue())
            self.assertEqual(client.issue_posts, [], out.getvalue())
            self.assertEqual(len(client.patches), 1, out.getvalue())
            path, payload = client.patches[0]
            self.assertEqual(path, "/repos/%s/issues/12" % repo)
            self.assertIn(stale_file, payload["body"])
            if state == "closed":
                self.assertEqual(payload.get("state"), "open")
                self.assertIn("reopened", out.getvalue())
            else:
                self.assertNotIn("state", payload)
                self.assertIn("updated", out.getvalue())
            self.assertEqual(len(client.issues), 1)
            for method, call_path, *_rest in client.calls:
                self.assertNotIn("/comments", call_path)

    def test_backstop_fails_on_bad_hand_listed_gap_without_dispatch(self):
        repo = "KingVacua/Orca"
        valid = {
            "name": "self-check",
            "file": "self-check.yml",
            "path": ".github/workflows/self-check.yml",
            "crons": ["4,19,34,49 * * * *"],
            "period_minutes": 15,
            "dispatchable": True,
            "parked": False,
        }
        cases = (
            ("missing", lambda item: item.pop("period_minutes")),
            ("unparseable", lambda item: item.update(period_minutes="fifteen")),
            ("differs", lambda item: item.update(period_minutes=17)),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                workflow = dict(valid)
                mutate(workflow)
                client = FakeClient(
                    {"self-check.yml": completed_run(minutes_ago=30)}
                )
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    result = dispatch_heal_schedule.run_backstop(
                        repo,
                        [workflow],
                        client,
                        now=NOW,
                        healer=heal_missed_schedules,
                    )
                text = out.getvalue()
                self.assertEqual(result["code"], 1, text)
                self.assertEqual(result["gap_errors"], 1, text)
                self.assertEqual(client.dispatches, [], text)
                self.assertEqual(client.issue_posts, [], text)
                self.assertIn("self-check.yml", text)

    def test_backstop_writes_no_issue_when_every_workflow_is_fresh(self):
        repo = "KingVacua/Orca"
        workflows = [
            item
            for item in fake_workflows(repo)
            if item["file"] in ("self-check.yml", "heal-schedules.yml")
        ]
        runs = {
            "self-check.yml": completed_run(29),
            "heal-schedules.yml": completed_run(59),
        }
        client = FakeClient(runs)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = dispatch_heal_schedule.run_backstop(
                repo, workflows, client, now=NOW
            )
        self.assertEqual(result["code"], 0, out.getvalue())
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(client.patches, [])
        self.assertNotIn("/issues", " ".join(path for _m, path, *_r in client.calls))

    def test_backstop_reports_an_unreadable_repository_without_failing(self):
        repo = "KingVacua/pre-push-audit"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dispatch_heal_schedule.main(
                ["--repo", repo], now=NOW, client=FakeClient(unreadable=True)
            )
        text = out.getvalue()
        self.assertEqual(code, 0, text)
        self.assertIn("dispatched 0", text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = dispatch_heal_schedule.run_backstop(
                repo, None, FakeClient(), now=NOW, unreadable_reason="HTTP 403"
            )
        self.assertEqual(result["code"], 0)
        self.assertIn("cannot read repository", out.getvalue())
        self.assertIn(repo, out.getvalue())


if __name__ == "__main__":
    unittest.main()
