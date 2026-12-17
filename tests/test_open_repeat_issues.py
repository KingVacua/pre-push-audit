"""Tests for scripts/open_repeat_issues.py."""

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

import ecosystem_report as eco  # noqa: E402
import open_repeat_issues as repeats  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Alpha"
CAUSES = """# CI causes

## 2026-12-14 - the ci workflow broke (K-7) - pre-push-audit

Cause (K-7): the ci workflow failed for a known reason.

Rule (K-7): keep the ci workflow green.
"""


def run(run_id, name="ci", sha="abcdef1234567890", created="2026-12-15T10:00:00Z"):
    return {
        "id": run_id,
        "name": name,
        "path": ".github/workflows/ci.yml",
        "head_sha": sha,
        "created_at": created,
        "html_url": "https://github.com/%s/actions/runs/%d" % (REPO, run_id),
    }


def repo_data(
    failed=None,
    issues=None,
    labels=None,
    jobs=None,
    logs=None,
):
    return {
        "failed": [] if failed is None else failed,
        "issues": [] if issues is None else issues,
        "labels": ["bug", "ci"] if labels is None else labels,
        "jobs": {} if jobs is None else jobs,
        "logs": {} if logs is None else logs,
    }


class FakeClient:
    """Fake GitHub API for the paths the repeat issue opener uses."""

    def __init__(self, repos, errors=None):
        self.repos = repos
        self.errors = errors or {}
        self.posts = []
        self.comments = []

    def _parts(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos":
            raise AssertionError("unexpected API path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        return repo, rest, urllib.parse.parse_qs(parsed.query)

    def get(self, path):
        repo, rest, query = self._parts(path)
        if repo in self.errors:
            raise self.errors[repo]
        data = self.repos[repo]
        if rest == "actions/runs":
            if query.get("status", [""])[0] == "failure":
                return {"total_count": len(data["failed"]), "workflow_runs": data["failed"]}
            return {"workflow_runs": []}
        if rest.startswith("actions/runs/") and rest.endswith("/jobs"):
            run_id = rest.split("/")[2]
            jobs = data["jobs"].get(run_id)
            if jobs is None:
                jobs = data["jobs"].get("*", [])
            return {"jobs": jobs}
        if rest == "issues":
            return data["issues"]
        if rest == "labels":
            return [{"name": name} for name in data["labels"]]
        raise AssertionError("unexpected API path: %s" % path)

    def post(self, path, payload):
        repo, rest, _query = self._parts(path)
        if rest == "issues":
            self.posts.append((repo, payload))
            return {
                "number": 11,
                "html_url": "https://github.com/%s/issues/11" % repo,
            }
        if rest.startswith("issues/") and rest.endswith("/comments"):
            self.comments.append((repo, rest, payload))
            return {}
        raise AssertionError("unexpected POST path: %s" % path)

    def download(self, path):
        repo, rest, _query = self._parts(path)
        if repo in self.errors:
            raise self.errors[repo]
        job_id = rest.split("/")[2]
        data = self.repos[repo]
        if job_id not in data["logs"]:
            raise eco.ApiError("HTTP 404 on GET %s" % path)
        return data["logs"][job_id].encode("utf-8")


class RepeatIssuesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.contract = os.path.join(self.tmp, "contract.json")
        self.causes = os.path.join(self.tmp, "ci-causes.md")
        self.log = os.path.join(self.tmp, "repeat-issues.log")
        with open(self.contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {REPO: {}}}, handle)
        with open(self.causes, "w", encoding="utf-8") as handle:
            handle.write(CAUSES)

    def run_main(self, client, log=None):
        args = [
            "--contract",
            self.contract,
            "--causes",
            self.causes,
            "--log",
            log or self.log,
        ]
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = repeats.main(args, client=client, now=NOW)
        return code, out.getvalue(), err.getvalue()

    def read_log(self):
        with open(self.log, encoding="utf-8") as handle:
            return handle.read()

    def test_two_failures_open_one_issue(self):
        failed = [
            run(102, sha="2222222000000000", created="2026-12-15T10:00:00Z"),
            run(101, sha="1111111000000000", created="2026-12-14T10:00:00Z"),
        ]
        log_text = "\n".join("line %d" % number for number in range(1, 13))
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=failed,
                    jobs={"102": [{"id": 201, "conclusion": "failure"}]},
                    logs={"201": log_text},
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        repo, payload = client.posts[0]
        self.assertEqual(repo, REPO)
        self.assertEqual(payload["title"], "Repeat failure: ci on main")
        body = payload["body"]
        self.assertIn("failed on main 2 times in the last 7 days", body)
        self.assertIn("https://github.com/KingVacua/Alpha/actions/runs/102", body)
        self.assertIn("https://github.com/KingVacua/Alpha/actions/runs/101", body)
        self.assertIn("commit `2222222`", body)
        self.assertIn("commit `1111111`", body)
        self.assertIn("line 3", body)
        self.assertIn("line 12", body)
        self.assertNotIn("line 2\n", body.split("```text")[1])
        self.assertIn("Last 10 lines of the newest failing job log", body)

    def test_one_failure_opens_none(self):
        client = FakeClient({REPO: repo_data(failed=[run(101)])})
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertIn("no workflow failed 2 or more times", self.read_log())

    def test_existing_open_issue_opens_none(self):
        title = "Repeat failure: ci on main"
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=[run(102), run(101)],
                    issues=[
                        {
                            "number": 7,
                            "title": title,
                            "state": "open",
                            "created_at": "2026-12-14T12:00:00Z",
                        }
                    ],
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertIn("open issue #7 already exists", self.read_log())

    def test_matched_k_entry_is_named(self):
        failed = [
            run(102, created="2026-12-15T10:00:00Z"),
            run(101, created="2026-12-14T10:00:00Z"),
        ]
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=failed,
                    jobs={"102": [{"id": 201, "conclusion": "failure"}]},
                    logs={"201": "ci failed\nerror one\nerror two"},
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        body = client.posts[0][1]["body"]
        self.assertIn("Closest known cause: K-7", body)
        self.assertIn("the ci workflow broke", body)

    def test_matched_by_repeated_log_word(self):
        with open(self.causes, "w", encoding="utf-8") as handle:
            handle.write(
                "# CI causes\n\n"
                "## 2026-12-14 - range crons stopped ticking (K-15) - Orca\n\n"
                "Cause (K-15): a range-step cron stopped.\n"
            )
        failed = [
            run(102, created="2026-12-15T10:00:00Z"),
            run(101, created="2026-12-14T10:00:00Z"),
        ]
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=failed,
                    jobs={"102": [{"id": 201, "conclusion": "failure"}]},
                    logs={"201": "cron syntax bad\ncron line invalid\nother line"},
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        body = client.posts[0][1]["body"]
        self.assertIn("Closest known cause: K-15", body)
        self.assertIn("repeated log word: cron", body)

    def test_no_match_says_so_and_asks_for_the_cause(self):
        failed = [
            run(102, name="deploy", created="2026-12-15T10:00:00Z"),
            run(101, name="deploy", created="2026-12-14T10:00:00Z"),
        ]
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=failed,
                    jobs={"102": [{"id": 201, "conclusion": "failure"}]},
                    logs={"201": "banana banana\nsomething else"},
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        body = client.posts[0][1]["body"]
        self.assertIn("No known cause in ci-causes.md matches this failure.", body)
        self.assertIn("Add the cause to ci-causes.md as a new K entry.", body)

    def test_quota_run_is_skipped_and_does_not_count_as_a_repeat(self):
        failed = [
            run(102, sha="2222222000000000", created="2026-12-15T10:00:00Z"),
            run(101, sha="1111111000000000", created="2026-12-14T10:00:00Z"),
        ]
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=failed,
                    jobs={
                        "102": [{"id": 201, "conclusion": "failure"}],
                        "101": [{"id": 200, "conclusion": "failure"}],
                    },
                    logs={
                        "201": "Error: HTTP 403: API rate limit exceeded",
                        "200": "Error: real failure",
                    },
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        log = self.read_log()
        self.assertIn("Skipped %s ci run 102" % REPO, log)
        self.assertIn("quota", log)
        self.assertIn("no workflow failed 2 or more times", log)

    def test_closed_issue_is_not_reopened(self):
        title = "Repeat failure: ci on main"
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=[run(102), run(101)],
                    issues=[
                        {
                            "number": 5,
                            "title": title,
                            "state": "closed",
                            "created_at": "2026-12-15T09:00:00Z",
                            "closed_at": "2026-12-15T10:00:00Z",
                        }
                    ],
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.repos[REPO]["issues"][0]["state"], "closed")
        self.assertIn("closed issue #5 is from this week; not reopened", self.read_log())

    def test_unreadable_repo_is_skipped_with_a_plain_line(self):
        client = FakeClient(
            {REPO: repo_data()},
            errors={REPO: eco.ApiError("HTTP 500 on GET /repos/KingVacua/Alpha/actions/runs")},
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertIn("Skipped KingVacua/Alpha: HTTP 500", out)
        self.assertIn("Skipped KingVacua/Alpha: HTTP 500", self.read_log())

    def test_missing_label_is_skipped_and_said(self):
        failed = [
            run(102, created="2026-12-15T10:00:00Z"),
            run(101, created="2026-12-14T10:00:00Z"),
        ]
        client = FakeClient(
            {
                REPO: repo_data(
                    failed=failed,
                    labels=["bug"],
                    jobs={"102": [{"id": 201, "conclusion": "failure"}]},
                    logs={"201": "some log line"},
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        repo, payload = client.posts[0]
        self.assertEqual(repo, REPO)
        self.assertEqual(payload["labels"], ["bug"])
        self.assertIn("Labels skipped because they do not exist in this repo: ci.", payload["body"])

    def test_exit_one_only_when_the_log_cannot_be_written(self):
        client = FakeClient({REPO: repo_data(failed=[run(101)])})
        bad_log = os.path.join(self.tmp, "not-a-file")
        os.makedirs(bad_log)
        code, _out, err = self.run_main(client, log=bad_log)
        self.assertEqual(code, 1)
        self.assertIn("Repeat issue log not written", err)


if __name__ == "__main__":
    unittest.main()
