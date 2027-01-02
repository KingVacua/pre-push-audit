#!/usr/bin/env python3
"""End-to-end test for the monthly report and owner dues cycle."""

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

import add_customer_from_request as onboarding  # noqa: E402
import customers_watch  # noqa: E402
import owner_dues  # noqa: E402

REPO = "KingVacua/pre-push-audit"
DATE = "2026-12-01"
MONTH = "2026-12"

WORKFLOW = """# State: live
name: ci
on:
  push:
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v4
      - run: echo ok
"""


class ScanClient:
    """Fake scan client that returns one workflow file for the temp customer."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        return self.responses.get(repository, ([], []))


class IssueClient:
    """Fake GitHub API for listing and opening issues."""

    def __init__(self):
        self.issues = []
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


class MonthlyMoneyCycleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    def run_main(self, module, args, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(args, **kwargs)
        return code, out.getvalue(), err.getvalue()

    def test_monthly_money_cycle_end_to_end(self):
        # Add one temp customer with the real onboarding script.
        code, out, err = self.run_main(
            onboarding,
            [
                "--repository",
                "acme/widgets",
                "--customers-dir",
                self.customers,
                "--date",
                DATE,
            ],
        )
        self.assertEqual(code, 0, err)
        folder = os.path.join(self.customers, "acme-widgets")
        self.assertTrue(os.path.isdir(folder))

        # Add an EXAMPLE- folder to prove both scripts skip it.
        code, out, err = self.run_main(
            onboarding,
            [
                "--repository",
                "EXAMPLE-owner/repo",
                "--customers-dir",
                self.customers,
                "--date",
                DATE,
            ],
        )
        self.assertEqual(code, 0, err)
        example = os.path.join(self.customers, "EXAMPLE-owner-repo")
        self.assertTrue(os.path.isdir(example))

        # Run customers_watch with a fake scan client.
        scan = ScanClient(
            {
                "acme/widgets": (
                    [{"path": ".github/workflows/ci.yml", "text": WORKFLOW}],
                    [],
                )
            }
        )
        code, out, err = self.run_main(
            customers_watch,
            ["--customers-dir", self.customers, "--date", DATE],
            client=scan,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(scan.calls, ["acme/widgets"])
        report_path = os.path.join(folder, "reports", MONTH + ".md")
        mail_path = os.path.join(folder, "reports", MONTH + "-mail.txt")
        self.assertTrue(os.path.isfile(report_path))
        self.assertTrue(os.path.isfile(mail_path))
        with open(report_path, encoding="utf-8") as handle:
            report = handle.read()
        with open(mail_path, encoding="utf-8") as handle:
            mail = handle.read()
        self.assertIn("Payment: $19.77 due for 2026-12.", report)
        self.assertTrue(mail.startswith(customers_watch.READY_TO_SEND_LINE + "\n"))
        self.assertIn("Payment: $19.77 due for 2026-12.", mail)
        for text in (report, mail):
            self.assertIn(customers_watch.PAYMENT_LINKS, text)
            for link in (
                "https://paypal.me/VacuaInterval/19.77USD",
                "https://cash.app/$JermontPowell6/19.77",
            ):
                self.assertEqual(text.count(link), 1)
        self.assertIn(customers_watch.CANCEL_LINE, mail)
        self.assertFalse(os.path.exists(os.path.join(example, "reports")))

        # Run owner_dues with a fake GitHub client.
        issues = IssueClient()
        code, out, err = self.run_main(
            owner_dues,
            [
                "--customers-dir",
                self.customers,
                "--repo",
                REPO,
                "--owner",
                "KingVacua",
                "--date",
                DATE,
            ],
            client=issues,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(issues.posts), 1)
        path, payload = issues.posts[0]
        self.assertEqual(path, "/repos/%s/issues" % REPO)
        self.assertEqual(
            payload["title"], "Collect $19.77 from each customer for 2026-12"
        )
        self.assertEqual(payload["assignees"], ["KingVacua"])
        body = payload["body"]
        self.assertIn("acme-widgets", body)
        self.assertNotIn("EXAMPLE-owner-repo", body)
        self.assertIn("Amount due: $19.77 a month per customer.", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)
        self.assertIn("reports/2026-12-mail.txt", body)
        self.assertNotIn("Mail body missing", body)
        self.assertIn("payment link", body)
        self.assertIn("sends no mail and takes no money", body)

        # A second run opens no new issue.
        code, out, err = self.run_main(
            owner_dues,
            [
                "--customers-dir",
                self.customers,
                "--repo",
                REPO,
                "--owner",
                "KingVacua",
                "--date",
                DATE,
            ],
            client=issues,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(issues.posts), 1)
        self.assertIn("already exists; no new issue opened", out)

        # A month with no customers opens nothing.
        empty = os.path.join(self.tmp.name, "empty-customers")
        os.makedirs(empty)
        code, out, err = self.run_main(
            owner_dues,
            [
                "--customers-dir",
                empty,
                "--repo",
                REPO,
                "--owner",
                "KingVacua",
                "--date",
                "2027-01-01",
            ],
            client=issues,
        )
        self.assertEqual(code, 0, err)
        self.assertIn("No customer folders.", out)
        self.assertEqual(len(issues.posts), 1)
        self.assertEqual(len(issues.issues), 1)


if __name__ == "__main__":
    unittest.main()
