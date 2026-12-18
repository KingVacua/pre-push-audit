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
import owner_dues  # noqa: E402

REPO = "KingVacua/pre-push-audit"
MONTH = "2026-12"
DEFAULT_MAIL = object()


def repo_for_folder(folder):
    return folder.replace("-", "/", 1) if "-" in folder else folder


def good_mail(name, month=MONTH):
    repository = repo_for_folder(name)
    return (
        "Hello,\n\n"
        "Your monthly report for %s for %s is ready. Read it in %s.md.\n\n"
        "Amount due for %s: %s.\n\n"
        "The owner will follow up with a payment link.\n\n"
        "Thank you.\n"
    ) % (repository, month, month, month, check_money_cycle.MONTHLY_PRICE)


class FakeClient:
    """Fake GitHub API for listing, opening and commenting on issues."""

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
            "assignees": payload.get("assignees", []),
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


def dues_title(month):
    return "Collect %s from each customer for %s" % (
        check_money_cycle.MONTHLY_PRICE.replace(" a month", ""),
        month,
    )


def due_issue(
    month,
    state="open",
    number=50,
    customers=None,
    title=None,
    assignees=None,
    body=None,
):
    if customers is None:
        customers = ["acme-widgets"]
    if title is None:
        title = dues_title(month)
    if assignees is None:
        assignees = [{"login": "KingVacua"}]
    if body is None:
        lines = [
            "<!-- owner-dues:%s -->" % month,
            "# %s" % title,
            "",
            "Amount due: %s per customer." % check_money_cycle.MONTHLY_PRICE,
            "Customers: %d." % len(customers),
            "Total due: %s for %s."
            % (
                owner_dues.format_amount(
                    owner_dues.monthly_amount() * len(customers)
                ),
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
        body = "\n".join(lines) + "\n"
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": state,
        "assignees": assignees,
        "html_url": "https://github.com/%s/issues/%d" % (REPO, number),
    }


def gap_issue(month, gaps, state="open", number=100):
    return {
        "number": number,
        "title": check_money_cycle.issue_title(month),
        "body": check_money_cycle.render_body(month, gaps),
        "state": state,
        "assignees": ["KingVacua"],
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
            with open(os.path.join(reports, month + ".md"), "w", encoding="utf-8") as handle:
                handle.write(report_text)
        if json_text is not None:
            with open(os.path.join(reports, month + ".json"), "w", encoding="utf-8") as handle:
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

    def test_clean_month_with_no_issue_opens_nothing(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("is complete. No issue opened.", out)

    def test_good_mail_body_passes(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertIn("is complete. No issue opened.", out)

    def test_real_2026_12_mail_body_passes(self):
        self.add_customer(
            "KingVacua-pre-push-audit",
            mail_text=(
                "Hello,\n\n"
                "Your monthly report for KingVacua/pre-push-audit for 2026-12 is ready. "
                "Read it in 2026-12.md.\n\n"
                "Amount due for 2026-12: %s.\n\n"
                "The owner will follow up with a payment link.\n\n"
                "Thank you.\n"
            )
            % check_money_cycle.MONTHLY_PRICE,
        )
        client = FakeClient([due_issue(MONTH, customers=["KingVacua-pre-push-audit"])])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertIn("is complete. No issue opened.", out)

    def test_wrong_month_in_mail_body_fails(self):
        self.add_customer(
            "acme-widgets", mail_text=good_mail("acme-widgets", month="2026-11")
        )
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Mail body missing amount line for 2026-12: "
            "customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )
        self.assertNotIn("Mail body missing customer repo name", body)
        self.assertNotIn("Mail body missing payment-link line", body)

    def test_missing_amount_line_fails(self):
        mail = (
            "Hello,\n\n"
            "Your monthly report for acme/widgets for 2026-12 is ready. "
            "Read it in 2026-12.md.\n\n"
            "The owner will follow up with a payment link.\n\n"
            "Thank you.\n"
        )
        self.add_customer("acme-widgets", mail_text=mail)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Mail body missing amount line for 2026-12: "
            "customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )

    def test_missing_repo_name_fails(self):
        mail = (
            "Hello,\n\n"
            "Your monthly report for 2026-12 is ready. Read it in 2026-12.md.\n\n"
            "Amount due for 2026-12: %s.\n\n"
            "The owner will follow up with a payment link.\n\n"
            "Thank you.\n"
        ) % check_money_cycle.MONTHLY_PRICE
        self.add_customer("acme-widgets", mail_text=mail)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Mail body missing customer repo name acme/widgets: "
            "customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )

    def test_missing_payment_link_line_fails(self):
        mail = (
            "Hello,\n\n"
            "Your monthly report for acme/widgets for 2026-12 is ready. "
            "Read it in 2026-12.md.\n\n"
            "Amount due for 2026-12: %s.\n\n"
            "Thank you.\n"
        ) % check_money_cycle.MONTHLY_PRICE
        self.add_customer("acme-widgets", mail_text=mail)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Mail body missing payment-link line: "
            "customers/acme-widgets/reports/2026-12-mail.txt.",
            body,
        )

    def test_empty_or_missing_report_json_fails(self):
        for json_text in ("", None):
            with self.subTest(json_text=json_text):
                name = "acme-widgets-%s" % (
                    "empty" if json_text == "" else "missing"
                )
                self.add_customer(name, json_text=json_text)
                client = FakeClient([due_issue(MONTH, customers=[name])])
                code, out, err = self.run_main(client)
                self.assertEqual(code, 1, err)
                self.assertEqual(len(client.opened), 1)
                body = client.opened[0]["body"]
                self.assertIn(
                    "Report JSON missing or empty: "
                    "customers/%s/reports/2026-12.json." % name,
                    body,
                )

    def test_clean_month_closes_open_gap_issue_with_comment(self):
        self.add_customer("acme-widgets")
        old_gap = (
            "Mail body missing or empty: "
            "customers/acme-widgets/reports/2026-12-mail.txt."
        )
        client = FakeClient([due_issue(MONTH), gap_issue(MONTH, [old_gap])])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(len(client.comments), 1)
        comment = client.comments[0]["body"]
        self.assertNotIn("\n", comment)
        self.assertIn("now clean", comment)
        self.assertIn(old_gap, comment)
        self.assertEqual(len(client.patches), 1)
        self.assertEqual(client.patches[0][1], {"state": "closed"})
        self.assertEqual(client.issues[1]["state"], "closed")
        self.assertIn("Closed issue #100", out)

    def test_missing_mail_body_opens_one_issue_naming_the_path(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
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
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.opened[0]["assignees"], ["KingVacua"])

    def test_missing_report_is_named(self):
        self.add_customer("acme-widgets", report_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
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
        self.assertEqual(code, 1, err)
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
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn("Owner dues issue missing:", body)
        self.assertIn("owner-dues:2026-12", body)
        self.assertIn("Collect $19.77 from each customer for 2026-12", body)
        self.assertNotIn("Report missing or empty", body)
        self.assertNotIn("Mail body missing or empty", body)

    def test_good_dues_issue_passes(self):
        self.add_customer("acme-widgets")
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertIn("is complete. No issue opened.", out)

    def test_wrong_dues_issue_title_fails(self):
        self.add_customer("acme-widgets")
        client = FakeClient(
            [due_issue(MONTH, title="Collect $19.77 from each customer for 2026-11")]
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn("Owner dues issue has wrong title", body)
        self.assertIn("Collect $19.77 from each customer for 2026-12", body)

    def test_wrong_or_missing_dues_assignee_fails(self):
        for label, assignees in (
            ("wrong", [{"login": "someone-else"}]),
            ("none", []),
        ):
            with self.subTest(label=label):
                name = "acme-widgets-%s" % label
                self.add_customer(name)
                client = FakeClient(
                    [due_issue(MONTH, customers=[name], assignees=assignees)]
                )
                code, out, err = self.run_main(client)
                self.assertEqual(code, 1, err)
                self.assertEqual(len(client.opened), 1)
                body = client.opened[0]["body"]
                self.assertIn(
                    "Owner dues issue is not assigned to KingVacua.", body
                )

    def test_real_customer_missing_from_dues_body_fails(self):
        self.add_customer("acme-widgets")
        self.add_customer("beta-tools")
        client = FakeClient([due_issue(MONTH, customers=["acme-widgets"])])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn(
            "Owner dues issue body is missing customer folder "
            "customers/beta-tools/.",
            body,
        )
        self.assertNotIn("missing customer folder customers/acme-widgets/.", body)

    def test_example_folder_absent_from_dues_body_does_not_fail(self):
        self.add_customer("acme-widgets")
        self.add_customer(
            "EXAMPLE-owner-repo", report_text=None, mail_text=None
        )
        client = FakeClient([due_issue(MONTH, customers=["acme-widgets"])])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertIn("is complete. No issue opened.", out)

    def test_second_run_opens_no_duplicate(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        first_code, first_out, first_err = self.run_main(client)
        self.assertEqual(first_code, 1, first_err)
        self.assertEqual(len(client.opened), 1)
        second_code, second_out, second_err = self.run_main(client)
        self.assertEqual(second_code, 1, second_err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.comments, [])
        self.assertIn("already lists the same gaps; nothing added", second_out)
        self.assertNotEqual(first_out, second_out)

    def test_same_gaps_does_nothing(self):
        self.add_customer("acme-widgets", mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        first_code, first_out, first_err = self.run_main(client)
        self.assertEqual(first_code, 1, first_err)
        self.assertEqual(len(client.opened), 1)
        second_code, second_out, second_err = self.run_main(client)
        self.assertEqual(second_code, 1, second_err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("already lists the same gaps; nothing added", second_out)

    def test_changed_gap_comments_one_line_on_the_existing_issue(self):
        self.add_customer("acme-widgets", report_text=None, mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        with open(
            os.path.join(self.customers, "acme-widgets", "reports", MONTH + ".md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(len(client.comments), 1)
        comment = client.comments[0]["body"]
        self.assertNotIn("\n", comment)
        self.assertIn("changed", comment)
        self.assertIn("acme-widgets/reports/2026-12-mail.txt", comment)
        self.assertNotIn("Report missing or empty", comment)

    def test_changed_gaps_update_body_and_comment(self):
        self.add_customer("acme-widgets", report_text=None, mail_text=None)
        client = FakeClient([due_issue(MONTH)])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        with open(
            os.path.join(self.customers, "acme-widgets", "reports", MONTH + ".md"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("# Monthly report\n")
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        self.assertEqual(len(client.comments), 1)
        comment = client.comments[0]["body"]
        self.assertNotIn("\n", comment)
        self.assertIn("changed", comment)
        self.assertIn("acme-widgets/reports/2026-12-mail.txt", comment)
        self.assertNotIn("Report missing or empty", comment)
        self.assertEqual(len(client.patches), 1)
        new_body = client.patches[0][1]["body"]
        self.assertIn("<!-- money-watchdog:2026-12 -->", new_body)
        self.assertIn(
            "Mail body missing or empty: "
            "customers/acme-widgets/reports/2026-12-mail.txt.",
            new_body,
        )
        self.assertNotIn("Report missing or empty", new_body)
        self.assertEqual(client.issues[-1]["body"], new_body)

    def test_closed_gap_issue_is_not_reopened_or_commented(self):
        self.add_customer("acme-widgets", mail_text=None)
        old_gap = (
            "Mail body missing or empty: "
            "customers/acme-widgets/reports/2026-12-mail.txt."
        )
        client = FakeClient(
            [due_issue(MONTH), gap_issue(MONTH, [old_gap], state="closed")]
        )
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("is closed; nothing done", out)
        with open(
            os.path.join(
                self.customers, "acme-widgets", "reports", MONTH + "-mail.txt"
            ),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(good_mail("acme-widgets"))
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual(client.comments, [])
        self.assertEqual(client.patches, [])
        self.assertIn("is closed; nothing done", out)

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
        self.assertEqual(code, 1, err)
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

    def test_summary_issue_that_quotes_dues_marker_is_not_taken_for_dues_issue(self):
        self.add_customer("acme-widgets", mail_text=None)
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
            "assignees": [],
        }
        client = FakeClient([summary])
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1, err)
        self.assertEqual(len(client.opened), 1)
        body = client.opened[0]["body"]
        self.assertIn("Owner dues issue missing:", body)
        self.assertIn("owner-dues:2026-12", body)
        self.assertNotIn("Owner dues issue has wrong title", body)
        self.assertNotIn("Owner dues issue is not assigned", body)

    def test_marker_does_not_match_a_longer_month(self):
        for body in (
            "<!-- money-watchdog:2026-120 -->",
            "<!-- money-watchdog:2026-12-01 -->",
        ):
            with self.subTest(body=body):
                self.assertIsNone(
                    check_money_cycle.find_marker_issue(
                        [{"body": body}], "money-watchdog:2026-12"
                    )
                )

    def test_workflow_and_docs_name_money_watchdog(self):
        workflow_path = os.path.join(
            ROOT, ".github", "workflows", "money-watchdog.yml"
        )
        with open(workflow_path, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("cron: '15 12 1 * *'", workflow)
        self.assertIn("cron: '15 18 1 * *'", workflow)
        self.assertIn(".json", workflow)
        self.assertIn("payment-link line", workflow)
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
        with open(
            os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8"
        ) as handle:
            operations = handle.read()
        self.assertIn(
            "40 scheduled triggers across 31 scheduled workflow files", operations
        )
        self.assertIn("day 1 at 06:15 and 12:15", operations)
        self.assertIn("report JSON", operations)
        self.assertIn("payment-link line", operations)
        self.assertIn("wrong title", operations)
        self.assertIn("customer list", operations)
        with open(
            os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md"), encoding="utf-8"
        ) as handle:
            runbook = handle.read()
        self.assertIn("12:15 UTC and 18:15 UTC", runbook)
        self.assertIn(".json", runbook)
        self.assertIn("payment-link line", runbook)
        self.assertIn("assigned to KingVacua", runbook)
        self.assertIn("lists every real customer folder", runbook)


if __name__ == "__main__":
    unittest.main()
