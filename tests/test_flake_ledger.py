"""Tests for scripts/flake_ledger.py with recorded run fixtures."""

import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ecosystem_report as eco  # noqa: E402
import flake_ledger  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "flake_ledger")
NOW = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/pre-push-audit"
SHA_A = "a" * 40
SHA_B = "b" * 40


class FixtureClient:
    """Read recorded run fixtures and keep issue state in memory."""

    def __init__(self, case):
        folder = os.path.join(FIXTURES, case)
        self.repos = {}
        self.issues = []
        self.issue_calls = []
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                data = json.load(handle)
            repo = data["repo"]
            self.repos[repo] = data
            for issue in data.get("issues") or []:
                item = dict(issue)
                item.setdefault("repo", repo)
                self.issues.append(item)

    def _data(self, repo):
        if repo not in self.repos:
            raise eco.ApiError("HTTP 404 on GET /repos/%s" % repo)
        return self.repos[repo]

    def get(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        query = urllib.parse.parse_qs(parsed.query)
        data = self._data(repo)
        if rest == "actions/runs":
            return {"total_count": len(data.get("runs", [])), "workflow_runs": data.get("runs", [])}
        if rest.startswith("actions/runs/") and rest.endswith("/jobs"):
            run_id = rest.split("/")[2]
            return {"jobs": data.get("jobs", {}).get(run_id, [])}
        if rest == "issues":
            state = query.get("state", ["open"])[0]
            items = [item for item in self.issues if item.get("repo") == repo]
            if state != "all":
                items = [
                    item
                    for item in items
                    if str(item.get("state", "open")).lower() == state.lower()
                ]
            return [dict(item) for item in items]
        raise AssertionError("unexpected API path: %s" % path)

    def download(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 7 or parts[3:5] != ["actions", "jobs"] or parts[6] != "logs":
            raise AssertionError("unexpected download path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        job_id = parts[5]
        log = self._data(repo).get("logs", {}).get(job_id)
        if log is None:
            raise eco.ApiError("HTTP 404 on GET %s" % path)
        return log.encode("utf-8")

    def post(self, path, payload):
        self.issue_calls.append(("POST", path, payload))
        parts = [part for part in path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        number = max([int(item.get("number", 0)) for item in self.issues] + [0]) + 1
        item = {
            "number": number,
            "state": "open",
            "title": payload.get("title"),
            "body": payload.get("body"),
            "assignees": payload.get("assignees") or [],
            "repo": repo,
        }
        self.issues.append(item)
        return dict(item)

    def patch(self, path, payload):
        self.issue_calls.append(("PATCH", path, payload))
        parts = [part for part in path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        number = int(parts[-1])
        for item in self.issues:
            if item.get("repo") == repo and int(item.get("number", 0)) == number:
                item.update(payload)
                return dict(item)
        raise AssertionError("no issue %s in %s" % (number, repo))


class FlakeLedgerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger_path = os.path.join(self.temp.name, "flakes.json")

    def write_ledger(self, rows):
        with open(self.ledger_path, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "flakes": rows}, handle, indent=2)
            handle.write("\n")

    def read_ledger(self):
        with open(self.ledger_path, encoding="utf-8") as handle:
            return json.load(handle)["flakes"]

    def run_main(self, case, extra=None, client=None):
        argv = [
            "--repo",
            REPO,
            "--ledger",
            self.ledger_path,
        ] + list(extra or [])
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = flake_ledger.main(argv, client=client or FixtureClient(case), now=NOW)
        return code, out.getvalue(), err.getvalue()

    def test_break_same_commit_red_then_green_records_one_flake(self):
        code, out, err = self.run_main("same_commit", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        rows = self.read_ledger()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["repo"], REPO)
        self.assertEqual(row["commit"], SHA_A)
        self.assertEqual(row["workflow"], "workflow checker")
        self.assertEqual(row["run_ids"], [101, 102])
        self.assertEqual(row["first_failure_time"], "2026-12-20T10:00:00Z")
        self.assertEqual(row["later_success_time"], "2026-12-20T10:05:00Z")
        self.assertEqual(row["minutes_lost"], 5.0)
        self.assertEqual(
            row["failing_test"],
            "test_example.ExampleTest.test_slow_check",
        )
        self.assertEqual(row["assertion_text"], "AssertionError: 1 != 2")
        self.assertEqual(row["status"], "open")
        self.assertIn("Recorded", out)

    def test_break_plain_recovery_after_real_fix_commit_is_ignored(self):
        code, out, err = self.run_main("plain_recovery", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read_ledger(), [])

    def test_break_old_red_run_on_older_commit_is_ignored(self):
        code, out, err = self.run_main("old_red", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read_ledger(), [])

    def test_break_failed_twice_then_passed_records_one_flake(self):
        code, out, err = self.run_main("failed_twice", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        rows = self.read_ledger()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["run_ids"], [401, 402, 403])
        self.assertEqual(row["first_failure_time"], "2026-12-20T10:00:00Z")
        self.assertEqual(row["later_success_time"], "2026-12-20T10:10:00Z")
        self.assertEqual(row["minutes_lost"], 10.0)
        self.assertEqual(
            row["failing_test"],
            "test_example.ExampleTest.test_slow_check",
        )
        self.assertEqual(row["assertion_text"], "AssertionError: 1 != 2")

    def test_ledger_is_appended_and_existing_rows_are_not_rewritten(self):
        old_row = {
            "repo": REPO,
            "commit": SHA_B,
            "workflow": "workflow checker",
            "run_ids": [1, 2],
            "first_failure_time": "2026-12-01T10:00:00Z",
            "later_success_time": "2026-12-01T10:05:00Z",
            "minutes_lost": 5.0,
            "failing_test": "test_old.OldTest.test_old",
            "assertion_text": "AssertionError: old",
            "status": "closed",
        }
        self.write_ledger([dict(old_row)])
        code, out, err = self.run_main("same_commit", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        rows = self.read_ledger()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], old_row)
        self.assertEqual(rows[1]["commit"], SHA_A)
        code, out, err = self.run_main("same_commit", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.read_ledger()), 2)

    def test_issue_opens_only_when_a_test_flakes_twice_and_stays_one_issue(self):
        client = FixtureClient("same_commit")
        code, out, err = self.run_main("same_commit", client=client)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client.issues, [])
        self.assertIn("Flake issue: none.", out)

        os.remove(self.ledger_path)
        client = FixtureClient("repeat_issue")
        code, out, err = self.run_main("repeat_issue", client=client)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(client.issues), 1)
        issue = client.issues[0]
        self.assertEqual(issue["title"], "Flaky checks in the last 30 days")
        self.assertIn("| Repo | Test | Flakes | Status | Last seen |", issue["body"])
        self.assertIn("| %s | test_example.ExampleTest.test_slow_check | 2 | open |" % REPO, issue["body"])
        self.assertEqual([call[0] for call in client.issue_calls], ["POST"])

        code, out, err = self.run_main("repeat_issue", client=client)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(client.issues), 1)
        self.assertEqual(
            [call[0] for call in client.issue_calls],
            ["POST", "PATCH"],
        )
        self.assertIn("Flake issue #1: updated.", out)

    def test_open_row_closes_after_20_later_runs_without_the_same_flake(self):
        open_row = {
            "repo": REPO,
            "commit": SHA_A,
            "workflow": "workflow checker",
            "run_ids": [600, 601],
            "first_failure_time": "2026-12-20T10:00:00Z",
            "later_success_time": "2026-12-20T10:05:00Z",
            "minutes_lost": 5.0,
            "failing_test": "test_example.ExampleTest.test_slow_check",
            "assertion_text": "AssertionError: 1 != 2",
            "status": "open",
        }
        self.write_ledger([dict(open_row)])
        code, out, err = self.run_main("close_after_20", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        rows = self.read_ledger()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "closed")
        self.assertEqual(rows[0]["run_ids"], open_row["run_ids"])
        self.assertIn("Closed", out)

        later_row = dict(open_row)
        later_row.update(
            {
                "commit": SHA_B,
                "run_ids": [700, 701],
                "first_failure_time": "2026-12-20T11:30:00Z",
                "later_success_time": "2026-12-20T11:35:00Z",
                "status": "open",
            }
        )
        self.write_ledger([dict(open_row), later_row])
        code, out, err = self.run_main("close_after_20", ["--no-issue"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read_ledger()[0]["status"], "open")

    def test_all_repos_reads_the_contract_and_reports_worst_test(self):
        contract = os.path.join(self.temp.name, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {REPO: {}}}, handle)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = flake_ledger.main(
                [
                    "--all-repos",
                    "--contract",
                    contract,
                    "--ledger",
                    self.ledger_path,
                    "--no-issue",
                ],
                client=FixtureClient("repeat_issue"),
                now=NOW,
            )
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertEqual(len(self.read_ledger()), 2)
        self.assertIn(
            "Flakes in the last 30 days: 2; repeats: 1; worst test: %s test_example.ExampleTest.test_slow_check (2)."
            % REPO,
            out.getvalue(),
        )

    def test_bad_arguments_print_one_plain_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = flake_ledger.main(
                ["--repo", REPO, "--all-repos", "--ledger", self.ledger_path],
                client=FixtureClient("same_commit"),
                now=NOW,
            )
        self.assertEqual(code, 1)
        self.assertIn("Error: Give either --repo owner/name or --all-repos.", err.getvalue())


class ExternalStateSplitTest(unittest.TestCase):
    def setUp(self):
        self.now = NOW

    def rows(self):
        return [
            {
                "repo": REPO,
                "commit": "c" * 40,
                "workflow": "workflow checker",
                "first_failure_time": "2026-12-20T10:00:00Z",
                "later_success_time": "2026-12-20T10:05:00Z",
                "failing_test": "test_example.ExampleTest.test_slow_check",
                "status": "open",
            },
            {
                "repo": REPO,
                "commit": "d" * 40,
                "workflow": "schedule health",
                "first_failure_time": "2026-12-19T09:00:00Z",
                "later_success_time": "2026-12-19T09:15:00Z",
                "failing_test": "",
                "status": "open",
            },
            {
                "repo": REPO,
                "commit": "e" * 40,
                "workflow": "schedule health",
                "first_failure_time": "2026-12-18T09:00:00Z",
                "later_success_time": "2026-12-18T09:15:00Z",
                "failing_test": "",
                "kind": "external-state",
                "status": "open",
            },
        ]

    def test_new_schedule_health_row_is_external_state(self):
        runs = [
            {
                "id": 700,
                "head_sha": SHA_A,
                "workflow": "schedule health",
                "conclusion": "failure",
                "created_at": "2026-12-20T10:00:00Z",
                "moment": dt.datetime(2026, 12, 20, 10, 0, tzinfo=dt.timezone.utc),
            },
            {
                "id": 701,
                "head_sha": SHA_A,
                "workflow": "schedule health",
                "conclusion": "success",
                "created_at": "2026-12-20T10:10:00Z",
                "moment": dt.datetime(2026, 12, 20, 10, 10, tzinfo=dt.timezone.utc),
            },
        ]
        found = flake_ledger.find_flakes(REPO, runs)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["kind"], "external-state")

    def test_summary_splits_code_flakes_from_external_state_reds(self):
        summary = flake_ledger.summarize(self.rows(), self.now)
        self.assertEqual(summary["flakes"], 1)
        self.assertEqual(summary["repeats"], 0)
        self.assertEqual(summary["worst_test"]["test"], "test_example.ExampleTest.test_slow_check")
        self.assertEqual(summary["external_state"]["flakes"], 2)
        self.assertEqual(summary["external_state"]["repeats"], 1)
        line = flake_ledger.summary_line(summary)
        self.assertIn(
            "Flakes in the last 30 days: 1; repeats: 0; worst test: %s test_example.ExampleTest.test_slow_check (1)."
            % REPO,
            line,
        )
        self.assertIn("External-state reds: 2; repeats: 1; worst: %s schedule health (check) (2)." % REPO, line)

    def test_issue_body_lists_external_state_reds_separately(self):
        body = flake_ledger.render_issue_body(self.rows(), self.now)
        self.assertIn("| Repo | Test | Flakes | Status | Last seen |", body)
        self.assertIn("## External-state reds (not code flakes)", body)
        self.assertIn("| %s | schedule health (check) | 2 | open |" % REPO, body)

    def test_only_external_state_repeats_do_not_open_the_issue(self):
        client = FixtureClient("repeat_issue")
        code, action, number = None, None, None
        action, number = flake_ledger.update_issue(
            client,
            REPO,
            [
                {
                    "repo": REPO,
                    "commit": "d" * 40,
                    "workflow": "schedule health",
                    "first_failure_time": "2026-12-19T09:00:00Z",
                    "later_success_time": "2026-12-19T09:15:00Z",
                    "status": "open",
                },
                {
                    "repo": REPO,
                    "commit": "e" * 40,
                    "workflow": "schedule health",
                    "first_failure_time": "2026-12-18T09:00:00Z",
                    "later_success_time": "2026-12-18T09:15:00Z",
                    "status": "open",
                },
            ],
            self.now,
        )
        self.assertEqual(action, "none")
        self.assertIsNone(number)
        self.assertEqual(client.issues, [])


if __name__ == "__main__":
    unittest.main()
