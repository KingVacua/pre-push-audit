#!/usr/bin/env python3
"""Tests for the low-frequency healer backstop (K-166)."""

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

import dispatch_heal_schedule  # noqa: E402
import github_request  # noqa: E402
import heal_missed_schedules  # noqa: E402
import workflow_text  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
TEMPLATE = os.path.join(ROOT, "templates", "heal-backstop.yml")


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


class HealBackstopTest(unittest.TestCase):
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
        self.assertEqual(job.get("permissions", {}).get("actions"), "write")
        runs = "\n".join(
            workflow_text.run_text(step) for step in job.get("steps") or []
        )
        self.assertIn("scripts/dispatch_heal_schedule.py", runs)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', runs)
        self.assertIn("github.event_name != 'pull_request'", str(job.get("if")))

        # The high-frequency heal-schedules schedule can be dropped and have
        # no run at all. The check-workflows backstop must still dispatch it.
        calls = []

        def opener(request, timeout=30):
            calls.append(
                (
                    request.get_method(),
                    request.full_url,
                    request.data,
                    request.get_header("Authorization"),
                )
            )
            return Response(204)

        out = io.StringIO()
        err = io.StringIO()
        env = {"GITHUB_TOKEN": "test-token", "GH_TOKEN": "test-token"}
        with mock.patch.dict(os.environ, env, clear=False):
            import contextlib

            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = dispatch_heal_schedule.main(
                    ["--repo", "KingVacua/pre-push-audit"], opener=opener
                )
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(len(calls), 1)
        method, url, data, auth = calls[0]
        self.assertEqual(method, "POST")
        self.assertIn(
            "/repos/KingVacua/pre-push-audit/actions/workflows/"
            ".github%2Fworkflows%2Fheal-schedules.yml/dispatches",
            url,
        )
        self.assertEqual(json.loads(data), {"ref": "main"})
        self.assertEqual(auth, "Bearer test-token")
        self.assertIn("dispatched", out.getvalue())
        self.assertIn("heal-schedules.yml", out.getvalue())

    def test_backstop_retries_403_and_fails_loud_after_retries(self):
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

        err = io.StringIO()
        env = {"GITHUB_TOKEN": "test-token", "GH_TOKEN": "test-token"}
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch("time.sleep", sleeps.append):
                import contextlib

                with contextlib.redirect_stderr(err):
                    code = dispatch_heal_schedule.main(
                        ["--repo", "KingVacua/pre-push-audit"], opener=opener
                    )
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), github_request.DEFAULT_ATTEMPTS)
        self.assertIn("HTTP 403", err.getvalue())
        self.assertIn("x-ratelimit-remaining=0", err.getvalue())

    def test_backstop_template_is_low_frequency_and_dispatches_the_healer(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            doc = workflow_text.load_yaml(handle.read())
        triggers = doc.data.get("on")
        self.assertIsInstance(triggers, dict)
        self.assertIn("push", triggers)
        self.assertIn("schedule", triggers)
        self.assertIn("workflow_dispatch", triggers)
        crons = [item["cron"] for item in triggers["schedule"]]
        self.assertEqual(crons, ["5 4,16 * * *"])
        minute, hours = crons[0].split()[:2]
        self.assertEqual(len(hours.split(",")), 2)
        jobs = doc.data.get("jobs")
        self.assertIn("backstop", jobs)
        job = jobs["backstop"]
        self.assertEqual(job.get("permissions", {}).get("actions"), "write")
        runs = "\n".join(
            workflow_text.run_text(step) for step in job.get("steps") or []
        )
        self.assertIn("scripts/dispatch_heal_schedule.py", runs)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', runs)
        self.assertNotIn("pull_request", triggers)

    def test_backstop_dispatches_stale_workflow_and_does_nothing_when_fresh(self):
        now = dt.datetime(2026, 12, 29, 12, 0, tzinfo=dt.timezone.utc)
        repo = "KingVacua/Orca"
        cron = "*/15 * * * *"

        class FakeClient:
            def __init__(self, runs_by_file):
                self.runs_by_file = runs_by_file
                self.dispatches = []
                self.issue_posts = []
                self.comments = []
                self.patches = []
                self._next = 500

            def get(self, path):
                if "/issues?" in path:
                    return []
                decoded = urllib.parse.unquote(path)
                for filename, runs in self.runs_by_file.items():
                    if "/actions/workflows/%s/runs" % filename in decoded:
                        return {"workflow_runs": list(runs)}
                return {"workflow_runs": []}

            def post(self, path, data=None):
                if path.endswith("/dispatches"):
                    self.dispatches.append((path, data))
                    return {}
                if path.endswith("/comments"):
                    self.comments.append((path, data))
                    return {"id": len(self.comments)}
                if "/issues" in path:
                    self.issue_posts.append((path, data))
                    issue = {
                        "number": self._next,
                        "title": data.get("title"),
                        "body": data.get("body"),
                        "state": "open",
                    }
                    self._next += 1
                    return issue
                raise AssertionError(path)

            def patch(self, path, data=None):
                self.patches.append((path, data))
                return {}

        def run_heal(stale_age=None):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            root = tmp.name
            os.makedirs(os.path.join(root, ".github", "workflows"))
            for filename, title in (
                (".github/workflows/heal-schedules.yml", "heal missed schedules"),
                (".github/workflows/holding.yml", "holding workflow"),
            ):
                with open(os.path.join(root, filename), "w", encoding="utf-8") as handle:
                    handle.write(
                        "name: %s\non:\n  schedule:\n    - cron: '%s'\n  workflow_dispatch:\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
                        % (title, cron)
                    )
            runs = {
                "holding.yml": [
                    {
                        "id": 11,
                        "status": "completed",
                        "conclusion": "success",
                        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    }
                ]
            }
            if stale_age is not None:
                old = (now - dt.timedelta(minutes=stale_age)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
                runs["holding.yml"][0]["created_at"] = old
                runs["holding.yml"][0]["updated_at"] = old
            client = FakeClient(runs)
            args = heal_missed_schedules.argparse.Namespace(
                repo=repo,
                root=root,
                state=os.path.join(root, "status", "heal.json"),
                dry_run=False,
                own_repo=True,
                cooldown_minutes=60,
                self_workflow=".github/workflows/heal-schedules.yml",
                self_name="heal missed schedules",
                event="workflow_dispatch",
            )
            out = io.StringIO()
            with mock.patch.dict(
                os.environ, {"GITHUB_REPOSITORY": repo}, clear=False
            ):
                with contextlib.redirect_stdout(out):
                    code = heal_missed_schedules.run(args, now=now, client=client)
            return code, client, out.getvalue()

        code, stale_client, stale_out = run_heal(stale_age=40)
        self.assertEqual(code, 0, stale_out)
        self.assertEqual(
            stale_client.dispatches,
            [("/repos/%s/actions/workflows/holding.yml/dispatches" % repo, {"ref": "main"})],
        )
        self.assertIn("dispatched holding.yml", stale_out)

        code, fresh_client, fresh_out = run_heal(stale_age=None)
        self.assertEqual(code, 0, fresh_out)
        self.assertEqual(fresh_client.dispatches, [])
        self.assertEqual(fresh_client.issue_posts, [])
        self.assertIn("dispatched 0", fresh_out)
        self.assertIn("inside expected gap", fresh_out)


if __name__ == "__main__":
    unittest.main()
