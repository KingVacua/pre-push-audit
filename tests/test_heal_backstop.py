#!/usr/bin/env python3
"""Tests for the low-frequency healer backstop (K-166)."""

import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dispatch_heal_schedule  # noqa: E402
import github_request  # noqa: E402
import workflow_text  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")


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


if __name__ == "__main__":
    unittest.main()
