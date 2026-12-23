"""Tests for scripts/check_schedule_freshness.py (rule P26)."""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_schedule_freshness as csf  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc)


def schedule_text(name, crons, dispatch=True):
    lines = ["name: %s" % name, "on:", "  schedule:"]
    for cron in crons:
        lines.append("    - cron: '%s'" % cron)
    if dispatch:
        lines.append("  workflow_dispatch:")
    lines += [
        "permissions: {}",
        "jobs:",
        "  j:",
        "    runs-on: ubuntu-latest",
        "    timeout-minutes: 5",
        "    steps:",
        "      - run: echo ok",
    ]
    return "\n".join(lines) + "\n"


def run_at(when, conclusion="success"):
    return {
        "workflow_runs": [
            {
                "status": "completed",
                "conclusion": conclusion,
                "created_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ]
    }


def runs_payload(*runs):
    return {"workflow_runs": list(runs)}


def run_object(when, conclusion="success"):
    return {
        "status": "completed",
        "conclusion": conclusion,
        "created_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


class FakeClient:
    """A fake API client that records calls and returns canned answers."""

    def __init__(self, responses=None, error=None):
        self.responses = responses or {}
        self.error = error
        self.calls = []

    def newest_completed(self, repo_name, workflow_file):
        self.calls.append((repo_name, workflow_file))
        if self.error is not None:
            raise self.error
        outcome = self.responses.get(workflow_file, {"workflow_runs": []})
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class Response:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class CronPeriodTest(unittest.TestCase):
    def test_every_15_minutes(self):
        self.assertEqual(csf.period_minutes("9,24,39,54 * * * *", NOW), 15)

    def test_every_6_hours(self):
        self.assertEqual(csf.period_minutes("57 */6 * * *", NOW), 360)

    def test_daily(self):
        self.assertEqual(csf.period_minutes("57 3 * * *", NOW), 1440)

    def test_weekly(self):
        self.assertEqual(csf.period_minutes("40 6 * * 1", NOW), 10080)

    def test_monthly(self):
        self.assertIn(csf.period_minutes("7 4 1 * *", NOW), (43200, 44640))

    def test_a_bad_cron_gives_zero(self):
        self.assertEqual(csf.period_minutes("not a cron", NOW), 0)
        self.assertEqual(csf.period_minutes("61 * * * *", NOW), 0)
        self.assertEqual(csf.period_minutes("0 0 1 1 *", NOW), 525600)


class ScheduleFreshnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        self.workflows = os.path.join(self.repo, ".github", "workflows")
        os.makedirs(self.workflows)

    def write_workflow(self, filename, text):
        with open(os.path.join(self.workflows, filename), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_fresh_passes(self):
        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        fake = FakeClient({"heartbeat.yml": run_at(NOW - dt.timedelta(minutes=10))})
        records = csf.evaluate(
            self.repo, "KingVacua/Orca", now=NOW, token="test-token", client=fake
        )
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["status"], "fresh")
        self.assertEqual(fake.calls, [("KingVacua/Orca", "heartbeat.yml")])
        self.assertIsNone(records[0]["finding"])
        self.assertEqual(csf.check_findings(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake), [])

    def test_stale_fails_with_its_age(self):
        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        fake = FakeClient({"heartbeat.yml": run_at(NOW - dt.timedelta(minutes=125))})
        records = csf.evaluate(
            self.repo, "KingVacua/Orca", now=NOW, token="test-token", client=fake
        )
        self.assertEqual(records[0]["status"], "stale")
        finding = records[0]["finding"]
        self.assertIsNotNone(finding)
        self.assertEqual(finding[2], "P26")
        self.assertIn("heartbeat.yml", finding[0])
        self.assertIn("2h 5m", finding[3])
        self.assertIn("125 minutes", finding[3])
        self.assertIn("older than 2 periods", finding[3])
        lines = csf.check(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(len(lines), 1)
        self.assertIn(": P26 ", lines[0])
        self.assertIn("2h 5m", lines[0])

    def test_two_period_boundary_is_fresh_and_just_after_is_stale(self):
        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        for minutes, status in ((30, "fresh"), (31, "stale")):
            with self.subTest(minutes=minutes):
                fake = FakeClient({"heartbeat.yml": run_at(NOW - dt.timedelta(minutes=minutes))})
                records = csf.evaluate(
                    self.repo, "KingVacua/Orca", now=NOW, token="test-token", client=fake
                )
                self.assertEqual(records[0]["status"], status)

    def test_unknown_without_token_prints_one_plain_line_and_passes(self):
        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        fake = FakeClient()
        with mock.patch.dict(os.environ, {"GH_TOKEN": ""}):
            records = csf.evaluate(self.repo, "KingVacua/Orca", now=NOW, client=fake)
        self.assertEqual(fake.calls, [])
        self.assertEqual(records[0]["status"], "unknown")
        self.assertIsNone(records[0]["finding"])
        notices = csf.notice_lines(records)
        self.assertEqual(len(notices), 1)
        self.assertIn("heartbeat.yml", notices[0])
        self.assertIn("GH_TOKEN is not set", notices[0])
        self.assertEqual(csf.check_findings(self.repo, "KingVacua/Orca", now=NOW, token="", client=fake), [])

    def test_unknown_api_failure_with_token_prints_line_and_is_a_finding(self):
        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        fake = FakeClient(error=csf.ApiError("HTTP 500 Server Error"))
        records = csf.evaluate(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(records[0]["status"], "unknown")
        self.assertTrue(records[0]["api_failed"])
        self.assertIsNotNone(records[0]["finding"])
        lines = csf.check(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(len(lines), 1)
        self.assertIn("HTTP 500", lines[0])
        self.assertIn("heartbeat.yml", lines[0])
        self.assertIn("unknown", lines[0])

    def test_unknown_no_completed_run_prints_its_line_and_is_not_a_finding(self):
        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        fake = FakeClient({"heartbeat.yml": {"workflow_runs": []}})
        records = csf.evaluate(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(records[0]["status"], "unknown")
        self.assertFalse(records[0]["api_failed"])
        self.assertIsNone(records[0]["finding"])
        self.assertIn("no completed run", records[0]["notice"])
        self.assertEqual(csf.check_findings(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake), [])

    def test_workflow_with_no_schedule_passes(self):
        self.write_workflow(
            "ci.yml",
            "name: ci\non: [push, pull_request]\npermissions: {contents: read}\n"
            "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n",
        )
        fake = FakeClient()
        self.assertEqual(
            csf.evaluate(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake), []
        )
        self.assertEqual(fake.calls, [])
        self.assertEqual(csf.check(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake), [])

    def test_multiple_crons_use_the_shortest_period_and_one_call(self):
        self.write_workflow(
            "self-check.yml",
            schedule_text("self-check", ["9,24,39,54 * * * *", "7 4 1 * *"]),
        )
        fake = FakeClient({"self-check.yml": run_at(NOW - dt.timedelta(minutes=45))})
        records = csf.evaluate(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(len(records), 1)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(records[0]["period_minutes"], 15)
        self.assertEqual(records[0]["status"], "stale")
        self.assertIn("45 minutes", records[0]["finding"][3])
        self.assertIn("30m", records[0]["finding"][3])

    def test_a_schedule_stopped_with_no_error_is_named_with_its_age(self):
        self.write_workflow("heartbeat.yml", schedule_text("uptime", ["2,17,32,47 * * * *"]))
        fake = FakeClient({"heartbeat.yml": run_at(NOW - dt.timedelta(hours=3))})
        lines = csf.check(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(len(lines), 1)
        self.assertIn("3h", lines[0])
        self.assertIn("180 minutes", lines[0])
        self.assertIn("heartbeat.yml", lines[0])

    def test_missing_cron_prints_an_unknown_line(self):
        self.write_workflow("empty.yml", "name: empty\non:\n  schedule: []\n")
        fake = FakeClient()
        records = csf.evaluate(self.repo, "KingVacua/Orca", now=NOW, token="t", client=fake)
        self.assertEqual(records[0]["status"], "unknown")
        self.assertIn("no cron line", records[0]["notice"])
        self.assertEqual(fake.calls, [])

    def test_script_exit_codes_and_output(self):
        script = os.path.join(ROOT, "scripts", "check_schedule_freshness.py")
        self.write_workflow("ci.yml", "name: ci\non: [push]\n")
        env = dict(os.environ, GH_TOKEN="")
        clean = subprocess.run(
            [sys.executable, script, self.repo, "--repo-name", "KingVacua/Orca"],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertIn("0 findings", clean.stdout)

        self.write_workflow("heartbeat.yml", schedule_text("heartbeat", ["2,17,32,47 * * * *"]))
        real_now = dt.datetime.now(dt.timezone.utc)
        fake = FakeClient({"heartbeat.yml": run_at(real_now - dt.timedelta(minutes=90))})
        with mock.patch.object(csf, "Client", return_value=fake):
            with mock.patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
                out = io.StringIO()
                err = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = csf.main([self.repo, "--repo-name", "KingVacua/Orca"])
        self.assertEqual(code, 1)
        self.assertIn("P26", out.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


class RateLimitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        self.workflows = os.path.join(self.repo, ".github", "workflows")
        os.makedirs(self.workflows)
        for name in ("first.yml", "second.yml"):
            with open(os.path.join(self.workflows, name), "w", encoding="utf-8") as handle:
                handle.write(schedule_text(name, ["3,18,33,48 * * * *"]))

    def test_rate_limit_prints_its_line_and_does_not_crash(self):
        fake = FakeClient(error=csf.LimitReached("GitHub API rate limit reached (HTTP 403, remaining 0)"))
        with mock.patch.object(csf, "Client", return_value=fake):
            with mock.patch.dict(os.environ, {"GH_TOKEN": "test-token"}):
                out = io.StringIO()
                err = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = csf.main([self.repo, "--repo-name", "KingVacua/Orca"])
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(code, 1)
        self.assertIn("rate limit", out.getvalue().lower())
        self.assertIn("first.yml", out.getvalue())
        self.assertIn("remaining", out.getvalue().lower())
        self.assertNotIn("second.yml", " ".join(call[1] for call in fake.calls))
        self.assertNotIn("Traceback", err.getvalue())

    def test_rate_limit_client_detection(self):
        class Opener:
            def __init__(self, error):
                self.error = error

            def __call__(self, request, timeout=30):
                raise self.error

        headers = {"X-RateLimit-Remaining": "0"}
        error = urllib.error.HTTPError(
            "https://api.github.com/x", 403, "Forbidden", headers, io.BytesIO(b'{"message":"rate limit"}')
        )
        client = csf.Client("t", opener=Opener(error))
        with self.assertRaises(csf.LimitReached):
            client.newest_completed("KingVacua/Orca", "heartbeat.yml")
        self.assertEqual(client.calls, 1)

        error_429 = urllib.error.HTTPError(
            "https://api.github.com/x", 429, "Too Many Requests", {}, io.BytesIO(b"")
        )
        client = csf.Client("t", opener=Opener(error_429))
        with self.assertRaises(csf.LimitReached):
            client.newest_completed("KingVacua/Orca", "heartbeat.yml")

    def test_other_http_and_network_errors_are_api_errors(self):
        class Opener:
            def __init__(self, error):
                self.error = error

            def __call__(self, request, timeout=30):
                raise self.error

        error = urllib.error.HTTPError(
            "https://api.github.com/x", 404, "Not Found", {}, io.BytesIO(b'{"message":"Not Found"}')
        )
        with self.assertRaises(csf.ApiError):
            csf.Client("t", opener=Opener(error)).newest_completed("KingVacua/Orca", "x.yml")
        with self.assertRaises(csf.ApiError):
            csf.Client("t", opener=Opener(urllib.error.URLError("offline"))).newest_completed(
                "KingVacua/Orca", "x.yml"
            )


class ClientRequestTest(unittest.TestCase):
    def test_one_call_with_no_pagination_and_token_in_header(self):
        captured = []

        def opener(request, timeout=30):
            captured.append(request)
            return Response(runs_payload(run_object(NOW - dt.timedelta(minutes=5))))

        client = csf.Client("test-token", opener=opener)
        payload = client.newest_completed("KingVacua/Orca", "heartbeat.yml")
        self.assertEqual(client.calls, 1)
        self.assertEqual(len(captured), 1)
        self.assertIn("workflow_runs", payload)
        url = captured[0].full_url
        self.assertIn("/repos/KingVacua/Orca/actions/workflows/heartbeat.yml/runs?", url)
        self.assertIn("branch=main", url)
        self.assertIn("status=completed", url)
        self.assertIn("per_page=1", url)
        self.assertNotIn("&page=", url)
        self.assertNotIn("?page=", url)
        self.assertEqual(captured[0].get_header("Authorization"), "Bearer test-token")
        self.assertNotIn("test-token", url)


class CheckAllIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        self.workflows = os.path.join(self.repo, ".github", "workflows")
        os.makedirs(self.workflows)

    def write_workflow(self, filename, text):
        with open(os.path.join(self.workflows, filename), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_check_all_collects_p26_finding_and_unknown_notice(self):
        self.write_workflow("stale.yml", schedule_text("stale", ["2,17,32,47 * * * *"]))
        self.write_workflow("quiet.yml", schedule_text("quiet", ["3,18,33,48 * * * *"]))
        fake = FakeClient(
            {
                "stale.yml": run_at(NOW - dt.timedelta(minutes=60)),
                "quiet.yml": {"workflow_runs": []},
            }
        )
        with mock.patch.object(check_all.check_workflows, "check_repo", return_value=[]), mock.patch.object(
            check_all.hardening_rules, "check_repo", return_value=[]
        ), mock.patch.object(check_all.collect_rules, "check_repo", return_value=[]):
            notices = []
            findings = check_all.check_repo(
                self.repo,
                "KingVacua/Orca",
                include_state=False,
                include_freshness=True,
                now=NOW,
                token="t",
                client=fake,
                notices=notices,
            )
        self.assertEqual([f[2] for f in findings], ["P26"])
        self.assertIn("stale.yml", findings[0][0])
        self.assertEqual(len(notices), 1)
        self.assertIn("quiet.yml", notices[0])
        self.assertIn("no completed run", notices[0])

    def test_nightly_step_skips_p26_on_pushes_and_runs_it_on_schedule(self):
        workflow = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
        with open(workflow, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        begin = lines.index("            # BEGIN P1-P20 STEP")
        end = lines.index("            # END P1-P20 STEP")
        block = "\n".join(line[12:] for line in lines[begin + 1 : end])

        work = os.path.join(self.tmp, "work")
        scripts = os.path.join(work, "scripts")
        os.makedirs(scripts)
        with open(os.path.join(scripts, "check_all.py"), "w", encoding="utf-8") as handle:
            handle.write(
                "import sys\nprint('ARGS ' + ' '.join(sys.argv[1:]))\nprint('0 findings')\n"
            )
        open(os.path.join(work, "findings.txt"), "w", encoding="utf-8").close()
        target = os.path.join(self.tmp, "clone")
        os.makedirs(target)

        def args_for(event_name):
            env = dict(os.environ, repo="KingVacua/Orca", target=target)
            env.pop("GITHUB_EVENT_NAME", None)
            if event_name is not None:
                env["GITHUB_EVENT_NAME"] = event_name
            result = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", block],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        self.assertIn("--skip-p26", args_for(None))
        self.assertIn("--skip-p26", args_for("push"))
        self.assertNotIn("--skip-p26", args_for("schedule"))


if __name__ == "__main__":
    unittest.main()
