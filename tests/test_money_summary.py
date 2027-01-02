#!/usr/bin/env python3
"""Tests for scripts/money_summary.py and the money summary workflow."""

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
import customers_watch  # noqa: E402
import money_summary  # noqa: E402
import owner_dues  # noqa: E402

REPO = "KingVacua/pre-push-audit"
MONTH = "2026-12"
DEFAULT_MAIL = object()


def repo_for_folder(folder):
    return folder.replace("-", "/", 1) if "-" in folder else folder


def good_mail(name, month=MONTH):
    return (
        "Status: ready to send. Not sent.\n"
        "Subject: Your monthly report for %s\n\n"
        "Hello,\n\n"
        "Your monthly report for %s is ready. The report is attached.\n\n"
        "%s\n\n"
        "To cancel, reply to this email before the 1st of next month.\n\n"
        "Thank you.\n"
    ) % (month, month, customers_watch.payment_line(month))


class FakeClient:
    """Fake GitHub API for listing, opening and updating issues."""

    def __init__(self, issues=None, get_response=None):
        self.issues = list(issues or [])
        self.get_response = get_response
        self.get_calls = []
        self.posts = []
        self.patches = []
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
            "html_url": "https://github.com/%s/issues/%d"
            % (REPO, 100 + len(self.opened)),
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


def due_issue(month, customers=None, state="open", number=50):
    if customers is None:
        customers = ["acme-widgets"]
    title = owner_dues.issue_title(month)
    lines = [
        "<!-- owner-dues:%s -->" % month,
        "# %s" % title,
        "",
        "Amount due: %s per customer." % check_money_cycle.MONTHLY_PRICE,
        "Customers: %d." % len(customers),
        "Total due: %s for %s."
        % (
            owner_dues.format_amount(owner_dues.monthly_amount() * len(customers)),
            month,
        ),
        "",
        "## Customers",
        "",
    ]
    for folder in customers:
        lines.append(
            "- `customers/%s/` - %s."
            % (folder, check_money_cycle.MONTHLY_PRICE)
        )
    return {
        "number": number,
        "title": title,
        "body": "\n".join(lines) + "\n",
        "state": state,
        "assignees": [{"login": "KingVacua"}],
        "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
    }


class MoneySummaryTest(unittest.TestCase):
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
        mail_text=DEFAULT_MAIL,
        json_text="{\"ok\": true}\n",
    ):
        folder = os.path.join(self.customers, name)
        os.makedirs(folder)
        reports = os.path.join(folder, "reports")
        os.makedirs(reports)
        if mail_text is DEFAULT_MAIL:
            mail_text = good_mail(name, month)
        if report_text is not None:
            with open(
                os.path.join(reports, month + ".md"), "w", encoding="utf-8"
            ) as handle:
                handle.write(report_text)
        if json_text is not None:
            with open(
                os.path.join(reports, month + ".json"), "w", encoding="utf-8"
            ) as handle:
                handle.write(json_text)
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
            code = money_summary.main(args, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_clean_month_writes_summary_with_count_total_and_each_customer_pass(self):
        self.add_customer("acme-widgets")
        self.add_customer("beta-tools")
        client = FakeClient(
            [due_issue(MONTH, customers=["acme-widgets", "beta-tools"])]
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(len(client.opened), 1)
        payload = client.opened[0]
        self.assertEqual(payload["title"], "Money summary for 2026-12")
        body = payload["body"]
        self.assertIn("<!-- money-summary:2026-12 -->", body)
        self.assertIn("Customers: 2.", body)
        self.assertIn("Price: $19.77 a month.", body)
        self.assertIn("Total due for 2026-12: $39.54.", body)
        self.assertIn(
            "`acme-widgets`: report pass; mail body pass; dues issue pass. "
            "Dues issue state: open.",
            body,
        )
        self.assertIn(
            "`beta-tools`: report pass; mail body pass; dues issue pass. "
            "Dues issue state: open.",
            body,
        )
        self.assertIn("sends no mail and takes no money", body)

    def test_missing_mail_body_names_that_gap(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "`acme-widgets`: report pass; mail body fail: "
            "Mail body missing or empty: "
            "customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )
        self.assertIn("dues issue pass. Dues issue state: open.", body)

    def test_second_run_does_not_duplicate_issue(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.patches, [])
        self.assertEqual(client.comments, [])
        self.assertIn("already has the same summary; nothing done", out)

    def test_changed_facts_update_body(self):
        self.add_customer("acme-widgets", report_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        first_body = client.opened[0]["body"]
        self.assertIn(
            "report fail: Report missing or empty: "
            "customers/acme-widgets/reports/2026-12.md.",
            first_body,
        )
        with open(
            os.path.join(
                self.customers, "acme-widgets", "reports", MONTH + ".md"
            ),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(client.comments, [])
        new_body = client.patches[0][1]["body"]
        self.assertIn("report pass; mail body pass; dues issue pass", new_body)
        self.assertNotIn("Report missing or empty", new_body)
        self.assertIn("Updated issue #100 for 2026-12", out)

    def test_unchanged_facts_do_nothing(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.patches, [])
        self.assertEqual(client.comments, [])
        self.assertIn("nothing done", out)

    def test_example_folder_is_skipped(self):
        self.add_customer("acme-widgets")
        self.add_customer(
            "EXAMPLE-owner-repo", report_text=None, mail_text=None
        )
        client = FakeClient([due_issue(MONTH, customers=["acme-widgets"])])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("`acme-widgets`", body)
        self.assertNotIn("EXAMPLE-owner-repo", body)

    def test_only_example_folder_opens_nothing(self):
        self.add_customer(
            "EXAMPLE-owner-repo", report_text=None, mail_text=None
        )
        client = FakeClient()
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.posts, [])
        self.assertIn("No customer folders. No issue opened.", out)

    def test_dry_run_writes_nothing(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client, extra=["--dry-run"])
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posts, [])
        self.assertEqual(client.opened, [])
        self.assertEqual(client.patches, [])
        self.assertEqual(client.comments, [])
        self.assertIn("Dry run: would open issue", out)
        self.assertIn("Money summary for 2026-12", out)

        client2 = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client2)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client2.opened), 1)
        with open(
            os.path.join(
                self.customers, "acme-widgets", "reports", MONTH + "-mail.txt"
            ),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("")
        code, out, err = self.run_main(client2, extra=["--dry-run"])
        self.assertEqual(code, 1, err)
        self.assertEqual(client2.patches, [])
        self.assertIn("Dry run: would update issue #100", out)

    def test_bad_api_response_exits_nonzero_with_a_plain_line(self):
        self.add_customer("acme-widgets")
        client = FakeClient(get_response={"message": "bad response"})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1)
        self.assertIn("money summary:", err)
        self.assertIn("not a list", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(client.posts, [])

    def test_summary_marker_does_not_match_a_longer_month(self):
        self.assertIsNone(
            check_money_cycle.find_marker_issue(
                [{"body": "<!-- money-summary:2026-120 -->"}],
                money_summary.issue_marker(MONTH),
            )
        )

    def test_workflow_and_docs_name_money_summary(self):
        workflow_path = os.path.join(
            ROOT, ".github", "workflows", "money-summary.yml"
        )
        with open(workflow_path, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("cron: '45 19 1 * *'", workflow)
        self.assertIn("--month", workflow)
        self.assertIn("--dry-run", workflow)
        self.assertIn("python3 scripts/money_summary.py", workflow)
        self.assertIn("group: money-summary", workflow)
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
            self.assertIn(".github/workflows/money-summary.yml", text)
            self.assertIn("scripts/money_summary.py", text)
        with open(
            os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8"
        ) as handle:
            operations = handle.read()
        self.assertIn(
            "73 scheduled triggers across 64 scheduled workflow files", operations
        )
        self.assertIn("money-summary", operations)


if __name__ == "__main__":
    unittest.main()
