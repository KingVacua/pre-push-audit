#!/usr/bin/env python3
"""Tests for scripts/check_money_cycle.py and the money watchdog workflow."""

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

import check_money_cycle  # noqa: E402

REPO = "KingVacua/pre-push-audit"
MONTH = "2026-12"


class FakeClient:
    """Fake GitHub API for listing, opening and commenting on issues."""

    def __init__(self, issues=None, get_response=None):
        self.issues = list(issues or [])
        self.get_response = get_response
        self.get_calls = []
        self.posts = []
        self.opened = []
        self.comments = []

    def get(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected GET path: %s" % path)
        self.get_calls.append(path)
        if self.get_response is not None:
            return self.get_response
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
        issue = {
            "number": 100 + len(self.opened),
            "title": payload["title"],
            "body": payload["body"],
            "state": "open",
            "assignees": payload.get("assignees", []),
            "html_url": "https://github.com/%s/issues/%d"
            % (REPO, 100 + len(self.opened)),
        }
        self.opened.append(payload)
        self.issues.append(issue)
        return issue


def due_issue(month, state="open", number=50):
    return {
        "number": number,
        "title": "Collect $19.77 from each customer for %s" % month,
        "body": "<!-- owner-dues:%s -->\n# Collect $19.77 from each customer for %s\n"
        % (month, month),
        "state": state,
        "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
    }


class MoneyCycleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    def add_customer(
        self,
        name,
        month=MONTH,
        report_text="# Monthly report\n",
        mail_text="Amount due for %s: $19.77 a month.\n" % MONTH,
    ):
        folder = os.path.join(self.customers, name)
        os.makedirs(folder)
        reports = os.path.join(folder, "reports")
        os.makedirs(reports)
        if report_text is not None:
            with open(os.path.join(reports, month + ".md"), "w", encoding="utf-8") as handle:
                handle.write(report_text)
        if mail_text is not None:
            with open(
                os.path.join(reports, month + "-mail.txt"), "w", encoding="utf-8"
            ) as handle:
                handle.write(mail_text)
        return folder

    def run_main(self, client, extra=None, month=MONTH):
        args = [
            "--customers-dir",
            self.customers,
            "--repo",
            REPO,
            "--month",
            month,
        ]
        if extra:
            args.extend(extra)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_money_cycle.main(args, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_clean_month_opens_nothing_for_open_or_closed_dues_issue(self):
        self.add_customer("acme-widgets")
        for state in ("open", "closed"):
            with self.subTest(state=state):
                client = FakeClient([due_issue(MONTH, state=state)])
                code, out, err = self.run_main(client)
                self.assertEqual(code, 0, err)
                self.assertEqual(err, "")
                self.assertEqual(client.opened, [])
                self.assertEqual(client.comments, [])
                self.assertIn("is complete. No issue opened.", out)

    def test_missing_mail_body_opens_one_issue_naming_the_path(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        payload = client.opened[0]
        self.assertEqual(payload["title"], "Money cycle gap for 2026-12")
        body = payload["body"]
        self.assertIn("<!-- money-watchdog:2026-12 -->", body)
        self.assertIn(
            "Mail body missing or empty: customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )
        self.assertNotIn("Report missing or empty", body)
        self.assertNotIn("Owner dues issue missing", body)
        self.assertIn("sends no mail and takes no money", body)

    def test_gap_issue_is_assigned_to_kingvacua(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.opened[0]["assignees"], ["KingVacua"])

    def test_missing_report_is_named(self):
        self.add_customer("acme-widgets", report_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Report missing or empty: customers/acme-widgets/reports/2026-12.md.",
            body,
        )
        self.assertNotIn("Mail body missing or empty", body)
        self.assertNotIn("Owner dues issue missing", body)

    def test_empty_report_and_mail_are_gaps(self):
        self.add_customer("acme-widgets", report_text="", mail_text="")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Report missing or empty: customers/acme-widgets/reports/2026-12.md.",
            body,
        )
        self.assertIn(
            "Mail body missing or empty: customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )

    def test_missing_dues_issue_is_named(self):
        self.add_customer("acme-widgets")
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn("Owner dues issue missing:", body)
        self.assertIn("owner-dues:2026-12", body)
        self.assertIn("Collect $19.77 from each customer for 2026-12", body)
        self.assertNotIn("Report missing or empty", body)
        self.assertNotIn("Mail body missing or empty", body)

    def test_second_run_opens_no_duplicate(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        first_code, first_out, first_err = self.run_main(client)
        self.assertEqual(first_code, 0, first_err)
        self.assertEqual(len(client.opened), 1)
        second_code, second_out, second_err = self.run_main(client)
        self.assertEqual(second_code, 0, second_err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.comments, [])
        self.assertIn("already lists the same gaps; nothing added", second_out)
        self.assertNotEqual(first_out, second_out)

    def test_changed_gap_comments_one_line_on_the_existing_issue(self):
        self.add_customer("acme-widgets", report_text=None, mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        with open(
            os.path.join(self.customers, "acme-widgets", "reports", MONTH + ".md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(len(client.comments), 1)
        comment = client.comments[0]["body"]
        self.assertNotIn("\n", comment)
        self.assertIn("changed", comment)
        self.assertIn("acme-widgets/reports/2026-12-mail.txt", comment)
        self.assertNotIn("Report missing or empty", comment)

    def test_example_folder_is_skipped(self):
        self.add_customer(
            "EXAMPLE-owner-repo", report_text=None, mail_text=None
        )
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertIn("No customer folders.", out)
        self.add_customer("acme-widgets")
        client.issues.append(due_issue(MONTH))
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertIn("is complete. No issue opened.", out)

    def test_dry_run_writes_nothing(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client, extra=["--dry-run"])
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertIn("Dry run: would open issue", out)
        self.assertIn("Money cycle gap for 2026-12", out)

    def test_bad_api_response_exits_nonzero_with_a_plain_line(self):
        self.add_customer("acme-widgets")
        client = FakeClient(get_response={"message": "bad response"})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1)
        self.assertIn("money cycle:", err)
        self.assertIn("not a list", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(client.posts, [])

    def test_workflow_and_docs_name_money_watchdog(self):
        workflow_path = os.path.join(
            ROOT, ".github", "workflows", "money-watchdog.yml"
        )
        with open(workflow_path, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("cron: '15 12 1 * *'", workflow)
        self.assertIn("python3 scripts/check_money_cycle.py", workflow)
        self.assertIn("--owner KingVacua", workflow)
        self.assertIn("group: money-watchdog", workflow)
        self.assertIn("permissions: {}", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn("issues: write", workflow)
        self.assertIn("timeout-minutes: 10", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("GH_TOKEN is not set", workflow)
        for rel in ("docs/SERVICE-RUNBOOK.md", "docs/OPERATIONS.md"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn(".github/workflows/money-watchdog.yml", text)
            self.assertIn("scripts/check_money_cycle.py", text)


if __name__ == "__main__":
    unittest.main()
