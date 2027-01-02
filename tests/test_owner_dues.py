#!/usr/bin/env python3
"""Tests for scripts/owner_dues.py and the owner dues workflow."""

import contextlib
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

import customers_watch  # noqa: E402
import owner_dues  # noqa: E402

REPO = "KingVacua/pre-push-audit"
DATE = "2026-12-01"


def readme(repository):
    return (
        "# Customer: %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: 2026-11-01\n"
        "- Price: $19.77 per month\n"
        "- Day 1 findings: 1 finding (1 Medium)\n"
        "- Last monthly report: none\n\n"
        "## Fixed\n\n"
        % (repository, repository)
    )


class FakeClient:
    """Fake GitHub API for listing and opening issues."""

    def __init__(self, issues=None):
        self.issues = list(issues or [])
        self.posts = []

    def get(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected GET path: %s" % path)
        return list(self.issues)

    def post(self, path, payload):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected POST path: %s" % path)
        self.posts.append((path, payload))
        issue = {
            "number": 100 + len(self.posts),
            "title": payload["title"],
            "body": payload["body"],
            "state": "open",
            "assignees": payload.get("assignees", []),
            "html_url": "https://github.com/%s/issues/%d"
            % (REPO, 100 + len(self.posts)),
        }
        self.issues.append(issue)
        return issue


class OwnerDuesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    def write_index(self, entries):
        with open(
            os.path.join(self.customers, "index.json"), "w", encoding="utf-8"
        ) as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "updated": "2027-01-01T00:00:00Z",
                    "customers": entries,
                },
                handle,
                indent=2,
            )
            handle.write("\n")

    def add_customer(self, name, month=None, mail=True):
        folder = os.path.join(self.customers, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(readme(name.replace("-", "/", 1)))
        if month:
            reports = os.path.join(folder, "reports")
            os.makedirs(reports, exist_ok=True)
            with open(os.path.join(reports, month + ".md"), "w", encoding="utf-8") as handle:
                handle.write("# Monthly report for %s - %s\n" % (name, month))
            if mail:
                with open(
                    os.path.join(reports, month + "-mail.txt"),
                    "w",
                    encoding="utf-8",
                ) as handle:
                    handle.write(
                        customers_watch.render_mail(
                            {
                                "month": month,
                                "payment_line": customers_watch.payment_line(
                                    month
                                ),
                            }
                        )
                    )
        return folder

    def run_main(self, client, customers=None, date=DATE):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = owner_dues.main(
                [
                    "--customers-dir",
                    customers or self.customers,
                    "--repo",
                    REPO,
                    "--owner",
                    "KingVacua",
                ],
                client=client,
                date=date,
            )
        return code, out.getvalue(), err.getvalue()

    def test_lists_real_customers_and_opens_one_issue(self):
        self.add_customer("acme-widgets")
        self.add_customer("other-repo")
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(len(client.posts), 1)
        path, payload = client.posts[0]
        self.assertEqual(path, "/repos/%s/issues" % REPO)
        self.assertEqual(
            payload["title"], "Collect $19.77 from each customer for 2026-12"
        )
        self.assertEqual(payload["assignees"], ["KingVacua"])
        body = payload["body"]
        self.assertIn("Amount due: $19.77 a month per customer.", body)
        self.assertIn("Total due: $39.54 for 2026-12.", body)
        self.assertIn("acme-widgets", body)
        self.assertIn("other-repo", body)
        self.assertIn("reports/2026-12-mail.txt", body)
        self.assertIn("<owner>-<repo>", body)
        self.assertIn("payment link", body)
        self.assertIn(customers_watch.PAYMENT_LINKS, body)
        for link in (
            "https://paypal.me/VacuaInterval/19.77USD",
            "https://cash.app/$JermontPowell6/19.77",
        ):
            self.assertEqual(body.count(link), 1)
        self.assertIn("sends no mail and takes no money", body)
        self.assertIn("Opened issue #101 for 2026-12", out)
        self.assertEqual(owner_dues.MONTHLY_PRICE, customers_watch.MONTHLY_PRICE)
        self.assertEqual(owner_dues.MONTHLY_PRICE, "$19.77 a month")

    def test_example_customer_is_skipped(self):
        self.add_customer("acme-widgets")
        example = self.add_customer("EXAMPLE-owner-repo")
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("acme-widgets", body)
        self.assertNotIn("EXAMPLE-owner-repo", body)
        self.assertNotIn("example-owner", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)
        self.assertIn("Skipped entries: 1 (demo or own-repo, not billed).", body)
        self.assertTrue(os.path.isdir(example))

    def test_real_outside_customer_still_bills_with_zero_skipped(self):
        self.add_customer("acme-widgets")
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Skipped entries: 0 (demo or own-repo, not billed).", body)
        self.assertIn("acme-widgets", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)

    def test_kingvacua_own_repo_is_never_billed(self):
        self.add_customer("acme-widgets")
        own = self.add_customer("KingVacua-internal-repo")
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Skipped entries: 1 (demo or own-repo, not billed).", body)
        self.assertIn("acme-widgets", body)
        self.assertNotIn("KingVacua-internal-repo", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)
        self.assertTrue(os.path.isdir(own))

    def test_demo_marked_folder_is_never_billed(self):
        self.add_customer("acme-widgets")
        demo = self.add_customer("demo-widgets")
        self.write_index(
            [
                {
                    "folder": "demo-widgets",
                    "repository": "demo/widgets",
                    "state": "ready to send",
                    "demo": True,
                    "updated": "2027-01-01T00:00:00Z",
                }
            ]
        )
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Skipped entries: 1 (demo or own-repo, not billed).", body)
        self.assertIn("acme-widgets", body)
        self.assertNotIn("demo-widgets", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)
        self.assertTrue(os.path.isdir(demo))

    def test_skipped_count_includes_examples_own_and_demo(self):
        self.add_customer("acme-widgets")
        self.add_customer("KingVacua-own-repo")
        self.add_customer("demo-widgets")
        self.add_customer("EXAMPLE-owner-repo")
        self.write_index(
            [
                {
                    "folder": "demo-widgets",
                    "repository": "demo/widgets",
                    "state": "ready to send",
                    "demo": True,
                    "updated": "2027-01-01T00:00:00Z",
                }
            ]
        )
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Skipped entries: 3 (demo or own-repo, not billed).", body)
        self.assertIn("acme-widgets", body)
        for skipped in ("KingVacua-own-repo", "demo-widgets", "EXAMPLE-owner-repo"):
            self.assertNotIn(skipped, body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)

    def test_only_skipped_entries_open_nothing_and_name_skipped_count(self):
        self.add_customer("KingVacua-pre-push-audit")
        self.add_customer("demo-widgets")
        self.write_index(
            [
                {
                    "folder": "demo-widgets",
                    "repository": "demo/widgets",
                    "state": "ready to send",
                    "demo": True,
                    "updated": "2027-01-01T00:00:00Z",
                }
            ]
        )
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertIn("No customer folders. No issue opened.", out)
        self.assertIn("Skipped entries: 2 (demo or own-repo, not billed).", out)

    def test_refresh_index_preserves_demo_marker(self):
        import add_customer_from_request

        self.add_customer("demo-widgets")
        self.write_index(
            [
                {
                    "folder": "demo-widgets",
                    "repository": "demo/widgets",
                    "state": "waiting for a first report",
                    "demo": True,
                    "updated": "2027-01-01T00:00:00Z",
                }
            ]
        )
        add_customer_from_request.refresh_index(
            self.customers, now="2027-01-01T00:00:00Z"
        )
        with open(
            os.path.join(self.customers, "index.json"), encoding="utf-8"
        ) as handle:
            data = json.load(handle)
        self.assertEqual(len(data["customers"]), 1)
        self.assertIs(data["customers"][0].get("demo"), True)

    def test_second_run_opens_no_duplicate(self):
        self.add_customer("acme-widgets")
        client = FakeClient()
        first_code, first_out, first_err = self.run_main(client)
        self.assertEqual(first_code, 0, first_err)
        self.assertEqual(len(client.posts), 1)
        self.assertIn("<!-- owner-dues:2026-12 -->", client.posts[0][1]["body"])
        second_code, second_out, second_err = self.run_main(client)
        self.assertEqual(second_code, 0, second_err)
        self.assertEqual(len(client.posts), 1)
        self.assertIn("already exists; no new issue opened", second_out)
        self.assertNotEqual(first_out, second_out)

    def test_closed_month_issue_blocks_a_second_dues_issue(self):
        self.add_customer("acme-widgets")
        closed = {
            "number": 50,
            "title": "Collect $19.77 from each customer for 2026-12",
            "body": (
                "<!-- owner-dues:2026-12 -->\n"
                "Customers: 1.\n"
                "- `customers/acme-widgets/` - $19.77 a month.\n"
            ),
            "state": "closed",
        }
        client = FakeClient([closed])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertEqual(len(client.issues), 1)
        self.assertEqual(client.issues[0]["state"], "closed")
        self.assertIn("already exists; no new issue opened", out)

    def test_no_customers_prints_a_plain_line_and_opens_nothing(self):
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("No customer folders.", out)
        self.assertEqual(client.posts, [])
        self.assertEqual(client.issues, [])

    def test_only_example_customer_opens_nothing(self):
        self.add_customer("EXAMPLE-owner-repo")
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertIn("No customer folders.", out)
        self.assertEqual(client.posts, [])

    def test_missing_mail_body_is_named_in_issue_body(self):
        self.add_customer("acme-widgets", month="2026-12", mail=False)
        self.add_customer("other-repo", month="2026-12", mail=True)
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0][1]["body"]
        self.assertIn(
            "Mail body missing: customers/acme-widgets/reports/2026-12-mail.txt",
            body,
        )
        self.assertNotIn(
            "Mail body missing: customers/other-repo/reports/2026-12-mail.txt",
            body,
        )
        self.assertIn("Write each missing mail body before you send mail.", body)

    def test_present_mail_body_is_not_marked_missing(self):
        self.add_customer("acme-widgets", month="2026-12", mail=True)
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        body = client.posts[0][1]["body"]
        self.assertNotIn("Mail body missing", body)

    def test_summary_issue_that_quotes_dues_marker_does_not_block_dues_issue(self):
        self.add_customer("acme-widgets")
        summary = {
            "number": 103,
            "title": "Money summary for 2026-12",
            "body": (
                "<!-- money-summary:2026-12 -->\n"
                "- `acme-widgets`: report pass; mail body pass; dues issue fail: "
                "Owner dues issue missing: expected an issue with marker "
                "owner-dues:2026-12 and title \"Collect $19.77 from each "
                "customer for 2026-12\". Dues issue state: missing."
            ),
            "state": "open",
        }
        client = FakeClient([summary])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(client.posts[0][1]["assignees"], ["KingVacua"])
        self.assertIn("Opened issue #101 for 2026-12", out)

    def test_marker_for_a_longer_month_is_not_the_same_issue(self):
        self.add_customer("acme-widgets")
        other = {
            "number": 50,
            "title": "Another issue for 2026-120",
            "body": "<!-- owner-dues:2026-120 -->\nOther issue for a longer month.",
            "state": "open",
        }
        client = FakeClient([other])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(
            client.posts[0][1]["title"],
            "Collect $19.77 from each customer for 2026-12",
        )

    def test_compact_date_uses_the_right_month(self):
        self.add_customer("acme-widgets")
        client = FakeClient()
        code, out, err = self.run_main(client, date="20261201")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(
            client.posts[0][1]["title"],
            "Collect $19.77 from each customer for 2026-12",
        )
        self.assertIn("<!-- owner-dues:2026-12 -->", client.posts[0][1]["body"])

    def test_shipped_customer_reports_have_mail_bodies_with_due_line(self):
        import operations_check

        findings = operations_check.check_customer_mail(ROOT)
        self.assertEqual(findings, [])

    def test_workflow_and_docs_name_owner_dues(self):
        workflow_path = os.path.join(ROOT, ".github", "workflows", "owner-dues.yml")
        with open(workflow_path, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("cron: '45 7 1 * *'", workflow)
        self.assertIn("python3 scripts/owner_dues.py", workflow)
        self.assertIn("permissions: {}", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn("issues: write", workflow)
        self.assertIn("timeout-minutes: 10", workflow)
        self.assertIn("concurrency:", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("GH_TOKEN is not set", workflow)
        for rel in ("docs/SERVICE-RUNBOOK.md", "docs/OPERATIONS.md"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn(".github/workflows/owner-dues.yml", text)
            self.assertIn("scripts/owner_dues.py", text)


if __name__ == "__main__":
    unittest.main()
