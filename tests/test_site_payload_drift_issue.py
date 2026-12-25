#!/usr/bin/env python3
"""Tests for scripts/site_payload_drift_issue.py and the drift workflow."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_site_payload  # noqa: E402
import site_payload_drift_issue as drift  # noqa: E402

REPO = "KingVacua/pre-push-audit"
SITE_COMMIT = "a" * 40
DATE = "2026-12-18"
FAILED_OUTPUT = (
    "Site payload fixture stale for service-request: public "
    "KingVacua/vacua-site app/intake.py at main differs from "
    "tests/fixtures/site_payload/app_intake.py.\n"
    "Site payload mismatch for service-request: missing key: email.\n"
    "Site payload mismatch for service-request: extra key: email_address.\n"
)
PASSED_OUTPUT = (
    "Site payload fixture current for service-request: public "
    "KingVacua/vacua-site app/intake.py at main matches "
    "tests/fixtures/site_payload/app_intake.py.\n"
    "Site payload matches customer intake for service-request: name, email, "
    "repository, note, site_reference_id.\n"
)
FETCH_ERROR_OUTPUT = (
    "Site payload infrastructure failure: contract service-request cannot fetch "
    "https://raw.githubusercontent.com/KingVacua/vacua-site/main/app/intake.py: "
    "HTTP Error 503: Backend.max_conn reached.\n"
)


class FakeClient:
    """Fake GitHub API for listing, opening, updating and closing issues."""

    def __init__(self, issues=None, create_response=None):
        self.issues = list(issues or [])
        self.create_response = create_response
        self.get_calls = []
        self.posts = []
        self.patches = []
        self.opened = []
        self.comments = []

    def _next_number(self):
        numbers = [
            int(issue.get("number"))
            for issue in self.issues
            if isinstance(issue, dict) and issue.get("number") is not None
        ]
        return max(numbers + [99]) + 1

    def get(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected GET path: %s" % path)
        self.get_calls.append(path)
        return list(self.issues)

    def post(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected POST path: %s" % path)
        self.posts.append((path, payload))
        if len(parts) >= 6 and parts[5] == "comments":
            self.comments.append(payload)
            return {"id": len(self.comments), "body": payload.get("body", "")}
        if self.create_response is not None:
            return self.create_response
        number = self._next_number()
        issue = {
            "number": number,
            "title": payload["title"],
            "body": payload["body"],
            "state": "open",
            "assignees": payload.get("assignees", []),
            "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
        }
        self.opened.append(payload)
        self.issues.append(issue)
        return issue

    def patch(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 5 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected PATCH path: %s" % path)
        self.patches.append((path, payload))
        number = int(parts[4])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return issue
        raise AssertionError("no issue #%s to update" % number)


def issue(number=100, state="open", body=None, title=None):
    return {
        "number": number,
        "title": title or drift.issue_title(DATE),
        "body": body if body is not None else "<!-- site-payload-drift -->\n",
        "state": state,
        "assignees": [{"login": "KingVacua"}],
        "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
    }


class SitePayloadDriftIssueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.failed = self.write("failed.txt", FAILED_OUTPUT)
        self.passed = self.write("passed.txt", PASSED_OUTPUT)

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_main(self, client, *args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = drift.main(list(args), client=client)
        return code, out.getvalue(), err.getvalue()

    def failure_args(self, output=None, date=DATE):
        return (
            "--repo",
            REPO,
            "--owner",
            "KingVacua",
            "--check-exit-code",
            "1",
            "--output-file",
            output or self.failed,
            "--site-commit",
            SITE_COMMIT,
            "--date",
            date,
        )

    def pass_args(self, date=DATE):
        return (
            "--repo",
            REPO,
            "--owner",
            "KingVacua",
            "--check-exit-code",
            "0",
            "--output-file",
            self.passed,
            "--site-commit",
            SITE_COMMIT,
            "--date",
            date,
        )

    def test_fetch_error_is_infrastructure_failure_and_never_drift_issue(self):
        output = self.write("fetch-error.txt", FETCH_ERROR_OUTPUT)
        open_issue = issue(number=100, state="open")
        client = FakeClient([open_issue])
        args = (
            "--repo",
            REPO,
            "--owner",
            "KingVacua",
            "--check-exit-code",
            "2",
            "--output-file",
            output,
            "--site-commit",
            SITE_COMMIT,
            "--date",
            DATE,
        )
        code, out, err = self.run_main(client, *args)
        self.assertEqual(code, 1, err)
        self.assertEqual(client.get_calls, [])
        self.assertEqual(client.posts, [])
        self.assertEqual(client.patches, [])
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.issues[0]["state"], "open")
        self.assertIn("Site payload infrastructure failure", out)
        self.assertIn("HTTP Error 503: Backend.max_conn reached", out)
        self.assertNotIn("drift", out.lower())
        self.assertNotIn("Site payload check failed", out)

    def test_exit_two_without_marker_is_infrastructure_failure_not_drift(self):
        output = self.write("plain-failure.txt", "Site payload check failed: bad pin.\n")
        client = FakeClient([])
        args = (
            "--repo",
            REPO,
            "--owner",
            "KingVacua",
            "--check-exit-code",
            "2",
            "--output-file",
            output,
            "--site-commit",
            SITE_COMMIT,
            "--date",
            DATE,
        )
        code, out, err = self.run_main(client, *args)
        self.assertEqual(code, 1, err)
        self.assertEqual(client.get_calls, [])
        self.assertEqual(client.opened, [])
        self.assertIn("Site payload infrastructure failure", out)
        self.assertIn("no issue was opened, updated or closed", out)
        self.assertNotIn("drift", out.lower())

    def test_open_issue_on_failure(self):
        client = FakeClient([])
        code, out, err = self.run_main(client, *self.failure_args())
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        payload = client.opened[0]
        self.assertEqual(payload["title"], "Site payload drift found (2026-12-18)")
        self.assertEqual(payload["assignees"], ["KingVacua"])
        body = payload["body"]
        contract = check_site_payload.load_manifest()[0]
        pin_commit = contract["site_commit"]
        pin_blob = contract["site_blob_sha"]
        self.assertIn("<!-- site-payload-drift -->", body)
        self.assertIn("Changed key: email (missing) for service-request.", body)
        self.assertIn(
            "Changed key: email_address (extra) for service-request.", body
        )
        self.assertIn(
            "Site file: KingVacua/vacua-site app/intake.py at main.", body
        )
        self.assertIn("Site commit: %s." % SITE_COMMIT, body)
        self.assertIn(
            "Fixture pin: tests/fixtures/site_payload/app_intake.py at site "
            "commit %s blob %s." % (pin_commit, pin_blob),
            body,
        )
        self.assertIn(
            "Runbook command: git show %s:app/intake.py" % pin_commit,
            body,
        )
        self.assertIn(
            "Runbook command: git rev-parse %s:app/intake.py" % pin_commit,
            body,
        )
        self.assertIn(
            "Runbook command: python3 scripts/check_site_payload.py", body
        )
        self.assertIn(
            "Runbook command: python3 scripts/check_site_payload.py --live",
            body,
        )
        self.assertIn("Opened site payload drift issue #100.", out)
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])

    def test_repeat_failure_same_facts_is_noop(self):
        first = FakeClient([])
        code, _out, err = self.run_main(first, *self.failure_args())
        self.assertEqual(code, 0, err)
        existing = first.issues[0]
        client = FakeClient([existing])
        code, out, err = self.run_main(client, *self.failure_args())
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("already current", out)

    def test_changed_facts_adds_one_comment_and_updates_body(self):
        first = FakeClient([])
        code, _out, err = self.run_main(first, *self.failure_args())
        self.assertEqual(code, 0, err)
        existing = first.issues[0]
        changed = self.write(
            "changed.txt",
            "Site payload mismatch for service-request: extra key: phone.\n",
        )
        client = FakeClient([existing])
        code, out, err = self.run_main(
            client, *self.failure_args(output=changed)
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(len(client.comments), 1)
        self.assertIn("Changed key: phone (extra)", client.patches[0][1]["body"])
        self.assertIn("Changed key: phone (extra)", client.comments[0]["body"])
        self.assertIn("facts changed on 2026-12-18", client.comments[0]["body"])
        self.assertIn("Updated site payload drift issue #100", out)

    def test_closed_issue_opens_new_issue(self):
        closed = issue(number=100, state="closed")
        client = FakeClient([closed])
        code, out, err = self.run_main(client, *self.failure_args())
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.patches, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertEqual(client.issues[1]["state"], "open")
        self.assertEqual(
            client.issues[1]["title"], "Site payload drift found (2026-12-18)"
        )
        self.assertIn("Opened site payload drift issue #101", out)

    def test_pass_closes_open_issue_with_one_comment(self):
        open_issue = issue(number=100, state="open")
        client = FakeClient([open_issue])
        code, out, err = self.run_main(client, *self.pass_args())
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(len(client.comments), 1)
        self.assertEqual(len(client.patches), 1)
        self.assertIn("fixed on 2026-12-18", client.comments[0]["body"])
        self.assertEqual(client.patches[0][1], {"state": "closed"})
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertIn("Added one comment and closed", out)

    def test_pass_with_no_issue_does_nothing(self):
        client = FakeClient([])
        code, out, err = self.run_main(client, *self.pass_args())
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("no open site payload drift issue", out)

    def test_pass_with_closed_issue_does_nothing(self):
        client = FakeClient([issue(number=100, state="closed")])
        code, out, err = self.run_main(client, *self.pass_args())
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("no open site payload drift issue", out)

    def test_break_failed_check_with_no_issue_does_not_exit_zero(self):
        client = FakeClient([], create_response={})
        code, out, err = self.run_main(client, *self.failure_args())
        self.assertNotEqual(code, 0, out)
        self.assertIn("no number", err)
        self.assertEqual(client.opened, [])

    def test_workflow_has_minimal_permissions_and_issue_job(self):
        path = os.path.join(
            ROOT, ".github", "workflows", "site-payload-drift.yml"
        )
        with open(path, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("permissions: {}", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn("issues: write", workflow)
        self.assertNotIn("secrets.", workflow)
        self.assertIn("GH_TOKEN: ${{ github.token }}", workflow)
        self.assertIn("needs: check", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("python3 scripts/site_payload_drift_issue.py", workflow)
        self.assertIn("--owner KingVacua", workflow)
        self.assertIn("--check-exit-code", workflow)
        self.assertIn("--output-file", workflow)
        self.assertIn("--site-commit", workflow)
        self.assertIn("cron: '27 14 * * *'", workflow)
        self.assertIn("push:", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertNotIn("git push", workflow)
        self.assertNotIn("Report only", workflow)
        self.assertNotIn("no token or secret", workflow)
        self.assertIn("opens or updates one issue", workflow)
        self.assertIn("Site payload drift found", workflow)
        self.assertIn("site-payload-drift", workflow)
        self.assertIn("fixture refresh commit", workflow)

    def test_docs_name_the_issue_script_and_workflow(self):
        for rel in (
            "README.md",
            "docs/OPERATIONS.md",
            "docs/SERVICE-RUNBOOK.md",
        ):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("site-payload-drift.yml", text)
            self.assertIn("scripts/site_payload_drift_issue.py", text)
        with open(
            os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"), encoding="utf-8"
        ) as handle:
            runbook = handle.read()
        self.assertIn("Site payload drift found", runbook)
        self.assertIn("site-payload-drift", runbook)
        self.assertIn("comments only when the facts change", runbook)
        with open(
            os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8"
        ) as handle:
            operations = handle.read()
        self.assertNotIn("no issue and no token", operations)
        self.assertIn("Site payload drift found", operations)

    def test_manifest_contract_is_used_for_fixture_pin(self):
        contracts = check_site_payload.load_manifest()
        self.assertEqual(contracts[0]["name"], "service-request")
        self.assertEqual(
            contracts[0]["fixture"], "tests/fixtures/site_payload/app_intake.py"
        )


if __name__ == "__main__":
    unittest.main()
