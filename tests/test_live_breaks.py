"""Tests for scripts/find_live_breaks.py and the K-4 rule P40."""

import contextlib
import io
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import find_live_breaks as flb  # noqa: E402

TARGET = "KingVacua/pre-push-audit"
REPO = "KingVacua/Orca"
HEAD = "a" * 40
OLD = "b" * 40
RUN_URL = "https://github.com/%s/actions/runs/555" % REPO
RUN_URL_OLD = "https://github.com/%s/actions/runs/100" % REPO


def run_data(
    run_id=555,
    conclusion="failure",
    head=HEAD,
    name="CI",
    branch="main",
    status="completed",
    url=None,
):
    return {
        "id": run_id,
        "name": name,
        "head_branch": branch,
        "head_sha": head,
        "status": status,
        "conclusion": conclusion,
        "html_url": url
        or "https://github.com/%s/actions/runs/%s" % (REPO, run_id),
    }


def issue_data(number=7, state="open", body="", title="Live break"):
    return {
        "number": number,
        "state": state,
        "title": title,
        "body": body,
    }


class FakeClient:
    """Fake GitHub client for runs, heads, jobs and issues."""

    def __init__(
        self,
        runs=None,
        heads=None,
        jobs=None,
        issues=None,
        bad_runs=None,
        errors=None,
        logs=None,
    ):
        self.runs = runs or {}
        self.heads = heads or {}
        self.jobs = jobs or {}
        self.issues = list(issues or [])
        self.bad_runs = set(bad_runs or [])
        self.errors = dict(errors or {})
        self.logs = dict(logs or {})
        self.posts = []
        self.patches = []
        self.job_requests = []
        self.next_number = max(
            [int(item.get("number") or 0) for item in self.issues] + [0]
        ) + 1

    def _repo_and_rest(self, path):
        bare = path.split("?", 1)[0]
        match = re.match(r"^/repos/([^/]+/[^/]+)(/.*)?$", bare)
        if not match:
            raise flb.ApiError("unexpected path %s" % path)
        return match.group(1), match.group(2) or ""

    def get(self, path):
        repo, rest = self._repo_and_rest(path)
        if repo in self.errors:
            raise flb.ApiError(self.errors[repo])
        if rest == "/commits/main":
            return {"sha": self.heads.get(repo, HEAD)}
        if rest == "/actions/runs":
            if repo in self.bad_runs:
                return {"message": "bad response"}
            return {"workflow_runs": list(self.runs.get(repo, []))}
        job_match = re.match(r"^/actions/runs/([^/]+)/jobs$", rest)
        if job_match:
            run_id = job_match.group(1)
            self.job_requests.append((repo, run_id))
            return self.jobs.get((repo, run_id), {"jobs": []})
        if rest == "/issues":
            return list(self.issues)
        raise flb.ApiError("unexpected GET path %s" % path)

    def download(self, path):
        repo, rest = self._repo_and_rest(path)
        if repo in self.errors:
            raise flb.ApiError(self.errors[repo])
        match = re.match(r"^/actions/jobs/([^/]+)/logs$", rest)
        if not match:
            raise flb.ApiError("unexpected download path %s" % path)
        job_id = match.group(1)
        if job_id not in self.logs:
            raise flb.ApiError("HTTP 404 on GET %s" % path)
        return self.logs[job_id].encode("utf-8")

    def post(self, path, payload):
        repo, rest = self._repo_and_rest(path)
        self.posts.append((path, payload))
        if rest == "/issues":
            issue = issue_data(
                number=self.next_number,
                state="open",
                body=payload.get("body", ""),
                title=payload.get("title", ""),
            )
            self.next_number += 1
            self.issues.append(issue)
            return issue
        if re.match(r"^/issues/\d+/comments$", rest):
            return {"id": 1}
        raise flb.ApiError("unexpected POST path %s" % path)

    def patch(self, path, payload):
        repo, rest = self._repo_and_rest(path)
        self.patches.append((path, payload))
        match = re.match(r"^/issues/(\d+)$", rest)
        if not match:
            raise flb.ApiError("unexpected PATCH path %s" % path)
        number = int(match.group(1))
        for issue in self.issues:
            if int(issue.get("number") or 0) == number:
                issue.update(payload)
                return issue
        return {}

    @property
    def writes(self):
        return list(self.posts) + list(self.patches)


class LiveBreaksTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repos_file = os.path.join(self.temp.name, "repos.txt")
        self.write_repos([REPO])

    def write_repos(self, repos):
        with open(self.repos_file, "w", encoding="utf-8") as handle:
            handle.write("# test list\n")
            for repo in repos:
                handle.write(repo + "\n")

    def run_main(self, client, extra=None):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--repos", self.repos_file, "--repo", TARGET] + list(extra or [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = flb.main(argv, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_current_head_failure_opens_one_issue_naming_repo_run_job(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=555, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={
                (REPO, "555"): {
                    "jobs": [
                        {
                            "name": "test",
                            "conclusion": "failure",
                            "html_url": "https://github.com/%s/actions/runs/555/job/9"
                            % REPO,
                        }
                    ]
                }
            },
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(len(client.patches), 0)
        path, payload = client.posts[0]
        self.assertEqual(path, "/repos/%s/issues" % TARGET)
        self.assertEqual(payload["title"], "Live break: %s CI" % REPO)
        body = payload["body"]
        self.assertIn("live-break:%s" % REPO, body)
        self.assertIn(HEAD, body)
        self.assertIn(RUN_URL, body)
        self.assertIn("test", body)
        self.assertIn("opened issue", out)

    def test_old_commit_failure_opens_nothing(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=556, conclusion="failure", head=OLD)]},
            heads={REPO: HEAD},
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertEqual(client.patches, [])
        self.assertEqual(client.job_requests, [])
        self.assertIn("no live break", out)

    def test_success_opens_nothing(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=557, conclusion="success")]},
            heads={REPO: HEAD},
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.writes, [])
        self.assertIn("no live break", out)

    def test_repeat_run_does_not_open_a_duplicate(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=555, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={(REPO, "555"): {"jobs": [{"name": "test", "conclusion": "failure"}]}},
        )
        first_code, _out, first_err = self.run_main(client)
        self.assertEqual(first_code, 0, first_err)
        second_code, out, second_err = self.run_main(client)
        self.assertEqual(second_code, 0, second_err)
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(client.patches, [])
        self.assertIn("already open", out)

    def test_recovery_comments_and_closes(self):
        marker_body = (
            "<!-- live-break:%s -->\n"
            "<!-- live-break-run:555 -->\n"
            "Run: %s\n" % (REPO, RUN_URL)
        )
        client = FakeClient(
            runs={REPO: [run_data(run_id=777, conclusion="success", name="CI")]},
            heads={REPO: HEAD},
            issues=[issue_data(number=7, state="open", body=marker_body)],
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        comment_path, comment_payload = client.posts[0]
        self.assertEqual(
            comment_path, "/repos/%s/issues/7/comments" % TARGET
        )
        self.assertIn("green again", comment_payload["body"])
        self.assertIn("CI", comment_payload["body"])
        self.assertEqual(len(client.patches), 1)
        patch_path, patch_payload = client.patches[0]
        self.assertEqual(patch_path, "/repos/%s/issues/7" % TARGET)
        self.assertEqual(patch_payload, {"state": "closed"})
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertIn("closed issue #7", out)

    def test_closed_issue_reopens_only_for_a_new_break(self):
        closed_body = (
            "<!-- live-break:%s -->\n"
            "<!-- live-break-run:100 -->\n"
            "Run: %s\n" % (REPO, RUN_URL_OLD)
        )
        client = FakeClient(
            runs={REPO: [run_data(run_id=200, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={(REPO, "200"): {"jobs": [{"name": "test", "conclusion": "failure"}]}},
            issues=[issue_data(number=8, state="closed", body=closed_body)],
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.patches), 1)
        path, payload = client.patches[0]
        self.assertEqual(path, "/repos/%s/issues/8" % TARGET)
        self.assertEqual(payload["state"], "open")
        self.assertEqual(payload["title"], "Live break: %s CI" % REPO)
        self.assertIn("live-break-run:200", payload["body"])
        self.assertEqual(client.issues[0]["state"], "open")
        self.assertIn("reopened issue #8", out)

    def test_closed_issue_is_not_reopened_for_the_same_run(self):
        closed_body = (
            "<!-- live-break:%s -->\n"
            "<!-- live-break-run:200 -->\n"
            "Run: https://github.com/%s/actions/runs/200\n" % (REPO, REPO)
        )
        client = FakeClient(
            runs={REPO: [run_data(run_id=200, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={(REPO, "200"): {"jobs": [{"name": "test", "conclusion": "failure"}]}},
            issues=[issue_data(number=8, state="closed", body=closed_body)],
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.writes, [])
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertIn("not reopened", out)

    def test_bad_api_response_exits_nonzero_with_a_plain_line(self):
        other = "KingVacua/Stocks-Financial"
        self.write_repos([REPO, other])
        client = FakeClient(
            runs={REPO: [run_data(run_id=555, conclusion="failure")]},
            heads={REPO: HEAD},
            bad_runs={other},
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1)
        self.assertIn("live breaks:", err)
        self.assertIn(other, err)
        self.assertIn("no workflow_runs list", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(client.writes, [])
        self.assertNotIn("live break", out.lower())

    def test_dry_run_writes_nothing(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=555, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={(REPO, "555"): {"jobs": [{"name": "test", "conclusion": "failure"}]}},
        )
        code, out, err = self.run_main(client, extra=["--dry-run"])
        self.assertEqual(code, 0, err)
        self.assertEqual(client.writes, [])
        self.assertIn("Dry run:", out)
        self.assertIn("would open issue", out)

    def test_rate_limit_failure_is_skipped_as_quota_and_opens_nothing(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=555, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={
                (REPO, "555"): {
                    "jobs": [
                        {"id": 9, "name": "checks", "conclusion": "failure"}
                    ]
                }
            },
            logs={
                "9": "Run canon\n"
                "Error: HTTP 403: API rate limit exceeded\n"
                "Process completed with exit code 1.\n"
            },
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.writes, [])
        self.assertIn("Skipped %s run 555" % REPO, out)
        self.assertIn("quota", out)
        self.assertIn("not a code break", out)
        self.assertNotIn("opened issue", out)

    def test_quota_failure_then_green_run_is_recovered_like_any_other(self):
        marker_body = (
            "<!-- live-break:%s -->\n"
            "<!-- live-break-run:555 -->\n"
            "Run: %s\n" % (REPO, RUN_URL)
        )
        client = FakeClient(
            runs={
                REPO: [
                    run_data(run_id=777, conclusion="success", name="CI"),
                    run_data(run_id=555, conclusion="failure", name="CI"),
                ]
            },
            heads={REPO: HEAD},
            issues=[issue_data(number=7, state="open", body=marker_body)],
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertIn("closed issue #7", out)

    def test_self_break_test_failure_mentioning_api_still_opens_live_break(self):
        client = FakeClient(
            runs={REPO: [run_data(run_id=555, conclusion="failure")]},
            heads={REPO: HEAD},
            jobs={
                (REPO, "555"): {
                    "jobs": [
                        {"id": 9, "name": "tests", "conclusion": "failure"}
                    ]
                }
            },
            logs={
                "9": "FAILED tests/test_api.py::test_quota - "
                "AssertionError: HTTP 403 rate limit exceeded\n"
                "1 failed, 0 passed\n"
            },
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        self.assertIn("opened issue", out)
        self.assertNotIn("Skipped", out)

    def test_is_live_break_counts_only_failed_runs_on_current_head(self):
        for conclusion in ("failure", "timed_out", "startup_failure"):
            with self.subTest(conclusion=conclusion):
                self.assertTrue(
                    flb.is_live_break(run_data(conclusion=conclusion), HEAD)
                )
        self.assertFalse(flb.is_live_break(run_data(head=OLD), HEAD))
        self.assertFalse(flb.is_live_break(run_data(conclusion="success"), HEAD))
        self.assertFalse(
            flb.is_live_break(run_data(conclusion="cancelled"), HEAD)
        )
        self.assertFalse(
            flb.is_live_break(run_data(branch="feature"), HEAD)
        )
        self.assertFalse(flb.is_live_break(run_data(), ""))

    def test_repo_list_is_the_existing_18_repo_file(self):
        repos = flb.read_repos(flb.DEFAULT_REPOS)
        self.assertEqual(len(repos), 18)
        self.assertIn(REPO, repos)
        self.assertIn(TARGET, repos)

    def test_workflow_has_schedule_manual_dry_run_and_token(self):
        path = os.path.join(ROOT, ".github", "workflows", "live-breaks.yml")
        with open(path, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("cron: '4,34 * * * *'", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("dry_run:", workflow)
        self.assertIn("--dry-run", workflow)
        self.assertIn("python3 scripts/find_live_breaks.py", workflow)
        self.assertIn("--repos uptime/repos.txt", workflow)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", workflow)
        self.assertIn("permissions: {}", workflow)
        self.assertIn("issues: write", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("cancel-in-progress: false", workflow)

    def test_k4_is_guarded_by_p40(self):
        with open(
            os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"),
            encoding="utf-8",
        ) as handle:
            causes = handle.read()
        block = causes.split("(K-4)", 1)[1].split("## ", 1)[0]
        self.assertIn("Guard: P40", block)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            rules = handle.read()
        self.assertRegex(rules, r"(?m)^\| P40 \|")


if __name__ == "__main__":
    unittest.main()
