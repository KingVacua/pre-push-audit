"""Tests for rule P88 (process guard, K-105)."""

import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import process_guard as guard  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
ORGANIZER = os.path.join(ROOT, "config", "organizer.json")
REPO = "KingVacua/Helios"

AGENTS = (
    "# AGENTS.md\n\n"
    "- Work on a branch; never commit to `main`.\n"
    "- Open a pull request; merge only when every job passed (green).\n"
    "- Never weaken, skip or remove a check.\n"
)

CLEAN_WORKFLOW = """name: ci
on:
  push:
    branches: [main]
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: false
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: echo ok
"""

NO_CONCURRENCY_WORKFLOW = """name: lane
on: push
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: echo ok
"""

DEPLOY_WORKFLOW = """name: Deploy pages
on: push
permissions:
  contents: read
jobs:
  deploy:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: echo ok
"""

RELEASE_WORKFLOW = """name: release
on: push
permissions:
  contents: read
jobs:
  publish:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: echo ok
"""

NO_TIMEOUT_WORKFLOW = """name: ci
on: push
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""

REUSABLE_CALL_WORKFLOW = """name: call
on: push
permissions:
  contents: read
concurrency:
  group: call-${{ github.ref }}
jobs:
  call:
    uses: KingVacua/pre-push-audit/.github/workflows/shared.yml@main
"""

PUSH_MAIN_WORKFLOW = """name: writer
on: push
permissions:
  contents: read
concurrency:
  group: writer-${{ github.ref }}
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: |
          git push --quiet origin HEAD:main
"""

PUSH_STATUS_WORKFLOW = """name: writer
on: push
permissions:
  contents: read
concurrency:
  group: writer-${{ github.ref }}
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: git push --quiet origin HEAD:status
"""

PUSH_BARE_WORKFLOW = """name: writer
on: push
permissions:
  contents: read
concurrency:
  group: writer-${{ github.ref }}
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: git push
"""

PUSH_DYNAMIC_WORKFLOW = """name: report
on:
  schedule:
    - cron: '11 4 * * 2'
  workflow_dispatch:
permissions:
  contents: read
concurrency:
  group: report-${{ github.ref }}
jobs:
  report:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - run: git push --quiet origin "HEAD:refs/heads/$branch"
"""


SCHEDULE_ONLY_WORKFLOW = """name: stale recycler
on:
  schedule:
    - cron: '0 5 * * 1'
permissions: {}
concurrency:
  group: stale-recycler-${{ github.ref }}
  cancel-in-progress: false
jobs:
  recycle:
    runs-on: ubuntu-latest
    timeout-minutes: 45
    steps:
      - run: echo ok
"""

SCHEDULE_DISPATCH_WORKFLOW = """name: stale recycler
on:
  schedule:
    - cron: '0 5 * * 1'
  workflow_dispatch:
permissions: {}
concurrency:
  group: stale-recycler-${{ github.ref }}
  cancel-in-progress: false
jobs:
  recycle:
    runs-on: ubuntu-latest
    timeout-minutes: 45
    steps:
      - run: echo ok
"""


def b64(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class FakeApi:
    """Fake GitHub API keyed by repository; fails on any unexpected URL."""

    def __init__(self, repos):
        self.repos = repos
        self.calls = []

    def __call__(self, url, token):
        self.calls.append((url, token))
        prefix = "https://api.github.com/repos/"
        if not url.startswith(prefix):
            raise AssertionError("unexpected URL %s" % url)
        rest = url[len(prefix) :]
        parts = rest.split("/")
        if len(parts) < 2:
            raise AssertionError("unexpected URL %s" % url)
        repo = parts[0] + "/" + parts[1]
        tail = "/".join(parts[2:])
        config = self.repos.get(repo)
        if config is None:
            raise guard.GuardError("HTTP 404.", status=404)
        if tail == "":
            return {"default_branch": config.get("default_branch", "main")}
        if tail.startswith("git/trees/"):
            entries = [
                {"path": path, "type": "blob", "sha": "blob-" + path}
                for path in config.get("files", {})
            ]
            return {"tree": entries}
        if tail.startswith("git/blobs/"):
            path = tail[len("git/blobs/blob-") :]
            files = config.get("files", {})
            if path not in files:
                raise AssertionError("unknown blob for %s" % path)
            return {"content": b64(files[path]), "encoding": "base64"}
        if tail.startswith("branches/"):
            branch = urllib.parse.unquote(tail[len("branches/") :])
            protected = config.get("protected", {})
            return {"protected": bool(protected.get(branch, False))}
        raise AssertionError("unexpected URL %s" % url)


def clean_files():
    return {
        "AGENTS.md": AGENTS,
        ".github/workflows/ci.yml": CLEAN_WORKFLOW,
    }


def capture(argv, fetch=None, environ=None):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = guard.main(argv, fetch=fetch, environ=environ or {})
    return code, buffer.getvalue().splitlines()


class ProcessGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def organizer(self, repos):
        path = os.path.join(self.tmp.name, "organizer.json")
        rows = [{"repository": repo, "enabled": False, "host": "github"} for repo in repos]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "enabled": True, "repositories": rows}, handle)
        return path

    def run_guard(self, repos, environ=None):
        env = {"GH_TOKEN": "fake-token"} if environ is None else environ
        fetch = FakeApi(repos)
        code, lines = capture(
            ["--organizer", self.organizer(list(repos))], fetch=fetch, environ=env
        )
        return code, lines, fetch

    def test_clean_18_repos_prints_ok(self):
        repos = {
            "KingVacua/repo-%02d" % number: {"files": clean_files()}
            for number in range(18)
        }
        code, lines, _fetch = self.run_guard(repos)
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1], "ok (18 repos)")
        self.assertEqual(len([line for line in lines if line.endswith(": ok")]), 18)
        self.assertEqual(len(lines), 19)

    def test_missing_concurrency_fails(self):
        files = clean_files()
        files[".github/workflows/lane.yml"] = NO_CONCURRENCY_WORKFLOW
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn("no concurrency group", lines[0])
        self.assertIn(".github/workflows/lane.yml", lines[0])
        self.assertNotIn("ok (1 repos)", lines[-1])

    def test_deploy_and_release_workflows_are_exempt_from_concurrency(self):
        files = {
            "AGENTS.md": AGENTS,
            ".github/workflows/deploy-pages.yml": DEPLOY_WORKFLOW,
            ".github/workflows/release.yml": RELEASE_WORKFLOW,
        }
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1], "ok (1 repos)")

    def test_missing_timeout_fails(self):
        files = clean_files()
        files[".github/workflows/notimeout.yml"] = NO_TIMEOUT_WORKFLOW
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn("missing timeout-minutes", lines[0])
        self.assertIn('job "test"', lines[0])

    def test_reusable_call_job_is_exempt_from_timeout(self):
        files = {
            "AGENTS.md": AGENTS,
            ".github/workflows/call.yml": REUSABLE_CALL_WORKFLOW,
        }
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 0, lines)

    def test_missing_agents_fails(self):
        files = {".github/workflows/ci.yml": CLEAN_WORKFLOW}
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn("no AGENTS.md", lines[0])

    def test_agents_missing_a_process_line_fails(self):
        files = clean_files()
        files["AGENTS.md"] = (
            "- Work on a branch; never commit to `main`.\n"
            "- Open a pull request.\n"
        )
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn("AGENTS.md missing process line: all jobs pass", lines[0])
        self.assertIn("AGENTS.md missing process line: never weaken a check", lines[0])

    def test_push_to_protected_main_fails(self):
        files = clean_files()
        files[".github/workflows/writer.yml"] = PUSH_MAIN_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {REPO: {"files": files, "protected": {"main": True}}}
        )
        self.assertEqual(code, 1, lines)
        self.assertIn("pushes to protected branch main", lines[0])
        self.assertIn(".github/workflows/writer.yml", lines[0])

    def test_known_site_payment_status_writer_push_to_main_is_allowed(self):
        files = clean_files()
        files[".github/workflows/payment-links-check.yml"] = PUSH_MAIN_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {
                "KingVacua/vacua-site": {
                    "files": files,
                    "protected": {"main": True},
                }
            }
        )
        self.assertEqual(code, 0, lines)

    def test_site_payment_status_writer_in_other_repo_is_flagged(self):
        files = clean_files()
        files[".github/workflows/payment-links-check.yml"] = PUSH_MAIN_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {
                "KingVacua/Other": {
                    "files": files,
                    "protected": {"main": True},
                }
            }
        )
        self.assertEqual(code, 1, lines)
        self.assertIn("pushes to protected branch main", lines[0])

    def test_push_to_status_branch_passes(self):
        files = clean_files()
        files[".github/workflows/writer.yml"] = PUSH_STATUS_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {REPO: {"files": files, "protected": {"main": True, "status": False}}}
        )
        self.assertEqual(code, 0, lines)

    def test_known_customer_writer_push_to_main_is_allowed(self):
        files = clean_files()
        files[".github/workflows/customer-intake.yml"] = PUSH_MAIN_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {
                "KingVacua/pre-push-audit": {
                    "files": files,
                    "protected": {"main": True},
                }
            }
        )
        self.assertEqual(code, 0, lines)

    def test_known_free_owner_writer_push_to_main_is_allowed(self):
        files = clean_files()
        files[".github/workflows/free-owner-run.yml"] = PUSH_MAIN_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {
                "KingVacua/pre-push-audit": {
                    "files": files,
                    "protected": {"main": True},
                }
            }
        )
        self.assertEqual(code, 0, lines)

    def test_push_in_other_repo_named_customer_intake_is_flagged(self):
        files = clean_files()
        files[".github/workflows/customer-intake.yml"] = PUSH_MAIN_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {"KingVacua/Other": {"files": files, "protected": {"main": True}}}
        )
        self.assertEqual(code, 1, lines)
        self.assertIn("pushes to protected branch main", lines[0])

    def test_dynamic_branch_push_is_skipped(self):
        files = clean_files()
        files[".github/workflows/report.yml"] = PUSH_DYNAMIC_WORKFLOW
        code, lines, fetch = self.run_guard(
            {REPO: {"files": files, "protected": {"main": True}}}
        )
        self.assertEqual(code, 0, lines)
        self.assertFalse(
            any("/branches/" in url for url, _token in fetch.calls),
            fetch.calls,
        )

    def test_bare_push_to_protected_main_fails(self):
        files = clean_files()
        files[".github/workflows/writer.yml"] = PUSH_BARE_WORKFLOW
        code, lines, _fetch = self.run_guard(
            {REPO: {"files": files, "protected": {"main": True}}}
        )
        self.assertEqual(code, 1, lines)
        self.assertIn("pushes to protected branch main", lines[0])

    def test_uses_token_from_environment_and_only_get(self):
        fetch = FakeApi({REPO: {"files": clean_files()}})
        code, _lines = capture(
            ["--organizer", self.organizer([REPO])],
            fetch=fetch,
            environ={"GITHUB_TOKEN": "env-token"},
        )
        self.assertEqual(code, 0)
        self.assertTrue(fetch.calls)
        for _url, token in fetch.calls:
            self.assertEqual(token, "env-token")

    def test_missing_token_fails_loud(self):
        code, lines, _fetch = self.run_guard({REPO: {"files": clean_files()}}, environ={})
        self.assertEqual(code, 2, lines)
        self.assertTrue(lines[-1].startswith("::error title=Process guard failed::"))
        self.assertIn("No token in GH_TOKEN or GITHUB_TOKEN", lines[-1])

    def test_one_line_per_repo(self):
        repos = {
            "KingVacua/a": {"files": clean_files()},
            "KingVacua/b": {"files": clean_files()},
            "KingVacua/c": {
                "files": {
                    "AGENTS.md": AGENTS,
                    ".github/workflows/lane.yml": NO_CONCURRENCY_WORKFLOW,
                }
            },
        }
        code, lines, _fetch = self.run_guard(repos)
        self.assertEqual(code, 1, lines)
        self.assertEqual(len(lines), 4)
        for repo in repos:
            self.assertEqual(sum(1 for line in lines if line.startswith(repo + ":")), 1)

    def test_api_error_is_not_clean(self):
        class Broken(FakeApi):
            def __call__(self, url, token):
                raise guard.GuardError("HTTP 500.", status=500)

        fetch = Broken({})
        code, lines = capture(
            ["--organizer", self.organizer([REPO])],
            fetch=fetch,
            environ={"GH_TOKEN": "fake-token"},
        )
        self.assertEqual(code, 2, lines)
        self.assertIn("error: HTTP 500.", lines[0])
        self.assertNotIn("ok (1 repos)", " ".join(lines))

    def test_bare_requirement_fails_p99(self):
        files = clean_files()
        files["requirements.txt"] = "alpaca-py\n"
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn("requirements.txt:1: P99 unpinned requirement alpaca-py", lines[0])

    def test_ranged_requirement_fails_p99(self):
        files = clean_files()
        files["requirements.txt"] = "alpaca-py>=0.1\n"
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn("requirements.txt:1: P99 ranged requirement alpaca-py>=0.1", lines[0])

    def test_exact_pins_pass_p99(self):
        files = clean_files()
        files["requirements.txt"] = "# pins\nalpaca-py==0.45.0\npytest==9.2.0\n"
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1], "ok (1 repos)")

    def test_frozen_repo_requirements_are_read_only_skipped_p99(self):
        files = clean_files()
        files["requirements.txt"] = "fastapi>=0.1\n"
        code, lines, _fetch = self.run_guard({"KingVacua/vacua-site": {"files": files}})
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1], "ok (1 repos)")

    def test_schedule_without_workflow_dispatch_fails(self):
        files = clean_files()
        files[".github/workflows/stale-recycler.yml"] = SCHEDULE_ONLY_WORKFLOW
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 1, lines)
        self.assertIn(
            "scheduled workflow has no workflow_dispatch trigger: "
            ".github/workflows/stale-recycler.yml",
            lines[0],
        )

    def test_schedule_with_workflow_dispatch_passes(self):
        files = clean_files()
        files[".github/workflows/stale-recycler.yml"] = SCHEDULE_DISPATCH_WORKFLOW
        code, lines, _fetch = self.run_guard({REPO: {"files": files}})
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-1], "ok (1 repos)")

    def test_shipped_organizer_lists_18_repos(self):
        self.assertEqual(len(guard.load_organizer(ORGANIZER)), 18)


class WorkflowShapeTest(unittest.TestCase):
    def setUp(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            self.text = handle.read()

    def test_workflow_runs_on_pull_request_and_schedule(self):
        self.assertIn("\n  pull_request:\n", self.text)
        self.assertIn("schedule:", self.text)
        self.assertIn("process-guard:", self.text)
        self.assertIn("if: github.event_name != 'pull_request'", self.text)

    def test_process_guard_job_shape(self):
        start = self.text.index("  process-guard:")
        block = self.text[start:].split("\n  check:", 1)[0]
        self.assertIn("timeout-minutes:", block)
        self.assertIn("contents: read", block)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", block)
        self.assertNotIn("secrets.GH_TOKEN", block)
        self.assertIn(
            "python3 scripts/process_guard.py --organizer config/organizer.json", block
        )
        self.assertIn("persist-credentials: false", block)


if __name__ == "__main__":
    unittest.main()
