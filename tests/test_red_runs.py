"""Tests for scripts/red_runs.py, the repeatable red-runs audit."""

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

import red_runs  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "red_runs")
NOW = dt.datetime(2026, 12, 17, 10, 37, 6, tzinfo=dt.timezone.utc)
GRAPHIC = "KingVacua/VacuaInterval-GraphicNovel"
CANON = "KingVacua/VacuaInterval-Canon"


def run_fixture(case, extra=None, client=None, now=NOW):
    fixture = os.path.join(FIXTURES, case) if not os.path.isabs(case) else case
    argv = ["--fixture", fixture, "--days", "7"] + list(extra or [])
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = red_runs.main(argv, client=client, now=now)
    return code, out.getvalue(), err.getvalue()


class RedRunsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def path(self, name):
        return os.path.join(self.temp.name, name)

    def test_k39_fixture_reproduces_five_groups_and_names_k39_with_p49(self):
        client = red_runs.FixtureClient(os.path.join(FIXTURES, "k39"))
        md_path = self.path("k39.md")
        json_path = self.path("k39.json")
        code, out, err = run_fixture(
            "k39",
            ["--write", md_path, "--json", json_path],
            client=client,
        )
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 2)
        self.assertEqual(report["runs_collected"], 10)
        self.assertEqual(report["dropped_current_head"], 0)
        self.assertEqual(report["dropped_paid"], 0)
        self.assertEqual(report["dropped_quota"], 0)
        self.assertEqual(report["included_runs"], 10)
        self.assertEqual(report["approval_expired_count"], 0)
        self.assertEqual(len(report["groups"]), 5)
        repos = {group["repo"] for group in report["groups"]}
        self.assertEqual(repos, {GRAPHIC, CANON})
        for group in report["groups"]:
            self.assertEqual(group["count"], 2)
            self.assertIn("K-39", group["cause"])
            self.assertIn("P49", group["cause"])
            self.assertIn("K-39", group["known_causes"])
            self.assertFalse(group["new"])
        self.assertIn("K-39", report["top_cause"]["display"])
        self.assertIn("P49", report["top_cause"]["display"])
        self.assertEqual(report["top_cause"]["runs"], 10)
        self.assertIn("2 repos checked", out)
        self.assertIn("10 runs collected", out)
        self.assertIn("5 groups included", out)
        self.assertIn("K-39", out)
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("# Red runs outside the main head", markdown)
        self.assertIn("| Repo | Workflow file | Event | Count | Latest run | Key error line | Cause |", markdown)
        self.assertIn("`roles.json: member 'dependabot[bot]' is not listed (missing role)`", markdown)
        self.assertIn("`FAIL: roles (FAILED (failures=4))`", markdown)
        self.assertIn(GRAPHIC, markdown)
        self.assertIn(CANON, markdown)

    def test_filters_drop_billing_quota_and_current_head_and_mark_approval(self):
        md_path = self.path("filters.md")
        json_path = self.path("filters.json")
        client = red_runs.FixtureClient(os.path.join(FIXTURES, "filters"))
        code, out, err = run_fixture(
            "filters", ["--write", md_path, "--json", json_path], client=client
        )
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["runs_collected"], 4)
        self.assertEqual(report["conclusions"], {"failure": 4, "timed_out": 0})
        self.assertEqual(report["dropped_current_head"], 1)
        self.assertEqual(report["dropped_paid"], 1)
        self.assertEqual(report["paid_by_repo"], {GRAPHIC: 1})
        self.assertEqual(report["dropped_quota"], 1)
        self.assertIn("rate limit", report["quota_runs"][0]["line"].lower())
        self.assertEqual(report["included_runs"], 1)
        self.assertEqual(report["approval_expired_count"], 1)
        self.assertEqual(len(report["groups"]), 1)
        group = report["groups"][0]
        self.assertEqual(group["run_ids"], [6004])
        self.assertIn("approval expired", group["cause"].lower())
        self.assertTrue(group["approval_expired"])
        self.assertFalse(group["new"])
        self.assertIn("dropped 1 current main head, 1 billing, 1 quota", out)
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("K-27", markdown)
        self.assertIn("K-30", markdown)
        self.assertIn("approval expired", markdown.lower())
        self.assertNotIn("actions/runs/6001", markdown)
        self.assertNotIn("actions/runs/6002", markdown)
        self.assertNotIn("| 1 | [6003]", markdown)

    def test_old_main_head_run_is_ignored(self):
        json_path = self.path("old.json")
        code, out, err = run_fixture("filters", ["--json", json_path])
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        all_ids = [run_id for group in report["groups"] for run_id in group["run_ids"]]
        self.assertNotIn(6001, all_ids)
        self.assertEqual(report["dropped_current_head"], 1)

    def test_clean_case_writes_no_findings_and_opens_nothing(self):
        md_path = self.path("clean.md")
        json_path = self.path("clean.json")
        client = red_runs.FixtureClient(os.path.join(FIXTURES, "clean"))
        code, out, err = run_fixture(
            "clean",
            ["--write", md_path, "--json", json_path, "--issues"],
            client=client,
        )
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["included_runs"], 0)
        self.assertEqual(report["issue_actions"], [])
        self.assertEqual(client.posts, [])
        self.assertIn("No findings.", out.splitlines())
        self.assertIn("0 groups included", out)
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("No findings.", markdown)

    def test_rate_limit_retries_once_stops_and_writes_no_report(self):
        md_path = self.path("rate.md")
        json_path = self.path("rate.json")
        with open(md_path, "w", encoding="utf-8") as handle:
            handle.write("OLD REPORT\n")
        client = red_runs.FixtureClient(os.path.join(FIXTURES, "rate_limit"))
        code, out, err = run_fixture(
            "rate_limit", ["--write", md_path, "--json", json_path], client=client
        )
        self.assertEqual(code, 1)
        combined = out + err
        self.assertIn("rate limit", combined.lower())
        self.assertIn("Retrying once", combined)
        self.assertIn("Retried once and stopped", combined)
        self.assertIn("No report was written", combined)
        self.assertNotIn("Traceback", combined)
        self.assertEqual(client.rate_limit_attempts, 2)
        with open(md_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "OLD REPORT\n")
        self.assertFalse(os.path.exists(json_path))
        self.assertEqual(
            [name for name in os.listdir(self.temp.name) if name.startswith(".red-runs-")],
            [],
        )

    def test_non_rate_limit_api_error_is_incomplete_and_never_clean(self):
        folder = self.path("api_error")
        os.makedirs(os.path.join(folder, "runs"))
        with open(os.path.join(folder, "repos.txt"), "w", encoding="utf-8") as handle:
            handle.write("KingVacua/Broken\n")
        with open(
            os.path.join(folder, "runs", "KingVacua__Broken.json"),
            "w",
            encoding="utf-8",
        ) as handle:
            json.dump(
                {
                    "repo": "KingVacua/Broken",
                    "api_error": {"code": 500, "message": "Server Error"},
                },
                handle,
            )
        md_path = self.path("api.md")
        json_path = self.path("api.json")
        client = red_runs.FixtureClient(folder)
        code, out, err = run_fixture(
            folder, ["--write", md_path, "--json", json_path], client=client
        )
        self.assertEqual(code, 1)
        self.assertIn("HTTP 500", err)
        self.assertIn("KingVacua/Broken", err)
        self.assertNotIn("No findings.", out)
        self.assertNotIn("Traceback", out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["skipped_repos"][0]["repo"], "KingVacua/Broken")
        self.assertEqual(report["api_errors"], [])
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertNotIn("No findings.", markdown)

    def test_failed_job_log_api_call_is_its_own_error_and_exits_nonzero(self):
        folder = self.path("log_error")
        os.makedirs(os.path.join(folder, "runs"))
        with open(os.path.join(folder, "repos.txt"), "w", encoding="utf-8") as handle:
            handle.write("KingVacua/LogBroken\n")
        with open(
            os.path.join(folder, "runs", "KingVacua__LogBroken.json"),
            "w",
            encoding="utf-8",
        ) as handle:
            json.dump(
                {
                    "repo": "KingVacua/LogBroken",
                    "main_head": "a" * 40,
                    "runs": [
                        {
                            "id": 7101,
                            "name": "ci",
                            "path": ".github/workflows/ci.yml",
                            "event": "push",
                            "head_branch": "work",
                            "head_sha": "b" * 40,
                            "status": "completed",
                            "conclusion": "failure",
                            "created_at": "2026-12-16T10:00:00Z",
                            "html_url": "https://github.com/KingVacua/LogBroken/actions/runs/7101",
                        }
                    ],
                    "jobs": {
                        "7101": [
                            {"id": 9101, "name": "checks", "conclusion": "failure"}
                        ]
                    },
                    "logs": {},
                },
                handle,
            )
        json_path = self.path("logerror.json")
        code, out, err = run_fixture(folder, ["--json", json_path])
        self.assertEqual(code, 1)
        self.assertIn("red runs audit incomplete", err)
        self.assertIn("HTTP 404", err)
        self.assertNotIn("No findings.", out)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["api_errors"][0]["repo"], "KingVacua/LogBroken")

    def test_failed_issue_api_call_is_reported_and_exits_nonzero(self):
        class FailingIssueClient(red_runs.FixtureClient):
            def create_issue(self, repo, title, body, assignees):
                raise red_runs.ApiError("HTTP 422 on POST /repos/%s/issues: body too long" % repo)

        client = FailingIssueClient(os.path.join(FIXTURES, "new_cause"))
        md_path = self.path("issuefail.md")
        code, out, err = run_fixture(
            "new_cause",
            ["--issues", "--write", md_path],
            client=client,
        )
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)
        self.assertIn("could not open the new red-runs issue", err)
        self.assertIn("HTTP 422", err)
        self.assertNotIn("No findings.", out)
        self.assertFalse(os.path.exists(md_path))

    def test_new_issue_body_is_truncated_to_github_limit(self):
        client = red_runs.FixtureClient(os.path.join(FIXTURES, "new_cause"))
        report = {
            "date": "2026-12-17",
            "included_runs": 1,
            "groups": [
                {
                    "repo": "KingVacua/example",
                    "workflow_file": ".github/workflows/ci.yml",
                    "event": "push",
                    "count": 1,
                    "latest_run_id": 1,
                    "latest_url": "https://github.com/KingVacua/example/actions/runs/1",
                    "key_line": "Error: x" * 10000,
                    "cause": "new - unclassified failure",
                    "new": True,
                    "approval_expired": False,
                }
            ],
            "top_group": {
                "repo": "KingVacua/example",
                "workflow_file": ".github/workflows/ci.yml",
                "event": "push",
                "count": 1,
                "latest_run": "[1](https://github.com/KingVacua/example/actions/runs/1)",
                "key_line": "Error: x" * 10000,
                "cause": "new - unclassified failure",
            },
        }
        red_runs.apply_issue_actions(client, report, "KingVacua/pre-push-audit", "KingVacua", "2026-12-17", "reports/red-runs.md")
        payload = client.posts[0][1]
        self.assertLessEqual(len(payload["body"]), 65000)
        self.assertIn("red-runs-audit:2026-12-17", payload["body"].splitlines())
        self.assertIn("truncated to fit GitHub", payload["body"])

    def test_new_unknown_group_opens_one_issue_for_kingvacua_with_marker(self):
        md_path = "reports/red-runs.md"
        client = red_runs.FixtureClient(os.path.join(FIXTURES, "new_cause"))
        code, out, err = run_fixture(
            "new_cause",
            ["--issues", "--write", self.path("new.md")],
            client=client,
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(client.posts), 1)
        kind, payload = client.posts[0]
        self.assertEqual(kind, "issue")
        self.assertEqual(payload["title"], "Red runs audit: 2026-12-17")
        self.assertEqual(payload["assignees"], ["KingVacua"])
        lines = payload["body"].splitlines()
        self.assertIn("red-runs-audit:2026-12-17", lines)
        self.assertEqual(lines[0], "red-runs-audit:2026-12-17")
        self.assertIn("Top group", payload["body"])
        self.assertIn("Report path", payload["body"])
        self.assertIn("| Repo | Workflow file | Event | Count | Latest run | Key error line | Cause |", payload["body"])
        self.assertIn("KingVacua/vacua-site", payload["body"])
        self.assertIn("new - unclassified failure", payload["body"])
        self.assertEqual(len(client.issues_state), 1)
        self.assertIn("Opened issue", out)

    def test_comment_only_when_cause_is_already_tracked_by_open_issue(self):
        case = self.path("k39_tracked")
        shutil.copytree(os.path.join(FIXTURES, "k39"), case)
        with open(os.path.join(case, "issues.json"), "w", encoding="utf-8") as handle:
            json.dump(
                [
                    {
                        "number": 61,
                        "title": "Repeat failure: roles check",
                        "body": "This open issue tracks K-39 in GraphicNovel and Canon.",
                        "state": "open",
                        "comments": [],
                    }
                ],
                handle,
            )
        client = red_runs.FixtureClient(case)
        code, out, err = run_fixture(
            case, ["--issues", "--write", self.path("tracked.md")], client=client
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(client.posts), 1)
        kind, payload = client.posts[0]
        self.assertEqual(kind, "comment")
        self.assertEqual(payload["number"], 61)
        self.assertIn("red-runs-audit:2026-12-17", payload["body"].splitlines())
        self.assertIn("K-39", payload["body"])
        self.assertIn("5 group(s)", payload["body"])
        self.assertEqual(len(client.issues_state), 1)
        self.assertIn("Commented on open issue #61", out)

    def test_no_duplicate_issue_or_comment_on_rerun_same_date(self):
        case = self.path("new_cause_rerun")
        shutil.copytree(os.path.join(FIXTURES, "new_cause"), case)
        marker_body = "red-runs-audit:2026-12-17\n\n# Red runs audit: 2026-12-17\n\n- Top group: earlier run\n"
        with open(os.path.join(case, "issues.json"), "w", encoding="utf-8") as handle:
            json.dump(
                [
                    {
                        "number": 90,
                        "title": "Red runs audit: 2026-12-17",
                        "body": marker_body,
                        "state": "open",
                        "comments": [],
                    }
                ],
                handle,
            )
        client = red_runs.FixtureClient(case)
        code, out, err = run_fixture(
            case, ["--issues", "--write", self.path("rerun.md")], client=client
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client.posts, [])
        self.assertEqual(len(client.issues_state), 1)
        self.assertIn("No duplicate issue", out)

        tracked = self.path("k39_comment_rerun")
        shutil.copytree(os.path.join(FIXTURES, "k39"), tracked)
        with open(os.path.join(tracked, "issues.json"), "w", encoding="utf-8") as handle:
            json.dump(
                [
                    {
                        "number": 61,
                        "title": "Repeat failure: roles check",
                        "body": "Tracking K-39.",
                        "state": "open",
                        "comments": [
                            {"body": "red-runs-audit:2026-12-17\n\nEarlier audit comment.\n"}
                        ],
                    }
                ],
                handle,
            )
        comment_client = red_runs.FixtureClient(tracked)
        code, out, err = run_fixture(
            tracked,
            ["--issues", "--write", self.path("comment_rerun.md")],
            client=comment_client,
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(comment_client.posts, [])
        self.assertIn("No duplicate comment on issue #61", out)

    def test_scope_runs_sends_a_real_iso_created_filter(self):
        seen = []

        class RecordingClient:
            def get(self, path):
                seen.append(path)
                return {"total_count": 0, "workflow_runs": []}

        since = NOW - dt.timedelta(days=7)
        runs = red_runs.scope_runs(RecordingClient(), "KingVacua/Orca", since)
        self.assertEqual(runs, [])
        self.assertEqual(len(seen), 2)
        for path in seen:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
            self.assertEqual(query["created"], [">=2026-12-10T10:37:06Z"])
            self.assertNotIn("unknown", path)

    def test_break_removing_quota_drop_changes_the_report(self):
        baseline_json = self.path("baseline.json")
        code, out, err = run_fixture("filters", ["--json", baseline_json])
        self.assertEqual(code, 0, out + err)
        with open(baseline_json, encoding="utf-8") as handle:
            baseline = json.load(handle)
        self.assertEqual(baseline["dropped_quota"], 1)
        self.assertEqual(baseline["included_runs"], 1)
        self.assertEqual(len(baseline["groups"]), 1)

        broken_dir = self.path("filters_broken")
        shutil.copytree(os.path.join(FIXTURES, "filters"), broken_dir)
        run_file = os.path.join(
            broken_dir, "runs", "KingVacua__VacuaInterval-GraphicNovel.json"
        )
        with open(run_file, encoding="utf-8") as handle:
            data = json.load(handle)
        data["logs"]["9003"] = (
            "Error: real quota branch failure\n"
            "Process completed with exit code 1.\n"
        )
        with open(run_file, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        broken_json = self.path("broken.json")
        broken_md = self.path("broken.md")
        code, out, err = run_fixture(
            broken_dir, ["--json", broken_json, "--write", broken_md]
        )
        self.assertEqual(code, 0, out + err)
        with open(broken_json, encoding="utf-8") as handle:
            broken = json.load(handle)
        self.assertEqual(broken["dropped_quota"], 0)
        self.assertEqual(broken["included_runs"], baseline["included_runs"] + 1)
        self.assertEqual(len(broken["groups"]), len(baseline["groups"]) + 1)
        all_ids = [run_id for group in broken["groups"] for run_id in group["run_ids"]]
        self.assertIn(6003, all_ids)
        with open(broken_md, encoding="utf-8") as handle:
            broken_markdown = handle.read()
        self.assertIn("real quota branch failure", broken_markdown)
        self.assertIn("Dropped as quota-classified (K-30): **0** runs", broken_markdown)
        self.assertNotEqual(broken_markdown, "")

    def test_new_causes_classify_with_fixture(self):
        json_path = self.path("causes.json")
        md_path = self.path("causes.md")
        code, out, err = run_fixture(
            "causes", ["--json", json_path, "--write", md_path]
        )
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 1)
        self.assertEqual(report["runs_collected"], 10)
        self.assertEqual(report["included_runs"], 10)
        self.assertEqual(len(report["groups"]), 10)
        expected = {
            7001: ("K-41", "unittest failed"),
            7002: ("K-42", '"findings": 1'),
            7003: ("K-43", "SCRIPT ERROR:"),
            7004: ("K-44", '"status": "blocked"'),
            7005: ("K-45", "coverage fell to 88 percent"),
            7006: ("K-46", "Playwright does not support chromium"),
            7007: ("K-47", "FAILED tests/test_app.py"),
            7008: ("K-48", "Compiler run failed"),
            7009: ("K-48", "10 failed tests"),
            7010: ("K-49", "resources still in use at exit"),
        }
        seen = {}
        for group in report["groups"]:
            self.assertFalse(group["new"], group)
            self.assertTrue(group["known_causes"])
            self.assertEqual(len(group["run_ids"]), 1)
            run_id = group["run_ids"][0]
            cause_id, key_part = expected[run_id]
            self.assertIn(cause_id, group["cause"])
            self.assertIn(cause_id, group["known_causes"])
            self.assertIn(key_part, group["key_line"])
            seen[run_id] = group["cause"]
        self.assertEqual(sorted(seen), sorted(expected))
        self.assertNotIn("new - unclassified failure", out)
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        for cause_id, _key_part in expected.values():
            self.assertIn(cause_id, markdown)

    def test_leftover_causes_and_expansions_classify_with_fixture(self):
        json_path = self.path("closeout.json")
        md_path = self.path("closeout.md")
        code, out, err = run_fixture(
            "causes_closeout", ["--json", json_path, "--write", md_path]
        )
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 1)
        self.assertEqual(report["runs_collected"], 24)
        self.assertEqual(report["included_runs"], 24)
        self.assertEqual(len(report["groups"]), 24)
        expected = {
            7011: ("K-50", "PUSH BLOCKED"),
            7012: ("K-50", "Push blocked"),
            7013: ("K-51", "Process completed"),
            7014: ("K-51", "Incorrect padding"),
            7015: ("K-52", "local modifications"),
            7016: ("K-52", "patch does not apply"),
            7017: ("K-53", "failed to push"),
            7018: ("K-54", "NameError"),
            7019: ("K-54", "unterminated string literal"),
            7020: ("K-55", "file or directory not found"),
            7021: ("K-55", "Process completed"),
            7022: ("K-56", "Process completed"),
            7023: ("K-57", "Process completed"),
            7024: ("K-58", "Start directory is not importable"),
            7025: ("K-59", "Process completed"),
            7026: ("K-60", "The updater encountered"),
            7027: ("K-61", "Readiness not reported ready"),
            7028: ("K-62", "HTTP Error 502"),
            7029: ("K-11", "Process completed"),
            7030: ("K-19", "Process completed"),
            7031: ("K-30", "canon source cannot be reached"),
            7032: ("K-47", "SyntaxError"),
            7033: ("K-47", "Process completed"),
            7034: ("K-48", "Process completed"),
        }
        seen = {}
        for group in report["groups"]:
            self.assertFalse(group["new"], group)
            self.assertEqual(len(group["run_ids"]), 1)
            run_id = group["run_ids"][0]
            cause_id, key_part = expected[run_id]
            self.assertIn(cause_id, group["cause"])
            self.assertIn(cause_id, group["known_causes"])
            self.assertIn(key_part, group["key_line"])
            seen[run_id] = group["cause"]
        self.assertEqual(sorted(seen), sorted(expected))
        self.assertNotIn("new - unclassified failure", out)
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        for cause_id, _key_part in expected.values():
            self.assertIn(cause_id, markdown)

    def test_followup_causes_and_expansions_classify_with_fixture(self):
        json_path = self.path("followup.json")
        md_path = self.path("followup.md")
        code, out, err = run_fixture(
            "causes_followup", ["--json", json_path, "--write", md_path]
        )
        self.assertEqual(code, 0, out + err)
        with open(json_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["repos_checked"], 1)
        self.assertEqual(report["runs_collected"], 13)
        self.assertEqual(report["included_runs"], 13)
        self.assertEqual(len(report["groups"]), 13)
        expected = {
            8001: ("K-40", "P22"),
            8002: ("K-51", "base64: error: invalid input"),
            8003: ("K-52", "No valid patches"),
            8004: ("K-55", ".github/workflows/ci.yml runs"),
            8005: ("K-55", "Attempt to open script"),
            8006: ("K-58", "P52 unittest discover"),
            8007: ("K-63", "tail: cannot open"),
            8008: ("K-63", "fatal: early EOF"),
            8009: ("K-63", "does not appear to be a git repository"),
            8010: ("K-64", "Process completed"),
            8011: ("K-65", "Failure: 574 problems found"),
            8012: ("K-66", "P10 hooks/pre-push-audit.sh differs"),
            8013: ("K-67", "Site payload fixture stale"),
        }
        seen = {}
        for group in report["groups"]:
            self.assertFalse(group["new"], group)
            self.assertEqual(len(group["run_ids"]), 1)
            run_id = group["run_ids"][0]
            cause_id, key_part = expected[run_id]
            self.assertIn(cause_id, group["cause"])
            self.assertIn(cause_id, group["known_causes"])
            self.assertIn(key_part, group["key_line"])
            seen[run_id] = group["cause"]
        self.assertEqual(sorted(seen), sorted(expected))
        self.assertNotIn("K-49", seen[8011])
        self.assertNotIn("K-53", seen[8010])
        self.assertNotIn("new - unclassified failure", out)
        with open(md_path, encoding="utf-8") as handle:
            markdown = handle.read()
        for cause_id in sorted({value[0] for value in expected.values()}):
            self.assertIn(cause_id, markdown)

    def causes(self):
        return red_runs.load_causes(
            os.path.join(ROOT, "plans", "knowledge", "ci-causes.md")
        )

    def test_lfs_dirty_checkout_classifies_k154_with_report_log(self):
        sample = "\n".join([
            "2026-12-25T07:46:01.2903543Z Encountered 48 files that should have been pointers, but weren't:",
            "2026-12-25T07:46:01.6520587Z   \u2717 unstaged changes (git diff)",
            "2026-12-25T07:46:02.0280522Z        M panels/issue-01/issue-01_p19_inks.png",
            "2026-12-25T07:51:10.0378852Z    \u2717  working tree                 uncommitted changes present",
            "2026-12-25T07:51:10.1000000Z    \u2713 tests                        unittest passed",
            "2026-12-25T07:51:10.2000000Z    PUSH BLOCKED \u2014 1 failure(s), 0 warning(s)",
        ])
        cause = red_runs.classify_cause(sample, self.causes())
        self.assertEqual(cause["key"], "K-154")
        self.assertIn("K-154", cause["display"])

    def test_stale_art_review_doc_classifies_k155_with_report_log(self):
        sample = "\n".join([
            "2026-12-28T00:27:15.2054605Z  - panels/issue-03: issue-03 page 10 panel 4: missing panel image for panel p40 (expected like issue-03_p40_inks.png)",
            "2026-12-28T00:27:15.3039685Z Error: docs/art-review/missing-panels.md is out of date; run python scripts/art_review.py --write",
            "2026-12-28T00:27:15.3100243Z ##[error]Process completed with exit code 1.",
        ])
        cause = red_runs.classify_cause(sample, self.causes())
        self.assertEqual(cause["key"], "K-155")
        self.assertIn("K-155", cause["display"])
        unclassified = red_runs.classify_cause(
            "2026-12-28T00:27:15.2054605Z  - panels/issue-03: issue-03 page 10 panel 4: missing panel image for panel p40 (expected like issue-03_p40_inks.png)",
            self.causes(),
        )
        self.assertEqual(unclassified["key"], "new")

    def test_reader_missing_panel_image_classifies_k156_with_report_log(self):
        sample = "\n".join([
            "2026-12-27T23:14:51.2816754Z Error: script/issue-02/script.md: page 1 panel 4 is missing its image",
            "2026-12-27T23:14:51.2900000Z ##[error]Process completed with exit code 1.",
        ])
        cause = red_runs.classify_cause(sample, self.causes())
        self.assertEqual(cause["key"], "K-156")
        self.assertIn("K-156", cause["display"])

    def test_status_line_too_long_classifies_k157_with_report_log(self):
        sample = "\n".join([
            "2026-12-27T23:25:29.2454899Z 1 problem(s):",
            "2026-12-27T23:25:29.2455423Z  - docs/STATUS.md: line 15: line is too long (2473 characters; max 2000)",
            "2026-12-27T23:26:41.7752847Z Error: docs/STATUS.md: line 15: line is too long (2473 characters; max 2000)",
        ])
        cause = red_runs.classify_cause(sample, self.causes())
        self.assertEqual(cause["key"], "K-157")
        self.assertIn("K-157", cause["display"])

    def test_readme_doc_truth_problem_classifies_k56_with_report_log(self):
        samples = [
            "\n".join([
                "2026-12-22T03:33:02.6594893Z 19 problem(s):",
                "2026-12-22T03:33:02.6595980Z  - README.md:209: command 'python scripts/print_handoff.py' names 'scripts/print_handoff.py', which does not exist now (missing)",
            ]),
            "\n".join([
                "2026-12-25T16:46:21.7359554Z 1 problem(s):",
                "2026-12-25T16:46:21.7361162Z  - README.md:449: names file 'docs/proof-missing.md', which does not exist now",
            ]),
        ]
        for sample in samples:
            cause = red_runs.classify_cause(sample, self.causes())
            self.assertEqual(cause["key"], "K-56")
            self.assertIn("K-56", cause["display"])

    def test_workflow_is_weekly_least_privilege_pinned_and_uploads_artifact(self):
        path = os.path.join(ROOT, ".github", "workflows", "red-runs.yml")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("- cron: '51 8 * * 0'", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("  days:", text)
        self.assertIn("permissions:\n  contents: read", text)
        self.assertIn("      actions: read", text)
        self.assertIn("      contents: read", text)
        self.assertIn("      issues: write", text)
        self.assertIn(
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1",
            text,
        )
        self.assertIn(
            "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9  # v7.0.2",
            text,
        )
        self.assertIn("python3 scripts/red_runs.py", text)
        self.assertIn("--issues", text)
        self.assertIn("--write reports/red-runs.md", text)
        self.assertIn("--json reports/red-runs.json", text)
        self.assertIn("upload-artifact", text)
        self.assertNotIn("git push", text)
        self.assertNotIn("git commit", text)


if __name__ == "__main__":
    unittest.main()
