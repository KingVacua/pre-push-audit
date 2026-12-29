#!/usr/bin/env python3
"""Tests for the shared own-repo healer, rule P62 and rule P63."""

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
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_heal_workflow as p63  # noqa: E402
import check_missing_secrets as p81  # noqa: E402
import check_scheduled_concurrency as p78  # noqa: E402
import check_workflow_permissions as p79  # noqa: E402
import check_workflow_timeouts as p83  # noqa: E402
import heal_missed_schedules as heal  # noqa: E402

REPO = "KingVacua/Orca"
NOW = dt.datetime(2026, 12, 20, 17, 0, tzinfo=dt.timezone.utc)
CRON = "9,24,39,54 * * * *"


class FakeClient:
    """Answers the Actions and Issues API and records calls."""

    def __init__(self, runs_by_file=None, issues=None, jobs_by_run=None, annotations_by_job=None):
        self.calls = []
        self.dispatches = []
        self.issue_posts = []
        self.comments = []
        self.patches = []
        self.runs_by_file = runs_by_file or {}
        self.issues = list(issues or [])
        self.jobs_by_run = jobs_by_run or {}
        self.annotations_by_job = annotations_by_job or {}
        self._next = 500

    def get(self, path):
        self.calls.append(("GET", path))
        if "/issues?" in path:
            return [dict(item) for item in self.issues if "pull_request" not in item]
        decoded = urllib.parse.unquote(path)
        if "/actions/runs/" in decoded and "/jobs" in decoded:
            run_id = decoded.split("/actions/runs/", 1)[1].split("/jobs", 1)[0]
            return {"jobs": list(self.jobs_by_run.get(run_id, []))}
        if "/check-runs/" in decoded and "/annotations" in decoded:
            job_id = decoded.split("/check-runs/", 1)[1].split("/annotations", 1)[0]
            return list(self.annotations_by_job.get(job_id, []))
        for filename, runs in self.runs_by_file.items():
            if "/actions/workflows/%s/runs" % filename in decoded:
                return {"workflow_runs": runs}
        return {"workflow_runs": []}

    def post(self, path, data=None):
        self.calls.append(("POST", path))
        if path.endswith("/dispatches"):
            self.dispatches.append((path, data))
            return {}
        if path.endswith("/comments"):
            self.comments.append((path, data))
            return {"id": len(self.comments), "body": data.get("body")}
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
        self.calls.append(("PATCH", path))
        self.patches.append((path, data))
        number = int(path.rsplit("/", 1)[-1])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(data)
                return issue
        raise AssertionError("no issue #%s to update" % number)


def completed_run(minutes_ago, now=NOW, conclusion="success", run_id=7):
    stamp = (now - dt.timedelta(minutes=minutes_ago)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    return [
        {
            "id": run_id,
            "status": "completed",
            "conclusion": conclusion,
            "created_at": stamp,
            "updated_at": stamp,
        }
    ]


def active_run(status, minutes_ago=40, now=NOW, run_id=8):
    stamp = (now - dt.timedelta(minutes=minutes_ago)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    return [
        {
            "id": run_id,
            "status": status,
            "conclusion": None,
            "created_at": stamp,
            "updated_at": stamp,
        }
    ]


class HealOwnSchedulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.state = os.path.join(self.root, "status", "heal.json")
        self.write_workflow("heartbeat.yml", "Apollyon heartbeat", CRON)

    def write_workflow(self, filename, name, cron, dispatch=True):
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        lines = [
            "name: %s" % name,
            "on:",
            "  schedule:",
            "    - cron: '%s'" % cron,
        ]
        if dispatch:
            lines.append("  workflow_dispatch:")
        lines.extend(
            [
                "jobs:",
                "  a:",
                "    runs-on: ubuntu-latest",
                "    steps:",
                "      - run: echo ok",
            ]
        )
        with open(os.path.join(folder, filename), "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def args(self, **overrides):
        values = {
            "repo": REPO,
            "root": self.root,
            "state": self.state,
            "dry_run": False,
            "own_repo": True,
            "cooldown_minutes": 60,
            "self_workflow": ".github/workflows/heal-schedules.yml",
            "self_name": "heal missed schedules",
            "event": "workflow_dispatch",
        }
        values.update(overrides)
        return heal.argparse.Namespace(**values)

    def run_heal(self, client, now=NOW, **overrides):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}, clear=False):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = heal.run(self.args(**overrides), now=now, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_heals_one_missed_job(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(len(client.dispatches), 1)
        path, data = client.dispatches[0]
        self.assertEqual(
            path,
            "/repos/%s/actions/workflows/heartbeat.yml/dispatches" % REPO,
        )
        self.assertEqual(data, {"ref": "main"})
        self.assertIn("dispatched heartbeat.yml", out)
        self.assertIn("Apollyon heartbeat", out)
        self.assertIn("checked 1 workflow(s); dispatched 1; skipped 0", out)
        with open(self.state, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertIn(
            "heal|%s|.github/workflows/heartbeat.yml" % REPO,
            state["dispatches"],
        )
        self.assertEqual(len(client.issue_posts), 1)
        title = client.issue_posts[0][1]["title"]
        body = client.issue_posts[0][1]["body"]
        self.assertEqual(title, "Missed schedule healing")
        self.assertIn("<!-- schedule-heal-summary -->", body)
        self.assertIn("heartbeat.yml", body)
        self.assertIn("Checked 1 workflow(s); dispatched 1; skipped 0.", body)
        self.assertEqual(client.issue_posts[0][1]["assignees"], ["KingVacua"])

    def test_skips_job_inside_gap(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=10)})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertIn("inside expected gap", out)
        self.assertIn("checked 1 workflow(s); dispatched 0; skipped 1", out)
        self.assertFalse(os.path.exists(self.state))

    def test_fixture_twice_cron_gap_flags_and_would_dispatch(self):
        # The fixture workflow has a 15 minute cron gap. At twice that gap
        # (30 minutes old) the check must flag it and say it would dispatch.
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=30)})
        code, out, err = self.run_heal(client, dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(client.dispatches, [])
        self.assertIn("dry-run: would dispatch heartbeat.yml", out)
        self.assertIn("last run 30m old, expected gap 15m", out)
        self.assertIn("dispatched 0; skipped 0; dry_run=true", out)

    def test_fixture_one_minute_over_cron_gap_not_flagged(self):
        # One minute over the 15 minute cron gap is scheduler noise, not a
        # missed schedule: 16 minutes old must not be flagged or dispatched.
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=16)})
        code, out, err = self.run_heal(client, dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(client.dispatches, [])
        self.assertNotIn("would dispatch", out)
        self.assertIn("inside expected gap", out)
        self.assertIn("dispatched 0; skipped 1", out)

    def test_gap_derives_from_cron_and_checks_hand_listed_gap(self):
        workflow = {"crons": [CRON], "period_minutes": 15}
        self.assertEqual(heal.workflow_gap_minutes(workflow, NOW), 15)
        for listed in (14, 15, 16, "15", "15m"):
            with self.subTest(listed=listed):
                self.assertEqual(
                    heal.workflow_gap_minutes(
                        {"crons": [CRON], "period_minutes": listed}, NOW
                    ),
                    15,
                )
        for listed in (None, "", "fifteen", 0, -1, 13, 17):
            with self.subTest(listed=listed):
                with self.assertRaises(ValueError):
                    heal.workflow_gap_minutes(
                        {"crons": [CRON], "period_minutes": listed}, NOW
                    )
        with self.assertRaises(ValueError):
            heal.workflow_gap_minutes({"period_minutes": 15}, NOW)
        with self.assertRaises(ValueError):
            heal.workflow_gap_minutes(
                {"crons": ["bad cron"], "period_minutes": 15}, NOW
            )

    def test_bad_hand_listed_gap_fails_check_and_does_not_dispatch(self):
        valid = {
            "name": "Apollyon heartbeat",
            "file": "heartbeat.yml",
            "path": ".github/workflows/heartbeat.yml",
            "crons": [CRON],
            "period_minutes": 15,
            "dispatchable": True,
            "parked": False,
        }
        cases = (
            ("missing", lambda item: item.pop("period_minutes"), "missing"),
            (
                "unparseable",
                lambda item: item.update(period_minutes="fifteen"),
                "cannot be parsed",
            ),
            (
                "differs",
                lambda item: item.update(period_minutes=17),
                "differs from the cron gap",
            ),
        )
        for label, mutate, message in cases:
            with self.subTest(label=label):
                workflow = dict(valid)
                mutate(workflow)

                def fake_scheduled_workflows(root, now, errors=None, item=workflow):
                    return [dict(item)]

                client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=30)})
                with mock.patch.object(
                    heal,
                    "scheduled_workflows",
                    side_effect=fake_scheduled_workflows,
                ):
                    code, out, err = self.run_heal(client)
                self.assertEqual(code, 1, out + err)
                self.assertEqual(client.dispatches, [])
                self.assertEqual(client.issue_posts, [])
                self.assertIn(message, err)
                self.assertIn("dispatched 0; skipped 1", out)

    def test_refuses_second_dispatch_inside_hour(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.dispatches), 1)
        later = NOW + dt.timedelta(minutes=20)
        second = FakeClient(
            {"heartbeat.yml": completed_run(minutes_ago=60, now=later)}
        )
        code, out, err = self.run_heal(second, now=later)
        self.assertEqual(code, 0, err)
        self.assertEqual(second.dispatches, [])
        self.assertIn("cooldown", out)
        self.assertIn("heartbeat.yml", out)

    def test_refuses_repo_it_does_not_own(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, out, err = self.run_heal(client, repo="KingVacua/Stocks-Financial")
        self.assertEqual(code, 1)
        self.assertEqual(client.calls, [])
        self.assertEqual(client.dispatches, [])
        self.assertIn("refusing repository", err)
        self.assertIn(REPO, err)
        self.assertFalse(os.path.exists(self.state))

    def test_dry_run_writes_nothing_and_prints_would_dispatch(self):
        client = FakeClient({"heartbeat.yml": completed_run(minutes_ago=40)})
        code, out, err = self.run_heal(client, dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(client.patches, [])
        self.assertIn("dry-run: would dispatch heartbeat.yml", out)
        self.assertIn("dispatched 0; skipped 0; dry_run=true", out)
        self.assertFalse(os.path.exists(self.state))

    def test_summary_issue_is_updated_in_place(self):
        existing = {
            "number": 12,
            "title": "Missed schedule healing",
            "body": "<!-- schedule-heal-summary -->\nold\n",
            "state": "open",
        }
        client = FakeClient(
            {"heartbeat.yml": completed_run(minutes_ago=40)},
            issues=[existing],
        )
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.patches), 1)
        self.assertIn("/repos/%s/issues/12" % REPO, client.patches[0][0])
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(len(client.comments), 1)
        self.assertIn("/repos/%s/issues/12/comments" % REPO, client.comments[0][0])
        self.assertIn("Schedule healing facts changed", client.comments[0][1]["body"])
        self.assertIn("updated", out)
        self.assertEqual(len(client.issues), 1)
        self.assertIn("heartbeat.yml", client.issues[0]["body"])

    def test_issue_comment_only_when_facts_change(self):
        healed = [
            {
                "file": "heartbeat.yml",
                "name": "Apollyon heartbeat",
                "age_minutes": 40,
                "gap_minutes": 15,
            }
        ]
        body = heal.render_summary(REPO, healed, NOW, checked=1, skipped=0)
        existing = {
            "number": 12,
            "title": "Missed schedule healing",
            "body": body,
            "state": "open",
        }
        client = FakeClient(
            {"heartbeat.yml": completed_run(minutes_ago=40)},
            issues=[existing],
        )
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.dispatches), 1)
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(client.patches, [])
        self.assertEqual(client.comments, [])
        self.assertIn("summary issue unchanged", out)
        self.assertEqual(len(client.issues), 1)

    def test_issue_never_duplicated_when_existing_issue_is_closed(self):
        existing = {
            "number": 12,
            "title": "Old title with marker",
            "body": "<!-- schedule-heal-summary -->\nold\n",
            "state": "closed",
        }
        client = FakeClient(
            {"heartbeat.yml": completed_run(minutes_ago=40)},
            issues=[existing],
        )
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.issue_posts, [])
        self.assertEqual(len(client.issues), 1)
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(client.patches[0][0], "/repos/%s/issues/12" % REPO)
        self.assertEqual(client.patches[0][1].get("state"), "open")
        self.assertEqual(len(client.comments), 1)
        self.assertIn("updated", out)

    def test_new_workflow_without_completed_run_is_skipped(self):
        client = FakeClient({"heartbeat.yml": []})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("no completed run on main yet", out)

    def test_new_workflow_with_no_run_history_is_left_alone(self):
        client = FakeClient({"heartbeat.yml": []})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertIn("no completed run on main yet; new workflows are left alone", out)
        self.assertIn("checked 1 workflow(s); dispatched 0; skipped 1", out)

    def test_skips_workflow_whose_newest_run_is_queued(self):
        client = FakeClient({"heartbeat.yml": active_run("queued")})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertIn("newest run is queued or in progress (queued)", out)
        for method, path in client.calls:
            if method == "GET":
                self.assertNotIn("status=completed", path)

    def test_skips_workflow_whose_newest_run_is_in_progress(self):
        client = FakeClient({"heartbeat.yml": active_run("in_progress")})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.issue_posts, [])
        self.assertIn("newest run is queued or in progress (in_progress)", out)
        for method, path in client.calls:
            if method == "GET":
                self.assertNotIn("status=completed", path)

    def test_skips_workflow_with_any_active_run_even_when_newest_is_completed(self):
        runs = completed_run(minutes_ago=40) + active_run(
            "queued", minutes_ago=50, run_id=9
        )
        client = FakeClient({"heartbeat.yml": runs})
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("queued or in progress", out)
        self.assertIn("dispatched 0; skipped 1", out)

    def test_skips_run_skipped_by_quota_or_billing(self):
        cases = (
            (
                "skipped",
                completed_run(minutes_ago=400, conclusion="skipped"),
                {},
                {},
            ),
            (
                "billing",
                completed_run(minutes_ago=400, conclusion="failure", run_id=77),
                {"77": [{"id": 99, "steps": []}]},
                {
                    "99": [
                        {
                            "message": "The job was not started because recent account "
                            "payments have failed or your spending limit needs to be increased."
                        }
                    ]
                },
            ),
        )
        for label, runs, jobs, annotations in cases:
            with self.subTest(label=label):
                client = FakeClient(
                    {"heartbeat.yml": runs},
                    jobs_by_run=jobs,
                    annotations_by_job=annotations,
                )
                code, out, err = self.run_heal(client)
                self.assertEqual(code, 0, err)
                self.assertEqual(client.dispatches, [])
                self.assertEqual(client.issue_posts, [])
                self.assertIn(
                    "last run was skipped by the runner quota or billing", out
                )
                self.assertIn("not counted as a missed schedule", out)
                self.assertIn("dispatched 0; skipped 1", out)
                self.assertFalse(os.path.exists(self.state))

    def test_dispatch_403_and_422_print_one_line_and_do_not_duplicate_issue(self):
        import urllib.error

        class Response:
            def __init__(self, data):
                self.data = data

            def read(self):
                return self.data

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        existing = {
            "number": 12,
            "title": "Missed schedule healing",
            "body": "<!-- schedule-heal-summary -->\nold\n",
            "state": "open",
        }
        for status in (403, 422):
            with self.subTest(status=status):
                requests = []
                real = heal.Client("token")

                def fake_urlopen(request, timeout=30):
                    url = getattr(request, "full_url", request)
                    method = getattr(request, "get_method", lambda: "GET")()
                    requests.append((method, url))
                    if method == "GET" and "/actions/workflows/" in url:
                        return Response(b'{"workflow_runs": ' + json.dumps(
                            completed_run(minutes_ago=40)
                        ).encode() + b"}")
                    if method == "GET" and "/issues?" in url:
                        return Response(json.dumps([existing]).encode())
                    if method == "GET" and "/jobs" in url:
                        return Response(b'{"jobs": []}')
                    if method == "POST" and url.endswith("/dispatches"):
                        raise urllib.error.HTTPError(
                            url, status, "Forbidden" if status == 403 else "Unprocessable", {}, None
                        )
                    raise AssertionError("unexpected request %s %s" % (method, url))

                out = io.StringIO()
                err = io.StringIO()
                with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}, clear=False):
                    with mock.patch("urllib.request.urlopen", fake_urlopen):
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = heal.run(self.args(), now=NOW, client=real)
                lines = [line for line in out.getvalue().splitlines() if "dispatch failed" in line]
                self.assertEqual(code, 0, err.getvalue())
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(len(lines), 1, out.getvalue())
                self.assertIn("dispatch failed for heartbeat.yml", lines[0])
                self.assertIn("HTTP %d" % status, lines[0])
                self.assertFalse(any(method == "PATCH" for method, _url in requests))
                self.assertFalse(any(url.endswith("/comments") for _m, url in requests))
                self.assertFalse(any(method == "POST" and "/issues" in url for method, url in requests))
                self.assertFalse(os.path.exists(self.state))

    def test_workflow_without_dispatch_trigger_is_skipped(self):
        self.write_workflow("plain.yml", "Plain job", CRON, dispatch=False)
        client = FakeClient(
            {
                "heartbeat.yml": completed_run(minutes_ago=10),
                "plain.yml": completed_run(minutes_ago=40),
            }
        )
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("no workflow_dispatch trigger", out)
        self.assertFalse(
            any("plain.yml" in urllib.parse.unquote(path) for _m, path in client.calls)
        )

    def test_healer_never_dispatches_itself(self):
        self.write_workflow(
            "heal-schedules.yml", "heal missed schedules", "1,31 * * * *"
        )
        client = FakeClient(
            {
                "heartbeat.yml": completed_run(minutes_ago=10),
                "heal-schedules.yml": completed_run(minutes_ago=400),
            }
        )
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.dispatches, [])
        self.assertIn("this is the healer workflow", out)


class HealOwnSchedulesCheckTest(unittest.TestCase):
    """P62 break tests: weaken the shared own-repo healer or workflow and P62 fails."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.copy_repo()

    def copy_repo(self):
        os.makedirs(os.path.join(self.root, "scripts"), exist_ok=True)
        os.makedirs(os.path.join(self.root, ".github", "workflows"), exist_ok=True)
        os.makedirs(os.path.join(self.root, "tests"), exist_ok=True)
        shutil.copy(
            os.path.join(ROOT, "scripts", "heal_missed_schedules.py"),
            os.path.join(self.root, "scripts", "heal_missed_schedules.py"),
        )
        shutil.copy(
            os.path.join(ROOT, ".github", "workflows", "heal-schedules.yml"),
            os.path.join(self.root, ".github", "workflows", "heal-schedules.yml"),
        )
        with open(
            os.path.join(self.root, "tests", "test_heal_own_schedules.py"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(
                "def test_heals_one_missed_job():\n    pass\n"
                "def test_skips_job_inside_gap():\n    pass\n"
                "def test_refuses_second_dispatch_inside_hour():\n    pass\n"
                "def test_refuses_repo_it_does_not_own():\n    pass\n"
                "def test_skips_workflow_whose_newest_run_is_queued():\n    pass\n"
                "def test_skips_workflow_whose_newest_run_is_in_progress():\n    pass\n"
                "def test_skips_workflow_with_any_active_run_even_when_newest_is_completed():\n    pass\n"
                "def test_skips_run_skipped_by_quota_or_billing():\n    pass\n"
                "def test_new_workflow_with_no_run_history_is_left_alone():\n    pass\n"
                "def test_dispatch_403_and_422_print_one_line_and_do_not_duplicate_issue():\n    pass\n"
                "def test_issue_comment_only_when_facts_change():\n    pass\n"
            )

    def path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def replace(self, rel, old, new):
        with open(self.path(rel), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(old, text)
        with open(self.path(rel), "w", encoding="utf-8") as handle:
            handle.write(text.replace(old, new))

    def findings(self):
        return heal.check_findings(self.root, REPO)

    def test_canonical_healer_passes_p62(self):
        self.assertEqual(heal.check_findings(ROOT, "KingVacua/pre-push-audit"), [])

    def test_hourly_cron_fails_p62(self):
        self.replace(
            ".github/workflows/heal-schedules.yml",
            "cron: '1,31 * * * *'",
            "cron: '1 * * * *'",
        )
        findings = self.findings()
        self.assertTrue(any(item[2] == "P62" for item in findings))
        self.assertTrue(
            any("every 30 minutes" in item[3] for item in findings), findings
        )

    def test_missing_dry_run_fails_p62(self):
        self.replace("scripts/heal_missed_schedules.py", "--dry-run", "--not-dry")
        findings = self.findings()
        self.assertTrue(any("--dry-run" in item[3] for item in findings), findings)

    def test_missing_own_repo_mode_fails_p62(self):
        self.replace("scripts/heal_missed_schedules.py", "--own-repo", "--not-own")
        findings = self.findings()
        self.assertTrue(any("--own-repo" in item[3] for item in findings), findings)

    def test_cooldown_change_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "DEFAULT_COOLDOWN_MINUTES = 60",
            "DEFAULT_COOLDOWN_MINUTES = 30",
        )
        findings = self.findings()
        self.assertTrue(any("one hour" in item[3] for item in findings), findings)

    def test_missing_safety_test_fails_p62(self):
        self.replace(
            "tests/test_heal_own_schedules.py",
            "def test_skips_job_inside_gap():\n    pass\n",
            "",
        )
        findings = self.findings()
        self.assertTrue(
            any("test_skips_job_inside_gap" in item[3] for item in findings),
            findings,
        )

    def test_missing_active_run_skip_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "newest run is queued or in progress",
            "newest run is unknown",
        )
        findings = self.findings()
        self.assertTrue(
            any("queued or in progress" in item[3] for item in findings),
            findings,
        )

    def test_completed_only_query_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            '"?branch=main&per_page=10"',
            '"?branch=main&status=completed&per_page=1"',
        )
        findings = self.findings()
        self.assertTrue(
            any("filter to completed runs" in item[3] and "K-83" in item[3] for item in findings),
            findings,
        )

    def test_removing_active_run_scan_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "active = _active_run_status(payload)",
            "active = ''",
        )
        findings = self.findings()
        self.assertTrue(
            any("check every recent run for an active status" in item[3] for item in findings),
            findings,
        )

    def test_removing_skipped_run_skip_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "last run was skipped by the runner quota or billing",
            "last run was ignored",
        )
        findings = self.findings()
        self.assertTrue(
            any("skipped or blocked by the runner quota or billing" in item[3] for item in findings),
            findings,
        )

    def test_removing_no_history_rule_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "new workflows are left alone",
            "new workflows are dispatched",
        )
        findings = self.findings()
        self.assertTrue(
            any("no run history on main" in item[3] for item in findings), findings
        )

    def test_removing_dispatch_error_line_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "dispatch failed for",
            "dispatch error for",
        )
        findings = self.findings()
        self.assertTrue(
            any("failed dispatch" in item[3] and "403 or 422" in item[3] for item in findings),
            findings,
        )

    def test_removing_issue_facts_compare_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "same_facts and was_open",
            "False and was_open",
        )
        findings = self.findings()
        self.assertTrue(
            any("leave the summary issue alone" in item[3] for item in findings),
            findings,
        )

    def test_removing_issue_comment_line_fails_p62(self):
        self.replace(
            "scripts/heal_missed_schedules.py",
            "Schedule healing facts changed",
            "Facts changed",
        )
        findings = self.findings()
        self.assertTrue(
            any("one comment when the issue facts change" in item[3] for item in findings),
            findings,
        )


class HealWorkflowRulesTest(unittest.TestCase):
    """The healer workflow is checked by P78, P83, P79 and P81 like every workflow."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        shutil.copy(
            os.path.join(ROOT, ".github", "workflows", "heal-schedules.yml"),
            os.path.join(folder, "heal-schedules.yml"),
        )
        self_check = os.path.join(self.root, ".github", "self-check")
        os.makedirs(self_check, exist_ok=True)
        shutil.copy(
            os.path.join(ROOT, ".github", "self-check", "heal_missed_schedules.py"),
            os.path.join(self_check, "heal_missed_schedules.py"),
        )
        self.path = os.path.join(folder, "heal-schedules.yml")

    def replace(self, old, new):
        with open(self.path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(old, text)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text.replace(old, new, 1))

    def test_heal_workflow_passes_p78_p83_p79_p81(self):
        self.assertEqual(p78.check_findings(self.root, REPO), [])
        self.assertEqual(p83.check_findings(self.root, REPO), [])
        self.assertEqual(p79.check_p79(self.root, REPO), [])
        self.assertEqual(
            p81.check_findings(
                self.root, REPO, "token", lambda repo, token: ("ok", set(), set())
            ),
            [],
        )

    def test_p78_requires_ref_or_p29_group_for_healer(self):
        self.replace("group: status-writers-main", "group: heal-schedules")
        findings = p78.check_findings(self.root, REPO)
        self.assertTrue(
            any(item[2] == "P78" and "ref key" in item[3] for item in findings), findings
        )

    def test_p83_rejects_healer_timeout_above_60(self):
        self.replace("timeout-minutes: 10", "timeout-minutes: 61")
        findings = p83.check_findings(self.root, REPO)
        self.assertTrue(
            any(item[2] == "P83" and "timeout-minutes" in item[3] for item in findings),
            findings,
        )
        self.replace("timeout-minutes: 61", "timeout-minutes: 60")
        self.assertEqual(p83.check_findings(self.root, REPO), [])

    def test_p79_rejects_unused_write_scope_on_healer(self):
        self.replace(
            "      issues: write    # create or update one summary issue in this repository\n",
            "      issues: write    # create or update one summary issue in this repository\n"
            "      packages: write\n",
        )
        findings = p79.check_p79(self.root, REPO)
        self.assertTrue(
            any("P79" in line and "packages" in line for line in findings),
            findings,
        )

    def test_p81_rejects_missing_secret_in_healer(self):
        self.replace(
            "  HEAL_STATE: status/heal.json\n",
            "  HEAL_STATE: status/heal.json\n"
            "  MISSING_TOKEN: ${{ secrets.DOES_NOT_EXIST }}\n",
        )
        findings = p81.check_findings(
            self.root, REPO, "token", lambda repo, token: ("ok", set(), set())
        )
        self.assertTrue(
            any(
                item[2] == "P81"
                and "secrets DOES_NOT_EXIST" in item[3]
                and item[0].endswith("heal-schedules.yml")
                for item in findings
            ),
            findings,
        )


class HealWorkflowCheckTest(unittest.TestCase):
    """P63 tests: missing healer, cron clash and clean repo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, ".github", "workflows"), exist_ok=True)

    def write_workflow(self, filename, name, cron):
        path = os.path.join(self.root, ".github", "workflows", filename)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                "name: %s\n"
                "on:\n"
                "  schedule:\n"
                "    - cron: '%s'\n"
                "  workflow_dispatch:\n"
                "jobs:\n"
                "  a:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: echo ok\n" % (name, cron)
            )

    def test_missing_healer_fails_p63(self):
        self.write_workflow("self-check.yml", "self-check", CRON)
        findings = p63.check_findings(self.root, REPO)
        self.assertTrue(any(item[2] == "P63" for item in findings))
        self.assertTrue(
            any("no .github/workflows/heal-schedules.yml" in item[3] for item in findings),
            findings,
        )

    def test_clashing_healer_cron_fails_p63(self):
        self.write_workflow("self-check.yml", "self-check", "1,31 * * * *")
        self.write_workflow("heal-schedules.yml", "heal missed schedules", "1,31 * * * *")
        findings = p63.check_findings(self.root, REPO)
        self.assertTrue(any(item[2] == "P63" for item in findings))
        self.assertTrue(
            any("both fire at minute :01 UTC" in item[3] for item in findings), findings
        )

    def test_clean_repo_passes_p63(self):
        self.write_workflow("self-check.yml", "self-check", CRON)
        self.write_workflow("heartbeat.yml", "heartbeat", "12,42 * * * *")
        self.write_workflow("heal-schedules.yml", "heal missed schedules", "1,31 * * * *")
        self.assertEqual(p63.check_findings(self.root, REPO), [])

    def test_canonical_repo_passes_p63(self):
        self.assertEqual(
            p63.check_findings(ROOT, "KingVacua/pre-push-audit"), []
        )


if __name__ == "__main__":
    unittest.main()
