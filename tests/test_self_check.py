#!/usr/bin/env python3
"""Unit tests for scripts/self_check.py: one repo heals itself with its own token."""

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import check_all  # noqa: E402
import self_check  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Orca"
WORKFLOWS = [{"name": "Apollyon heartbeat", "file": "heartbeat.yml",
              "path": ".github/workflows/heartbeat.yml", "cron": "13 */6 * * *",
              "period_minutes": 360}]


class FakeClient:
    """Records every call, and answers like the API would."""

    def __init__(self, runs=None, workflows=None, fail_dispatch=False, fail_rerun=False, fail_enable=False,
                 dispatch_error=None, enable_limit_after=None, workflow_runs=None):
        self.calls = []
        self.runs = runs or []
        self.workflows = workflows or []
        self.workflow_runs = workflow_runs or {}
        self.fail_dispatch = fail_dispatch
        self.fail_rerun = fail_rerun
        self.fail_enable = fail_enable
        self.dispatch_error = dispatch_error
        self.enable_limit_after = enable_limit_after

    def get(self, path):
        self.calls.append(("GET", path))
        if path.startswith("/repos/%s/actions/runs" % REPO):
            return {"workflow_runs": self.runs}
        if (
            path.startswith("/repos/%s/actions/workflows/" % REPO)
            and path.split("?")[0].endswith("/runs")
        ):
            file_name = urllib.parse.unquote(
                path.split("/actions/workflows/", 1)[1].split("?")[0].rsplit("/runs", 1)[0]
            )
            return {"workflow_runs": self.workflow_runs.get(file_name, [])}
        if path.startswith("/repos/%s/actions/workflows" % REPO):
            return {"workflows": self.workflows}
        return None

    def post(self, path, data=None):
        self.calls.append(("POST", path))
        if self.fail_dispatch and path.endswith("/dispatches"):
            raise self_check.NotFound("HTTP 404 on POST " + path)
        if self.dispatch_error is not None and path.endswith("/dispatches"):
            raise self.dispatch_error
        if self.fail_rerun and path.endswith("/rerun"):
            raise self_check.NotFound("HTTP 404 on POST " + path)
        return {}

    def put(self, path, data=None):
        self.calls.append(("PUT", path))
        if (
            self.enable_limit_after is not None
            and path.endswith("/enable")
            and len([call for call in self.calls if call[0] == "PUT"]) > self.enable_limit_after
        ):
            raise self_check.LimitReached("HTTP 429 on PUT " + path)
        if self.fail_enable and path.endswith("/enable"):
            raise self_check.NotFound("HTTP 404 on PUT " + path)
        return {}


def run(conclusion="success", minutes_ago=10, run_id=7):
    started = (NOW - dt.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": run_id, "name": "Apollyon heartbeat", "path": ".github/workflows/heartbeat.yml",
            "conclusion": conclusion, "created_at": started, "head_sha": "abcdef1234567"}


class FakeResponse:
    def __init__(self, body, headers=None):
        self.headers = headers or {}
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


class AssessTest(unittest.TestCase):
    def test_a_failed_run_is_reported(self):
        report = self_check.assess(REPO, WORKFLOWS, [run("failure")], NOW)
        self.assertEqual(len(report["failed"]), 1)
        self.assertEqual(report["failed"][0]["run_id"], 7)

    def test_a_quiet_workflow_is_late(self):
        report = self_check.assess(REPO, WORKFLOWS, [run(minutes_ago=1000)], NOW)
        self.assertEqual(len(report["late"]), 1)
        self.assertIn("quiet for", report["late"][0]["reason"])

    def test_a_workflow_with_no_run_is_late(self):
        report = self_check.assess(REPO, WORKFLOWS, [], NOW)
        self.assertEqual(report["late"][0]["reason"], "no run on main")

    def test_a_healthy_run_is_quiet(self):
        report = self_check.assess(REPO, WORKFLOWS, [run()], NOW)
        self.assertEqual(report["failed"], [])
        self.assertEqual(report["late"], [])


class HealTest(unittest.TestCase):
    def test_a_failed_run_is_re_run_once(self):
        client = FakeClient()
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [run("failure")], NOW)
        self.assertEqual(self_check.heal(client, report, state, NOW), 1)
        self.assertEqual(client.calls, [("POST", "/repos/%s/actions/runs/7/rerun" % REPO)])
        self.assertEqual(report["healed"][0]["action"], "rerun")

    def test_the_same_run_is_not_re_run_twice(self):
        client = FakeClient()
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [run("failure")], NOW)
        self_check.heal(client, report, state, NOW)
        again = self_check.assess(REPO, WORKFLOWS, [run("failure")], NOW)
        self.assertEqual(self_check.heal(client, again, state, NOW), 0)
        self.assertEqual(len(client.calls), 1)

    def test_a_quiet_workflow_is_dispatched(self):
        client = FakeClient()
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [run(minutes_ago=1000)], NOW)
        self.assertEqual(self_check.heal(client, report, state, NOW), 1)
        self.assertEqual(client.calls[0][1], "/repos/%s/actions/workflows/heartbeat.yml/dispatches" % REPO)

    def test_a_display_name_with_a_space_never_reaches_the_url(self):
        # The dispatch endpoint takes the file name. A display name with a space
        # in it is not a valid URL path, and the run failed on exactly that.
        client = FakeClient()
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [], NOW)
        self_check.heal(client, report, state, NOW)
        path = client.calls[0][1]
        self.assertNotIn(" ", path)
        self.assertTrue(path.endswith("/heartbeat.yml/dispatches"))

    def test_a_workflow_that_cannot_be_dispatched_is_skipped(self):
        client = FakeClient(fail_dispatch=True)
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [run(minutes_ago=1000)], NOW)
        self.assertEqual(self_check.heal(client, report, state, NOW), 0)
        self.assertEqual(report["healed"], [])
        self.assertEqual(len(report["skipped"]), 1)
        self.assertIn("404", report["skipped"][0]["reason"])
        self.assertEqual(len(state["dispatches"]), 1)

    def test_a_dispatch_500_is_not_recorded_as_skipped(self):
        client = FakeClient(dispatch_error=RuntimeError("HTTP 500 on POST dispatch"))
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [run(minutes_ago=1000)], NOW)
        with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
            self_check.heal(client, report, state, NOW)
        self.assertEqual(report["skipped"], [])
        self.assertEqual(report["healed"], [])
        self.assertEqual(state["dispatches"], {})

    def test_a_missing_run_is_skipped_not_healed(self):
        client = FakeClient(fail_rerun=True)
        state = {"reruns": {}, "dispatches": {}}
        report = self_check.assess(REPO, WORKFLOWS, [run("failure")], NOW)
        self.assertEqual(self_check.heal(client, report, state, NOW), 0)
        self.assertEqual(report["healed"], [])
        self.assertEqual(len(report["skipped"]), 1)
        self.assertIn("404", report["skipped"][0]["reason"])
        self.assertEqual(len(state["reruns"]), 1)

    def test_a_missing_workflow_is_skipped_not_healed(self):
        client = FakeClient(workflows=[{
            "id": 42, "path": ".github/workflows/heartbeat.yml", "state": "disabled_inactivity",
        }], fail_enable=True)
        state = {"reruns": {}, "dispatches": {}}
        skipped = []
        healed = self_check.enable_disabled(client, REPO, WORKFLOWS, state, NOW, skipped)
        self.assertEqual(healed, [])
        self.assertEqual(len(skipped), 1)
        self.assertIn("404", skipped[0]["reason"])
        self.assertEqual(len(state["dispatches"]), 1)

    def test_an_enable_api_limit_keeps_enables_done_before_it(self):
        workflows = [
            {
                "name": "workflow %d" % number,
                "file": "workflow-%d.yml" % number,
                "path": ".github/workflows/workflow-%d.yml" % number,
                "cron": "0 0 * * *",
                "period_minutes": 1440,
            }
            for number in range(1, 3)
        ]
        listing = [
            {"id": number, "path": workflow["path"], "state": "disabled_inactivity"}
            for number, workflow in enumerate(workflows, 1)
        ]
        client = FakeClient(workflows=listing, enable_limit_after=1)
        state = {"reruns": {}, "dispatches": {}}
        healed = []
        with self.assertRaises(self_check.LimitReached):
            self_check.enable_disabled(client, REPO, workflows, state, NOW, healed=healed)
        self.assertEqual(healed, [{"workflow": "workflow 1", "action": "enable"}])
        self.assertEqual(len(state["dispatches"]), 1)

    def test_a_workflow_github_switched_off_is_switched_on(self):
        client = FakeClient(workflows=[{
            "id": 42, "path": ".github/workflows/heartbeat.yml", "state": "disabled_inactivity",
        }])
        state = {"reruns": {}, "dispatches": {}}
        healed = self_check.enable_disabled(client, REPO, WORKFLOWS, state, NOW)
        self.assertEqual(healed[0]["action"], "enable")
        self.assertEqual(client.calls, [("GET", "/repos/%s/actions/workflows?per_page=100" % REPO),
                                        ("PUT", "/repos/%s/actions/workflows/42/enable" % REPO)])

    def test_an_active_workflow_is_left_alone(self):
        client = FakeClient(workflows=[{
            "id": 42, "path": ".github/workflows/heartbeat.yml", "state": "active",
        }])
        state = {"reruns": {}, "dispatches": {}}
        self.assertEqual(self_check.enable_disabled(client, REPO, WORKFLOWS, state, NOW), [])

    def test_enable_stops_at_the_heal_limit(self):
        workflows = [
            {
                "name": "workflow %d" % number,
                "file": "workflow-%d.yml" % number,
                "path": ".github/workflows/workflow-%d.yml" % number,
                "cron": "0 0 * * *",
                "period_minutes": 1440,
            }
            for number in range(1, self_check.MAX_HEALS_PER_RUN + 2)
        ]
        listing = [
            {"id": number, "path": workflow["path"], "state": "disabled_inactivity"}
            for number, workflow in enumerate(workflows, 1)
        ]
        client = FakeClient(workflows=listing)
        state = {"reruns": {}, "dispatches": {}}
        healed = self_check.enable_disabled(client, REPO, workflows, state, NOW)
        self.assertEqual(len(healed), self_check.MAX_HEALS_PER_RUN)
        self.assertEqual(len(state["dispatches"]), self_check.MAX_HEALS_PER_RUN)
        last = self_check.MAX_HEALS_PER_RUN + 1
        self.assertNotIn(
            ("PUT", "/repos/%s/actions/workflows/%d/enable" % (REPO, last)),
            client.calls,
        )

    def test_enabled_workflows_count_toward_the_heal_limit(self):
        workflows = [
            {
                "name": "workflow %d" % number,
                "file": "workflow-%d.yml" % number,
                "path": ".github/workflows/workflow-%d.yml" % number,
                "cron": "0 0 * * *",
                "period_minutes": 1440,
            }
            for number in range(1, self_check.MAX_HEALS_PER_RUN + 1)
        ]
        listing = [
            {"id": number, "path": workflow["path"], "state": "disabled_inactivity"}
            for number, workflow in enumerate(workflows, 1)
        ]
        client = FakeClient(workflows=listing)
        state = {"reruns": {}, "dispatches": {}}
        report = {
            "repo": REPO,
            "failed": [],
            "late": [{"workflow": "heartbeat", "file": "heartbeat.yml"}],
            "healed": [],
            "skipped": [],
        }
        report["healed"].extend(
            self_check.enable_disabled(client, REPO, workflows, state, NOW)
        )
        self.assertEqual(len(report["healed"]), self_check.MAX_HEALS_PER_RUN)
        self.assertEqual(self_check.heal(client, report, state, NOW), 0)
        self.assertFalse([call for call in client.calls if call[0] == "POST"])


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(folder)
        with open(os.path.join(folder, "heartbeat.yml"), "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent("""
                name: Apollyon heartbeat
                on:
                  schedule:
                    - cron: '13 */6 * * *'
                jobs:
                  a:
                    runs-on: ubuntu-latest
                    steps:
                      - run: echo ok
                """))
        self.status = os.path.join(self.root, "status", "health.json")
        self.state = os.path.join(self.root, "status", "heal.json")

    def args(self, window="02:00-03:00"):
        return self_check.argparse.Namespace(
            repo=REPO, root=self.root, status=self.status, state=self.state,
            window=window, tz="America/Chicago", summary="",
        )

    def test_a_run_writes_the_status_file_for_this_repo_only(self):
        client = FakeClient(runs=[run("failure")])
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 0)
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["repo"], REPO)
        self.assertEqual(len(payload["repos"]), 1)
        self.assertEqual(payload["repos"][0]["healed"][0]["action"], "rerun")

    def test_a_workflow_missed_by_the_repo_wide_window_is_not_dispatched(self):
        client = FakeClient(runs=[], workflow_runs={"heartbeat.yml": [run()]})
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 0)
        self.assertIn(
            (
                "GET",
                "/repos/%s/actions/workflows/heartbeat.yml/runs?branch=main&per_page=5" % REPO,
            ),
            client.calls,
        )
        self.assertFalse([call for call in client.calls if call[0] == "POST"])

    def test_a_quiet_workflow_outside_the_window_is_still_dispatched(self):
        client = FakeClient(
            runs=[], workflow_runs={"heartbeat.yml": [run(minutes_ago=1000)]}
        )
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 0)
        self.assertEqual(
            [call for call in client.calls if call[0] == "POST"],
            [("POST", "/repos/%s/actions/workflows/heartbeat.yml/dispatches" % REPO)],
        )

    def test_a_404_for_enable_is_written_as_skipped(self):
        client = FakeClient(runs=[run()], workflows=[{
            "id": 42, "path": ".github/workflows/heartbeat.yml", "state": "disabled_inactivity",
        }], fail_enable=True)
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 0)
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["repos"][0]["healed"], [])
        self.assertEqual(len(payload["repos"][0]["skipped"]), 1)
        self.assertIn("404", payload["repos"][0]["skipped"][0]["reason"])

    def test_an_enable_api_limit_keeps_earlier_enables_in_status(self):
        folder = os.path.join(self.root, ".github", "workflows")
        for number in (1, 2):
            with open(os.path.join(folder, "extra-%d.yml" % number), "w", encoding="utf-8") as handle:
                handle.write(textwrap.dedent("""
                    name: Extra %d
                    on:
                      schedule:
                        - cron: '0 0 * * *'
                    jobs:
                      a:
                        runs-on: ubuntu-latest
                        steps:
                          - run: echo ok
                    """ % number))
        workflows = [
            {"id": 42, "path": ".github/workflows/heartbeat.yml", "state": "disabled_inactivity"},
            {"id": 43, "path": ".github/workflows/extra-1.yml", "state": "disabled_inactivity"},
            {"id": 44, "path": ".github/workflows/extra-2.yml", "state": "disabled_inactivity"},
        ]
        client = FakeClient(runs=[run()], workflows=workflows, enable_limit_after=1)
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 3)
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(
            payload["repos"][0]["healed"],
            [{"workflow": "Extra 1", "action": "enable"}],
        )
        with open(self.state, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(len(state["dispatches"]), 1)

    def test_inside_the_window_it_writes_status_and_heals_nothing(self):
        inside = dt.datetime(2026, 12, 14, 8, 30, tzinfo=dt.timezone.utc)
        client = FakeClient(runs=[run("failure")])
        self.assertEqual(self_check.run(self.args(), now=inside, client=client), 0)
        self.assertEqual(client.calls, [])
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertTrue(payload["maintenance"])
        self.assertEqual(payload["repos"][0]["skipped"][0]["reason"],
                         "maintenance window: status only")

    def test_the_second_run_does_not_heal_again(self):
        client = FakeClient(runs=[run("failure")])
        self_check.run(self.args(), now=NOW, client=client)
        again = FakeClient(runs=[run("failure")])
        self_check.run(self.args(), now=NOW, client=again)
        self.assertEqual([call for call in again.calls if call[0] == "POST"], [])

    def test_an_api_limit_has_its_own_exit_code(self):
        # Exit 2 is what Python returns for a missing script, and what argparse
        # returns for a bad argument. The limit must use a different code, so
        # only a real limit can pass the workflow.
        class LimitClient:
            def get(self, path):
                raise self_check.LimitReached(path)

        self.assertEqual(self_check.EXIT_API_LIMIT, 3)
        self.assertEqual(self_check.run(self.args(), now=NOW, client=LimitClient()), 3)
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["repos"][0]["skipped"][0]["reason"], "API limit reached")

    def test_a_dispatch_api_limit_has_its_own_exit_code(self):
        client = FakeClient(runs=[run(minutes_ago=1000)],
                            dispatch_error=self_check.LimitReached("dispatch limit"))
        self.assertEqual(self_check.run(self.args(), now=NOW, client=client), 3)
        with open(self.status, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["repos"][0]["healed"], [])
        self.assertEqual(payload["repos"][0]["skipped"],
                         [{"workflow": "-", "reason": "API limit reached"}])


class ClientTest(unittest.TestCase):
    def test_a_404_is_none_for_a_read_and_an_error_for_a_write(self):
        client = self_check.Client("token")
        missing = urllib.error.HTTPError("https://api.github.com/x", 404, "Not Found", {}, None)
        with mock.patch.object(self_check.urllib.request, "urlopen", side_effect=missing):
            self.assertIsNone(client.get("/repos/%s/actions/runs" % REPO))
        missing = urllib.error.HTTPError("https://api.github.com/x", 404, "Not Found", {}, None)
        with mock.patch.object(self_check.urllib.request, "urlopen", side_effect=missing):
            with self.assertRaises(self_check.NotFound):
                client.post("/repos/%s/actions/runs/7/rerun" % REPO)

    def test_a_successful_last_call_is_not_discarded_at_zero_remaining(self):
        client = self_check.Client("token")
        response = FakeResponse(b'{"ok": true}', {"X-RateLimit-Remaining": "0"})
        with mock.patch.object(self_check.urllib.request, "urlopen", return_value=response):
            self.assertEqual(client.get("/repos/%s/actions/runs" % REPO), {"ok": True})

    def test_a_429_is_an_api_limit(self):
        client = self_check.Client("token")
        limited = urllib.error.HTTPError(
            "https://api.github.com/x", 429, "Too Many Requests", {}, None
        )
        with mock.patch.object(self_check.urllib.request, "urlopen", side_effect=limited):
            with self.assertRaises(self_check.LimitReached):
                client.get("/repos/%s/actions/runs" % REPO)

    def test_a_403_with_retry_after_is_an_api_limit(self):
        client = self_check.Client("token")
        limited = urllib.error.HTTPError(
            "https://api.github.com/x", 403, "Forbidden", {"Retry-After": "60"}, None
        )
        with mock.patch.object(self_check.urllib.request, "urlopen", side_effect=limited):
            with self.assertRaises(self_check.LimitReached):
                client.get("/repos/%s/actions/runs" % REPO)

    def test_a_plain_403_is_not_an_api_limit(self):
        client = self_check.Client("token")
        forbidden = urllib.error.HTTPError(
            "https://api.github.com/x", 403, "Forbidden", {}, None
        )
        with mock.patch.object(self_check.urllib.request, "urlopen", side_effect=forbidden):
            with self.assertRaises(RuntimeError) as caught:
                client.get("/repos/%s/actions/runs" % REPO)
        self.assertNotIsInstance(caught.exception, self_check.LimitReached)


class KeepaliveTest(unittest.TestCase):
    def test_one_line_is_added_and_only_once(self):
        text = self_check.keepalive_text("", "2026-12-01")
        self.assertIn("- 2026-12-01 monthly keepalive", text)
        self.assertIsNone(self_check.keepalive_text(text, "2026-12-01"))

    def test_a_new_month_adds_a_new_line(self):
        text = self_check.keepalive_text("", "2026-12-01")
        later = self_check.keepalive_text(text, "2027-01-01")
        self.assertIn("2026-12-01", later)
        self.assertIn("2027-01-01", later)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "out")
        self.contract = os.path.join(self.tmp.name, "contract.json")
        self.table = os.path.join(self.tmp.name, "table.json")
        with open(self.contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {REPO: {}}}, handle)
        with open(self.table, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": [{
                "repo": REPO,
                "workflows": WORKFLOWS,
                "self_check": {"cron": "9,24,39,54 * * * *", "keepalive_cron": "7 4 1 * *"},
            }]}, handle)

    def render(self):
        args = self_check.argparse.Namespace(contract=self.contract, table=self.table, out=self.out)
        self.assertEqual(self_check.render(args, now=NOW), 0)
        return os.path.join(self.out, "Orca")

    def test_both_files_are_written(self):
        target = self.render()
        self.assertTrue(os.path.isfile(os.path.join(target, ".github", "workflows", "self-check.yml")))
        self.assertTrue(os.path.isfile(os.path.join(target, ".github", "self-check", "self_check.py")))

    def test_the_rendered_workflow_never_cancels_a_dispatch(self):
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("cancel-in-progress: true", text)
        self.assertEqual(text.count("cancel-in-progress: false"), 3)
        self.assertIn("if: github.event.schedule == '7 4 1 * *'\n", text)
        self.assertNotIn(
            "'7 4 1 * *' || github.event_name == 'workflow_dispatch'", text
        )

    def test_the_rendered_workflow_passes_only_the_limit_exit_code(self):
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('if [ "$status" -eq 3 ]; then', text)
        self.assertNotIn('if [ "$status" -eq 2 ]; then', text)

    def test_the_rendered_workflow_uses_only_its_own_token(self):
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("${{ github.token }}", text)
        self.assertNotIn("secrets.", text)
        self.assertIn("actions: write", text)
        self.assertIn("contents: write", text)

    def test_the_rendered_keepalive_step_stages_the_file_before_committing(self):
        # A commit with nothing staged exits 1, and the keepalive run failed on
        # exactly that.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("git add -- .github/keepalive.md", text)

    def test_the_rendered_push_keeps_the_token_out_of_argv(self):
        # The first real run failed with "could not read Username": the
        # GIT_CONFIG_* environment did not reach git. The header now goes into
        # the local config file, and the token never appears in a command line.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("git config --local http.https://github.com/.extraheader", text)
        self.assertIn("printf 'x-access-token:%s' \"$GH_TOKEN\"", text)
        self.assertNotIn("GIT_CONFIG_VALUE_0", text)
        for line in text.splitlines():
            if "git push" in line:
                self.assertNotIn("token", line)

    def test_the_rendered_push_uses_the_status_branch_and_retries_once(self):
        # Main stays protected, so the status files go to the unprotected
        # `status` branch. A first run creates it once; later runs start from
        # the branch tip and retry once after a refusal, never with a force push.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("HEAD:main", text)
        self.assertNotIn("origin main", text)
        self.assertEqual(text.count("git push --quiet origin HEAD:status"), 4)
        self.assertEqual(text.count("group: status-writers-main"), 2)
        self.assertIn("Push rejected; re-syncing with origin/status and retrying once.", text)
        self.assertIn("::error title=Status not written::The self-check status could not be pushed to the status branch after one retry.", text)
        self.assertIn("::error title=Keepalive not written::The keepalive line could not be pushed to the status branch after one retry.", text)
        self.assertEqual(text.count("origin status:refs/remotes/origin/status"), 6)
        self.assertIn("git checkout -f -q -B status\n", text)
        self.assertIn("git checkout -f -q -B status origin/status", text)
        for line in text.splitlines():
            if "git push" in line:
                self.assertNotIn("--force", line)

    def test_the_rendered_jobs_load_latest_state_from_the_status_branch(self):
        # The cooldown state and keepalive lines live on the status branch, so
        # each job reads them before it edits and commits them again.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('if git cat-file -e "origin/status:$file" 2>/dev/null; then', text)
        self.assertIn('git show "origin/status:$file" > "$file"', text)
        self.assertIn('git show "origin/status:.github/keepalive.md" > .github/keepalive.md', text)
        self.assertEqual(text.count("Load the latest status files from the status branch"), 1)
        self.assertEqual(text.count("Add one line to the keepalive file"), 1)

    def test_the_rendered_push_warns_when_the_status_branch_is_protected(self):
        # A protected-branch refusal is one warning and the run stays green.
        # Any other refusal still prints the error and exits 1.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text.count("Protected branch update failed"), 2)
        self.assertEqual(text.count("2> \"$RUNNER_TEMP/status-push.err\""), 2)
        self.assertEqual(text.count("2> \"$RUNNER_TEMP/keepalive-push.err\""), 2)
        self.assertIn("::warning title=Status not written::the status branch is protected", text)
        self.assertIn("::warning title=Keepalive not written::the status branch is protected", text)
        self.assertIn("exit 1", text)

    def test_the_rendered_commit_takes_its_identity_from_the_environment(self):
        # The first real run failed with "empty ident name": the -c user.name
        # form did not apply on the runner. The four variables are exported at
        # the top of the workflow, and no commit carries an inline identity.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
            self.assertIn("  %s: " % name, text)
        self.assertNotIn("-c user.name", text)

    def test_the_rendered_status_step_stages_the_whole_status_folder(self):
        # The status file may be unchanged while the state file changed. Staging
        # the folder commits both, and it does not stop on a file that is absent.
        target = self.render()
        with open(os.path.join(target, ".github", "workflows", "self-check.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("git add -A -- status", text)
        self.assertNotIn('git add -- "$SELF_CHECK_STATUS"', text)

    def test_the_rendered_workflow_passes_every_rule(self):
        target = self.render()
        # The repo also needs a workflow that runs on a workflow-only change (P9).
        with open(os.path.join(target, ".github", "workflows", "ci.yml"), "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent("""
                name: ci
                on: [push, pull_request]
                permissions: {contents: read}
                concurrency:
                  group: ci-${{ github.ref }}
                  cancel-in-progress: true
                jobs:
                  a:
                    runs-on: ubuntu-latest
                    timeout-minutes: 5
                    steps:
                      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
                        with:
                          persist-credentials: false
                      - run: echo ok
                """))
        subprocess.run(["git", "init", "-q", target], check=False, capture_output=True)
        findings = [f for f in check_all.check_repo(target, REPO) if "self-check.yml" in f[0]]
        self.assertEqual(findings, [], "\n".join("%s:%d %s %s" % f for f in findings))

    def test_a_repo_outside_the_contract_is_refused(self):
        with open(self.table, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": [{
                "repo": "KingVacua/Elsewhere",
                "self_check": {"cron": "9,24,39,54 * * * *", "keepalive_cron": "7 4 1 * *"},
            }]}, handle)
        with self.assertRaises(SystemExit):
            self.render()


class RepoWorkflowDispatchTest(unittest.TestCase):
    def test_every_scheduled_workflow_declares_workflow_dispatch(self):
        # self_check.py dispatches a late scheduled workflow by file name. A
        # workflow with `schedule:` and no `workflow_dispatch` makes GitHub
        # answer HTTP 422, so the self-check fails and can never heal it.
        folder = os.path.join(HERE, "..", ".github", "workflows")
        missing = []
        for name in sorted(os.listdir(folder)):
            if not name.endswith((".yml", ".yaml")):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                text = handle.read()
            if re.search(r"(?m)^\s*schedule\s*:", text) and not re.search(
                r"(?m)^\s*workflow_dispatch\s*:", text
            ):
                missing.append(name)
        self.assertEqual(
            missing,
            [],
            "scheduled workflow(s) cannot be dispatched by self-check: %s"
            % ", ".join(missing),
        )


if __name__ == "__main__":
    unittest.main()
