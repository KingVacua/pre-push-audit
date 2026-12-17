#!/usr/bin/env python3
"""Tests for scripts/customer_dispatch.py with a fake GitHub client."""

import base64
import contextlib
import datetime as dt
import io
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_dispatch  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"

CLEAN = """# Purpose: Run the checks.
# State: live
name: ci
on: [push]
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@%s  # v4.2.2
      - run: echo ok
""" % SHA

HIGH = CLEAN.replace("actions/checkout@%s  # v4.2.2" % SHA, "actions/checkout@v4")


class FakeClient:
    """A small GitHub API fake for the paths the dispatcher reads."""

    def __init__(self, repos):
        self.repos = repos
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 3 or parts[0] != "repos":
            raise AssertionError("unexpected API path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        if repo not in self.repos:
            raise customer_dispatch.NotFound("HTTP 404 on GET %s" % path)
        data = self.repos[repo]
        if rest == "":
            return {"private": data.get("private", False), "full_name": repo}
        if rest == "contents/.github/workflows":
            if data.get("no_workflows"):
                raise customer_dispatch.NotFound("HTTP 404 on GET %s" % path)
            return [
                {"type": "file", "path": ".github/workflows/" + name, "name": name}
                for name in sorted(data.get("workflows", {}))
            ]
        if rest.startswith("contents/.github/workflows/"):
            name = rest.split("/")[-1]
            files = data.get("workflows", {})
            if name not in files:
                raise customer_dispatch.NotFound("HTTP 404 on GET %s" % path)
            return {
                "encoding": "base64",
                "content": base64.b64encode(files[name].encode("utf-8")).decode("ascii"),
            }
        raise AssertionError("unexpected API path: %s" % path)


class FakeRunner:
    def __init__(self, diff_code=1):
        self.calls = []
        self.diff_code = diff_code

    def __call__(self, args, check=False):
        self.calls.append(list(args))
        if args[:2] == ["git", "diff"]:
            return subprocess.CompletedProcess(args, self.diff_code)
        return subprocess.CompletedProcess(args, 0)


class NoCommitRunner:
    def __call__(self, args, check=False):
        raise AssertionError("commit must not run in report-only mode")


def readme(repo, last="2026-11-01"):
    return (
        "# Customer: %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: 2026-12-01\n"
        "- Price: $19.77 per month\n"
        "- Day 1 findings: 1 finding (1 Low)\n"
        "- Last monthly report: %s\n\n"
        "## Fixed\n\n"
        % (repo, repo, last)
    )


class CustomerDispatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write_customer(self, folder, repo, last="2026-11-01"):
        path = os.path.join(self.tmp.name, folder, "README.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(readme(repo, last=last))

    def run_main(self, argv, client, runner=None, today=None):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customer_dispatch.main(
                argv,
                client=client,
                today=today or dt.date(2026, 12, 16),
                runner=runner or FakeRunner(),
            )
        return code, out.getvalue(), err.getvalue()

    def test_valid_input_writes_one_report_and_one_readme(self):
        client = FakeClient({"acme/widgets": {"workflows": {"ci.yml": HIGH}}})
        code, out, err = self.run_main(
            [
                "--repository",
                "acme/widgets",
                "--note",
                "First look",
                "--mode",
                "report-only",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("Repository: acme/widgets. Findings: 1. Worst level: High. File:", out)
        self.assertIn("Committed: no", out)
        self.assertEqual(os.listdir(self.tmp.name), ["acme-widgets"])
        reports = os.path.join(self.tmp.name, "acme-widgets", "reports")
        self.assertEqual(
            sorted(os.listdir(reports)),
            ["acme-widgets-2026-12-16.json", "acme-widgets-2026-12-16.md"],
        )
        with open(os.path.join(reports, "acme-widgets-2026-12-16.md"), encoding="utf-8") as handle:
            markdown = handle.read()
        self.assertIn("Note: First look", markdown)
        with open(os.path.join(self.tmp.name, "acme-widgets", "README.md"), encoding="utf-8") as handle:
            customer = handle.read()
        self.assertIn("- Repository: https://github.com/acme/widgets", customer)
        self.assertIn("- Start date: 2026-12-16", customer)
        self.assertIn("- Price: $19.77 per month", customer)
        self.assertIn("- Day 1 findings: 1 finding (1 High)", customer)
        self.assertIn("- Last monthly report: 2026-12-16", customer)

    def test_bad_input_refuses_with_its_line(self):
        client = FakeClient({})
        code, out, err = self.run_main(
            [
                "--repository",
                "not-a-repo",
                "--mode",
                "report-only",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(err, "Refused: repository must be written as owner/repo.\n")
        self.assertEqual(client.calls, [])
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_private_repository_refuses(self):
        client = FakeClient({"acme/private": {"private": True}})
        code, out, err = self.run_main(
            [
                "--repository",
                "acme/private",
                "--mode",
                "report-only",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused: acme/private is private.", err)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_missing_repository_refuses(self):
        client = FakeClient({})
        code, out, err = self.run_main(
            [
                "--repository",
                "acme/missing",
                "--mode",
                "report-only",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused: acme/missing was not found or is not public.", err)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_report_only_leaves_no_commit(self):
        client = FakeClient({"acme/widgets": {"workflows": {"ci.yml": CLEAN}}})
        runner = NoCommitRunner()
        code, out, err = self.run_main(
            [
                "--repository",
                "acme/widgets",
                "--mode",
                "report-only",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=runner,
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Committed: no", out)

    def test_report_and_commit_commits_the_files(self):
        client = FakeClient({"acme/widgets": {"workflows": {"ci.yml": HIGH}}})
        runner = FakeRunner(diff_code=1)
        code, out, err = self.run_main(
            [
                "--repository",
                "acme/widgets",
                "--mode",
                "report-and-commit",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=runner,
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Committed: yes", out)
        commands = [call[:3] for call in runner.calls]
        self.assertIn(["git", "add", "--"], commands)
        self.assertIn(["git", "diff", "--cached"], commands)
        self.assertIn(["git", "commit", "-q"], commands)

    def test_monthly_pass_covers_every_customer_once(self):
        self.write_customer("acme-one", "acme/one")
        self.write_customer("acme-two", "acme/two")
        self.write_customer("EXAMPLE-owner-repo", "example-owner/example-repo")
        client = FakeClient(
            {
                "acme/one": {"workflows": {"ci.yml": CLEAN}},
                "acme/two": {"workflows": {"ci.yml": HIGH}},
                "example-owner/example-repo": {"workflows": {"ci.yml": CLEAN}},
            }
        )
        runner = FakeRunner(diff_code=1)
        code, out, err = self.run_main(
            [
                "--monthly",
                "--commit",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=runner,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        metadata_calls = [
            path for path in client.calls if path.startswith("/repos/") and path.count("/") == 3
        ]
        self.assertEqual(metadata_calls, ["/repos/acme/one", "/repos/acme/two"])
        self.assertEqual(out.count("Repository: acme/one. Findings: 0. Worst level: None."), 1)
        self.assertEqual(out.count("Repository: acme/two. Findings: 1. Worst level: High."), 1)
        self.assertNotIn("EXAMPLE-owner-repo", out)
        self.assertTrue(
            os.path.isfile(os.path.join(self.tmp.name, "acme-one", "reports", "acme-one-2026-12-16.md"))
        )
        self.assertTrue(
            os.path.isfile(os.path.join(self.tmp.name, "acme-two", "reports", "acme-two-2026-12-16.md"))
        )
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "EXAMPLE-owner-repo", "reports")))
        commits = [call for call in runner.calls if call[:2] == ["git", "commit"]]
        self.assertEqual(len(commits), 1)

    def test_example_folder_is_never_scanned(self):
        self.write_customer("EXAMPLE-owner-repo", "example-owner/example-repo")
        client = FakeClient({"example-owner/example-repo": {"workflows": {"ci.yml": CLEAN}}})
        code, out, err = self.run_main(
            [
                "--monthly",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        self.assertEqual(client.calls, [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "EXAMPLE-owner-repo", "reports")))

    def test_monthly_pass_skips_a_broken_example_customer(self):
        self.write_customer("acme-one", "acme/one")
        os.makedirs(os.path.join(self.tmp.name, "EXAMPLE-broken"))
        client = FakeClient({"acme/one": {"workflows": {"ci.yml": CLEAN}}})
        code, out, err = self.run_main(
            [
                "--monthly",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("EXAMPLE-broken", err)
        self.assertTrue(
            os.path.isfile(
                os.path.join(
                    self.tmp.name,
                    "acme-one",
                    "reports",
                    "acme-one-2026-12-16.md",
                )
            )
        )

    def test_monthly_pass_missing_customers_folder_fails(self):
        missing = os.path.join(self.tmp.name, "missing")
        code, out, err = self.run_main(
            [
                "--monthly",
                "--customers-dir",
                missing,
                "--date",
                "2026-12-16",
            ],
            FakeClient({}),
            runner=NoCommitRunner(),
        )
        self.assertEqual(code, 1)
        self.assertIn("customer folder does not exist", err)

    def test_existing_report_file_is_not_overwritten(self):
        self.write_customer("acme-widgets", "acme/widgets", last="2026-11-01")
        reports = os.path.join(self.tmp.name, "acme-widgets", "reports")
        os.makedirs(reports)
        existing = os.path.join(reports, "acme-widgets-2026-12-16.md")
        with open(existing, "w", encoding="utf-8") as handle:
            handle.write("old report\n")
        client = FakeClient({"acme/widgets": {"workflows": {"ci.yml": HIGH}}})
        code, out, err = self.run_main(
            [
                "--repository",
                "acme/widgets",
                "--mode",
                "report-and-commit",
                "--customers-dir",
                self.tmp.name,
                "--date",
                "2026-12-16",
            ],
            client,
            runner=FakeRunner(diff_code=1),
        )
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("Refused: report already exists:", err)
        with open(existing, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "old report\n")
        with open(os.path.join(self.tmp.name, "acme-widgets", "README.md"), encoding="utf-8") as handle:
            self.assertIn("- Last monthly report: 2026-11-01", handle.read())


if __name__ == "__main__":
    unittest.main()
