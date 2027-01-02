#!/usr/bin/env python3
"""Tests for scripts/new_customer_issue.py and the onboarding issue steps."""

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
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_workflows  # noqa: E402
import customers_watch  # noqa: E402
import new_customer_issue  # noqa: E402

REPO = "KingVacua/pre-push-audit"
CUSTOMER = "acme/widgets"
FOLDER = "acme-widgets"
REPORT_TEMPLATE = "customers/EXAMPLE-owner-repo/FIRST-REPORT.md"
REPORT = REPORT_TEMPLATE.replace("EXAMPLE-owner-repo", FOLDER)
MARKER = "<!-- new-customer:acme-widgets -->"


class FakeClient:
    """Fake GitHub API for listing issues and labels and writing issues."""

    def __init__(self, issues=None, labels=None, fail_post=False):
        self.issues = list(issues or [])
        self.labels = list(labels or [])
        self.fail_post = fail_post
        self.calls = []
        self.posts = []
        self.patches = []
        self.next_number = 100

    def get(self, path):
        self.calls.append(("GET", path))
        parsed = urllib.parse.urlsplit(path)
        if parsed.path.endswith("/labels"):
            return self.labels
        if parsed.path.endswith("/issues"):
            return self.issues
        raise AssertionError("unexpected GET %s" % path)

    def post(self, path, payload):
        self.calls.append(("POST", path, payload))
        if self.fail_post:
            raise new_customer_issue.ApiError("HTTP 500 on POST %s" % path)
        self.posts.append((path, payload))
        if path.endswith("/comments"):
            return {"id": 1}
        issue = {
            "number": self.next_number,
            "state": "open",
            "title": payload.get("title"),
            "body": payload.get("body"),
            "assignees": payload.get("assignees", []),
            "labels": [{"name": name} for name in payload.get("labels", [])],
        }
        self.next_number += 1
        self.issues.append(issue)
        return issue

    def patch(self, path, payload):
        self.calls.append(("PATCH", path, payload))
        self.patches.append((path, payload))
        for issue in self.issues:
            if path.endswith("/issues/%s" % issue.get("number")):
                issue.update(payload)
                return issue
        raise AssertionError("unexpected PATCH %s" % path)


class NewCustomerIssueTest(unittest.TestCase):
    def open_issue(self, client, **overrides):
        values = {
            "repository": CUSTOMER,
            "folder": FOLDER,
            "report_path": REPORT,
            "repo": REPO,
            "client": client,
            "name": "Sam",
            "note": "Please check this.",
        }
        values.update(overrides)
        return new_customer_issue.open_new_customer_issue(**values)

    def test_new_customer_opens_one_issue_with_required_facts(self):
        client = FakeClient()
        outcome = self.open_issue(client)
        self.assertEqual(outcome["action"], "opened")
        self.assertEqual(len(client.posts), 1)
        path, payload = client.posts[0]
        self.assertEqual(path, "/repos/%s/issues" % REPO)
        self.assertEqual(payload["title"], "New customer: acme/widgets")
        self.assertEqual(payload["assignees"], ["KingVacua"])
        self.assertNotIn("labels", payload)
        body = payload["body"]
        self.assertTrue(body.startswith(MARKER + "\n"))
        self.assertIn("Repository: acme/widgets", body)
        self.assertIn("Customer folder: customers/acme-widgets", body)
        self.assertIn("First report: customers/acme-widgets/FIRST-REPORT.md", body)
        self.assertIn("Amount: $19.77 a month", body)
        self.assertIn(customers_watch.PAYMENT_LINKS, body)
        for link in (
            "https://paypal.me/VacuaInterval/19.77USD",
            "https://cash.app/$JermontPowell6/19.77",
        ):
            self.assertEqual(body.count(link), 1)
        self.assertIn("Read the first report and send it with the payment link.", body)
        self.assertIn("Recording a payment later clears the month.", body)

    def test_repeat_run_adds_nothing(self):
        client = FakeClient()
        first = self.open_issue(client)
        second = self.open_issue(client)
        self.assertEqual(first["action"], "opened")
        self.assertEqual(second["action"], "none")
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(client.posts[0][0], "/repos/%s/issues" % REPO)

    def test_changed_fact_adds_one_comment(self):
        client = FakeClient()
        self.open_issue(client, note="First note.")
        changed = self.open_issue(client, note="Second note.")
        self.assertEqual(changed["action"], "commented")
        self.assertEqual(len(client.posts), 2)
        path, payload = client.posts[1]
        self.assertEqual(
            path, "/repos/%s/issues/100/comments" % REPO
        )
        self.assertIn("Second note.", payload["body"])
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(client.patches[0][0], "/repos/%s/issues/100" % REPO)
        again = self.open_issue(client, note="Second note.")
        self.assertEqual(again["action"], "none")
        self.assertEqual(len(client.posts), 2)
        self.assertEqual(len(client.patches), 1)

    def test_closed_issue_leads_to_new_issue(self):
        closed = {
            "number": 5,
            "state": "closed",
            "body": MARKER + "\n\nRepository: acme/widgets\n",
        }
        client = FakeClient(issues=[closed])
        outcome = self.open_issue(client)
        self.assertEqual(outcome["action"], "opened")
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(client.posts[0][0], "/repos/%s/issues" % REPO)
        self.assertNotIn("/comments", client.posts[0][0])

    def test_example_folder_opens_no_issue(self):
        client = FakeClient()
        outcome = self.open_issue(
            client,
            repository="EXAMPLE-owner/EXAMPLE-repo",
            folder="EXAMPLE-owner-EXAMPLE-repo",
            report_path="customers/EXAMPLE-owner-EXAMPLE-repo/FIRST-REPORT.md",
        )
        self.assertEqual(outcome["action"], "none")
        self.assertEqual(client.calls, [])
        self.assertEqual(client.posts, [])

    def test_refused_request_opens_no_issue(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "request.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "name": "Sam",
                        "email": "sam@example.com",
                        "repository": "EXAMPLE-owner/EXAMPLE-repo",
                        "note": "Please check this.",
                    },
                    handle,
                )
            code = new_customer_issue.main(
                [
                    "--request",
                    path,
                    "--repo",
                    REPO,
                ],
                client=client,
            )
        self.assertEqual(code, 0)
        self.assertEqual(client.calls, [])
        self.assertEqual(client.posts, [])

    def test_invalid_request_opens_no_issue(self):
        client = FakeClient()
        code = new_customer_issue.main(
            [
                "--repository",
                "https://gitlab.com/acme/widgets",
                "--repo",
                REPO,
            ],
            client=client,
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(client.calls, [])
        self.assertEqual(client.posts, [])

    def test_name_and_note_cannot_break_body(self):
        client = FakeClient()
        outcome = self.open_issue(
            client,
            name="Sam\n# Heading",
            note="See [click](https://evil.example)\n- item",
        )
        body = outcome["body"]
        self.assertTrue(body.startswith(MARKER + "\n"))
        self.assertNotIn("\n# Heading", body)
        self.assertNotIn("](https://evil.example)", body)
        self.assertNotIn("evil.example", body)
        self.assertNotIn("\n- item", body)
        self.assertIn("Sam Heading", body)
        self.assertIn("See click - item", body)
        self.assertEqual(body.count(MARKER), 1)

    def test_api_failure_fails_with_plain_line(self):
        client = FakeClient(fail_post=True)
        code = new_customer_issue.main(
            [
                "--repository",
                CUSTOMER,
                "--folder",
                FOLDER,
                "--report-path",
                REPORT,
                "--repo",
                REPO,
            ],
            client=client,
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(client.posts, [])
        self.assertEqual(len(client.calls), 3)

    def test_api_failure_line_names_repository_and_error(self):
        client = FakeClient(fail_post=True)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = new_customer_issue.main(
                [
                    "--repository",
                    CUSTOMER,
                    "--folder",
                    FOLDER,
                    "--report-path",
                    REPORT,
                    "--repo",
                    REPO,
                ],
                client=client,
            )
        self.assertNotEqual(code, 0)
        line = stderr.getvalue()
        self.assertIn(CUSTOMER, line)
        self.assertIn("HTTP 500", line)
        self.assertEqual(len(line.strip().splitlines()), 1)

    def test_existing_customer_or_money_label_is_used(self):
        for labels, expected in (
            ([{"name": "bug"}, {"name": "customers"}], ["customers"]),
            ([{"name": "money"}], ["money"]),
            ([{"name": "bug"}], None),
        ):
            with self.subTest(labels=labels):
                client = FakeClient(labels=labels)
                self.open_issue(client)
                payload = client.posts[0][1]
                if expected is None:
                    self.assertNotIn("labels", payload)
                else:
                    self.assertEqual(payload["labels"], expected)

    def test_request_file_name_and_note_are_plain(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "request.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "name": "Sam\n# Heading",
                        "email": "sam@example.com",
                        "repository": CUSTOMER,
                        "note": "See [click](https://evil.example)\n- item",
                    },
                    handle,
                )
            code = new_customer_issue.main(
                [
                    "--request",
                    path,
                    "--repository",
                    CUSTOMER,
                    "--folder",
                    FOLDER,
                    "--report-path",
                    REPORT,
                    "--repo",
                    REPO,
                ],
                client=client,
            )
        self.assertEqual(code, 0)
        body = client.posts[0][1]["body"]
        self.assertNotIn("\n# Heading", body)
        self.assertNotIn("evil.example", body)
        self.assertIn("Sam Heading", body)
        self.assertIn("See click - item", body)


class NewCustomerIssueWorkflowTest(unittest.TestCase):
    def load(self, name):
        path = os.path.join(ROOT, ".github", "workflows", name)
        with open(path, encoding="utf-8") as handle:
            return check_workflows.load_yaml(handle.read())

    def test_both_workflows_keep_top_permissions_and_grant_issues_write_on_job(self):
        for name in ("customer-onboard.yml", "customer-intake.yml"):
            with self.subTest(workflow=name):
                doc = self.load(name)
                self.assertEqual(doc.data.get("permissions"), "{}")
                jobs = doc.data.get("jobs") or {}
                self.assertTrue(jobs)
                for job in jobs.values():
                    permissions = job.get("permissions") or {}
                    self.assertEqual(permissions.get("issues"), "write")
                    self.assertEqual(permissions.get("contents"), "write")

    def test_issue_step_runs_after_commit_and_only_for_new_real_customers(self):
        for name in ("customer-onboard.yml", "customer-intake.yml"):
            with self.subTest(workflow=name):
                doc = self.load(name)
                steps = [
                    step
                    for _job, _index, step, _path in check_workflows.steps_of(doc)
                ]
                names = [step.get("name") for step in steps]
                commit = names.index("Commit the customer folder and state")
                issue = names.index("Open the new customer issue")
                self.assertLess(commit, issue)
                issue_step = steps[issue]
                condition = str(issue_step.get("if") or "")
                self.assertIn("steps.customer.outputs.created == 'true'", condition)
                run = check_workflows.run_text(issue_step)
                self.assertIn("scripts/new_customer_issue.py", run)
                if name == "customer-intake.yml":
                    self.assertIn("steps.customer.outputs.skip != 'true'", condition)
                    self.assertIn("--request", run)


if __name__ == "__main__":
    unittest.main()
