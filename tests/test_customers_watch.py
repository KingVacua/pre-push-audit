#!/usr/bin/env python3
"""Tests for scripts/customers_watch.py and the EXAMPLE customer."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_status  # noqa: E402
import customers_watch  # noqa: E402
import money_summary  # noqa: E402
import owner_dues  # noqa: E402
import payment_ledger  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"

MONTH_ONE_CI = """# State: live
name: ci
on:
  push:
  schedule:
    - cron: '9-54/15 * * * *'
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

MONTH_TWO_CI = """# State: live
name: ci
on:
  push:
  schedule:
    - cron: '9-54/15 * * * *'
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

NEW_MEDIUM_WORKFLOW = """# Purpose: Run one extra check.
# State: live
name: extra
on:
  push:
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@%s  # v4.2.2
      - run: echo ok
""" % SHA


class FakeClient:
    """A fake scan client that returns canned workflow files or raises."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        value = self.responses.get(repository, ([], []))
        if isinstance(value, BaseException):
            raise value
        return value


def readme(repository, last="none"):
    return (
        "# Customer: %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: 2026-11-01\n"
        "- Price: $19.77 per month\n"
        "- Day 1 findings: 3 findings (1 High, 1 Medium, 1 Low)\n"
        "- Last monthly report: %s\n\n"
        "## Fixed\n\n"
        % (repository, repository, last)
    )


def snapshot(root):
    """Map every file under root to its bytes."""
    found = {}
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, "rb") as handle:
                found[rel] = handle.read()
    return found


def p31_report_problems(report, mail, data, month):
    """Return the P31 guard failures for one monthly report's outputs."""
    problems = []
    expected_payment = customers_watch.payment_line(month)
    if expected_payment not in report:
        problems.append("missing Payment line")
    for problem in customers_watch.mail_problems(month, mail):
        problems.append("mail body " + problem)
    if not isinstance(data, dict) or data.get("payment_line") != expected_payment:
        problems.append("JSON payment_line mismatch")
    return problems


class CustomersWatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        self.folder = os.path.join(self.customers, "acme-widgets")
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(readme("acme/widgets"))
        self.client = FakeClient(
            {
                "acme/widgets": (
                    [
                        {
                            "path": ".github/workflows/ci.yml",
                            "text": MONTH_ONE_CI,
                        }
                    ],
                    [],
                )
            }
        )

    def run_main(self, date, client=None, customers=None):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customers_watch.main(
                ["--customers-dir", customers or self.customers],
                client=client or self.client,
                date=date,
            )
        return code, out.getvalue(), err.getvalue()

    def test_monthly_report_compares_with_the_previous_report(self):
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("Findings fixed: 0", out)
        self.assertIn("Findings still open: 0", out)
        self.assertIn("Findings new: 3", out)
        november = os.path.join(self.folder, "reports", "2026-11.md")
        self.assertTrue(os.path.isfile(november))
        with open(november, encoding="utf-8") as handle:
            first = handle.read()
        self.assertIn("# Monthly report for acme/widgets - 2026-11", first)
        self.assertIn("## One plain line for the customer", first)
        self.assertIn("Findings fixed: 0", first)
        self.assertIn("Findings still open: 0", first)
        self.assertIn("Findings new: 3", first)
        self.assertIn("Worst finding: High", first)
        self.assertIn("- High: Action is not pinned to a full commit ID", first)

        self.client.responses["acme/widgets"] = (
            [
                {"path": ".github/workflows/ci.yml", "text": MONTH_TWO_CI},
                {"path": ".github/workflows/extra.yml", "text": NEW_MEDIUM_WORKFLOW},
            ],
            [],
        )
        code, out, err = self.run_main("2026-12-01")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("Findings fixed: 1", out)
        self.assertIn("Findings still open: 2", out)
        self.assertIn("Findings new: 1", out)
        december = os.path.join(self.folder, "reports", "2026-12.md")
        data_path = os.path.join(self.folder, "reports", "2026-12.json")
        self.assertTrue(os.path.isfile(december))
        self.assertTrue(os.path.isfile(data_path))
        with open(december, encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("# Monthly report for acme/widgets - 2026-12", report)
        self.assertIn("Previous report: 2026-11", report)
        self.assertIn("## Findings fixed", report)
        self.assertIn("## Findings still open", report)
        self.assertIn("## Findings new", report)
        self.assertIn("Findings fixed: 1", report)
        self.assertIn("Findings still open: 2", report)
        self.assertIn("Findings new: 1", report)
        self.assertIn(
            "Worst finding: Medium — Schedule uses a range with a step in `.github/workflows/ci.yml`, line 6.",
            report,
        )
        fixed_section = report.split("## Findings fixed", 1)[1].split("## Findings still open", 1)[0]
        open_section = report.split("## Findings still open", 1)[1].split("## Findings new", 1)[0]
        new_section = report.split("## Findings new", 1)[1].split("## Worst finding", 1)[0]
        self.assertIn("Action is not pinned to a full commit ID", fixed_section)
        self.assertIn("Schedule uses a range with a step", open_section)
        self.assertIn("Missing Purpose line", open_section)
        self.assertIn("Permission block is missing", new_section)
        self.assertNotIn("Permission block is missing", open_section)
        plain = report.split("## One plain line for the customer", 1)[1].splitlines()[2]
        self.assertIn("acme/widgets for 2026-12", plain)
        self.assertIn("Findings fixed: 1", plain)
        self.assertIn("Findings still open: 2", plain)
        self.assertIn("Findings new: 1", plain)
        self.assertIn("Worst finding: Medium", plain)

        with open(data_path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["month"], "2026-12")
        self.assertEqual(data["previous_month"], "2026-11")
        self.assertEqual(data["summary"]["fixed"], 1)
        self.assertEqual(data["summary"]["still_open"], 2)
        self.assertEqual(data["summary"]["new"], 1)
        self.assertEqual([row["file"] for row in data["new"]], [".github/workflows/extra.yml"])
        with open(os.path.join(self.folder, "README.md"), encoding="utf-8") as handle:
            readme_text = handle.read()
        self.assertIn("- Last monthly report: none", readme_text)

    def test_previous_report_markdown_is_used_when_json_is_missing(self):
        self.assertEqual(self.run_main("2026-11-01")[0], 0)
        os.remove(os.path.join(self.folder, "reports", "2026-11.json"))
        code, out, err = self.run_main("2026-12-01")
        self.assertEqual(code, 0, err)
        self.assertIn("Findings still open: 3", out)
        self.assertIn("Findings fixed: 0", out)
        self.assertIn("Findings new: 0", out)

    def test_example_customer_is_never_scanned_or_changed(self):
        example = os.path.join(self.customers, "EXAMPLE-owner-repo")
        shutil.copytree(os.path.join(ROOT, "customers", "EXAMPLE-owner-repo"), example)
        before = snapshot(example)
        client = FakeClient({})
        code, out, err = self.run_main("2026-12-01", client=client)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(client.calls, ["acme/widgets"])
        self.assertEqual(out.count("acme/widgets"), 1)
        self.assertNotIn("example-owner/example-repo", out)
        self.assertEqual(snapshot(example), before)
        self.assertFalse(os.path.exists(os.path.join(example, "reports")))
        self.assertFalse(os.path.exists(os.path.join(example, "reports", "2026-12-mail.txt")))

    def test_new_report_has_payment_line_and_ready_to_send_mail_body(self):
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(customers_watch.MONTHLY_PRICE, "$19.77 a month")
        reports = os.path.join(self.folder, "reports")
        with open(os.path.join(reports, "2026-11.md"), encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn(
            "Payment: $19.77 due for 2026-11.",
            report.splitlines(),
        )
        self.assertIn(customers_watch.PAYMENT_LINKS, report)
        for link in (
            "https://paypal.me/VacuaInterval/19.77USD",
            "https://cash.app/$JermontPowell6/19.77",
        ):
            self.assertEqual(report.count(link), 1)
        self.assertNotIn("payment link", report.lower())
        self.assertNotIn("card", report.lower())
        mail_path = os.path.join(reports, "2026-11-mail.txt")
        self.assertTrue(os.path.isfile(mail_path))
        with open(mail_path, encoding="utf-8") as handle:
            mail = handle.read()
        self.assertTrue(mail.startswith(customers_watch.READY_TO_SEND_LINE + "\n"))
        self.assertIn("Subject: Your monthly report for 2026-11", mail)
        self.assertIn("The report is attached.", mail)
        self.assertIn("Payment: $19.77 due for 2026-11.", mail)
        self.assertIn(customers_watch.PAYMENT_LINKS, mail)
        for link in (
            "https://paypal.me/VacuaInterval/19.77USD",
            "https://cash.app/$JermontPowell6/19.77",
        ):
            self.assertEqual(mail.count(link), 1)
        self.assertIn(customers_watch.CANCEL_LINE, mail)
        self.assertNotIn("payment link", mail.lower())
        self.assertNotIn("acme/widgets", mail)
        self.assertEqual(customers_watch.mail_problems("2026-11", mail), [])
        with open(os.path.join(reports, "2026-11.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(
            data["payment_line"],
            customers_watch.payment_line("2026-11"),
        )
        self.assertEqual(p31_report_problems(report, mail, data, "2026-11"), [])

    def test_missing_payment_line_and_mail_body_fail_the_report_guard(self):
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        reports = os.path.join(self.folder, "reports")
        with open(os.path.join(reports, "2026-11.md"), encoding="utf-8") as handle:
            report = handle.read()
        with open(os.path.join(reports, "2026-11-mail.txt"), encoding="utf-8") as handle:
            mail = handle.read()
        with open(os.path.join(reports, "2026-11.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        broken_report = "\n".join(
            line for line in report.splitlines() if not line.startswith("Payment:")
        ) + "\n"
        broken_mail = "Hello,\n\nYour monthly report is ready.\n"
        problems = p31_report_problems(
            broken_report, broken_mail, {"payment_line": ""}, "2026-11"
        )
        self.assertIn("missing Payment line", problems)
        self.assertIn("mail body is missing the ready-to-send header", problems)
        self.assertIn(
            "mail body does not hold the due line `Payment: $19.77 due for 2026-11.`",
            problems,
        )
        self.assertIn("JSON payment_line mismatch", problems)

    def test_report_writes_only_under_the_customer_reports_folder(self):
        before = snapshot(self.customers)
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        after = snapshot(self.customers)
        changed = sorted(
            path
            for path in set(before) | set(after)
            if before.get(path) != after.get(path)
        )
        self.assertEqual(
            changed,
            [
                "acme-widgets/reports/2026-11-mail.txt",
                "acme-widgets/reports/2026-11.json",
                "acme-widgets/reports/2026-11.md",
            ],
        )
        self.assertEqual(after["acme-widgets/README.md"], before["acme-widgets/README.md"])

    def test_second_run_gives_the_same_report_text(self):
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        reports = os.path.join(self.folder, "reports")
        with open(os.path.join(reports, "2026-11.md"), encoding="utf-8") as handle:
            first_markdown = handle.read()
        with open(os.path.join(reports, "2026-11.json"), encoding="utf-8") as handle:
            first_json = handle.read()
        with open(os.path.join(reports, "2026-11-mail.txt"), encoding="utf-8") as handle:
            first_mail = handle.read()
        code, second_out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertEqual(second_out, out)
        with open(os.path.join(reports, "2026-11.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), first_markdown)
        with open(os.path.join(reports, "2026-11.json"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), first_json)
        with open(os.path.join(reports, "2026-11-mail.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), first_mail)

    def test_broken_example_customer_does_not_fail_the_run(self):
        os.makedirs(os.path.join(self.customers, "EXAMPLE-broken"))
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertNotIn("EXAMPLE-broken", err)
        self.assertTrue(
            os.path.isfile(os.path.join(self.folder, "reports", "2026-11.md"))
        )

    def test_compact_date_uses_the_right_month(self):
        code, out, err = self.run_main("20261201")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertTrue(
            os.path.isfile(os.path.join(self.folder, "reports", "2026-12.md"))
        )

    def test_missing_customers_folder_fails_loudly(self):
        missing = os.path.join(self.tmp.name, "missing-customers")
        code, out, err = self.run_main("2026-11-01", customers=missing)
        self.assertEqual(code, 1)
        self.assertIn(missing, err)
        self.assertIn("customer folder does not exist", err)
        self.assertFalse(os.path.exists(missing))

    def test_missing_customer_readme_fails_loudly(self):
        os.remove(os.path.join(self.folder, "README.md"))
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 1)
        self.assertIn("acme-widgets", err)
        self.assertIn("missing README.md", err)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "reports")))

    def test_unreadable_customer_readme_fails_loudly(self):
        readme_path = os.path.abspath(os.path.join(self.folder, "README.md"))
        real_open = open

        def deny_readme(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)) and os.path.abspath(os.fspath(file)) == readme_path:
                raise PermissionError(13, "Permission denied", str(file))
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", deny_readme):
            code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 1)
        self.assertIn("acme-widgets", err)
        self.assertIn("cannot read README.md", err)
        self.assertIn("Permission denied", err)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "reports")))

    def test_unreadable_customer_gets_no_report_and_the_run_fails(self):
        client = FakeClient(
            {"acme/widgets": customers_watch.customer_scan.ScanError("GitHub returned HTTP 404")}
        )
        code, out, err = self.run_main("2026-12-01", client=client)
        self.assertEqual(code, 1)
        self.assertIn("No report written for 2026-12", out)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "reports", "2026-12.md")))

    def test_paid_month_report_and_mail_say_paid(self):
        payments = os.path.join(self.folder, "payments")
        os.makedirs(payments)
        data = payment_ledger.record_document(
            "acme-widgets",
            "2026-11",
            payment_ledger.amount_text(),
            "2026-11-02",
            "paid by hand",
        )
        with open(os.path.join(payments, "2026-11.json"), "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        reports = os.path.join(self.folder, "reports")
        with open(os.path.join(reports, "2026-11.md"), encoding="utf-8") as handle:
            report = handle.read()
        with open(os.path.join(reports, "2026-11-mail.txt"), encoding="utf-8") as handle:
            mail = handle.read()
        with open(os.path.join(reports, "2026-11.json"), encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertIn("Payment: paid for 2026-11.", report.splitlines())
        self.assertNotIn("$19.77 due", report)
        self.assertEqual(saved["payment_line"], "Payment: paid for 2026-11.")
        self.assertIn("Payment: paid for 2026-11.", mail)
        self.assertNotIn(customers_watch.PAYMENT_LINKS, mail)
        self.assertEqual(customers_watch.mail_problems("2026-11", mail), [])

    def test_cancelled_month_is_skipped(self):
        with open(os.path.join(self.folder, "cancel.json"), "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "customer": "acme-widgets",
                    "month": "2026-11",
                    "date": "2026-10-20",
                    "note": "customer asked to stop",
                },
                handle,
            )
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertIn("cancelled from 2026-11. No report written for 2026-11", out)
        self.assertFalse(
            os.path.exists(os.path.join(self.folder, "reports", "2026-11.md"))
        )
        self.assertFalse(
            os.path.exists(
                os.path.join(self.folder, "reports", "2026-11-mail.txt")
            )
        )

    def test_report_due_total_matches_money_summary_and_customer_status(self):
        code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        customers = owner_dues.list_customers(self.customers)
        status = customer_status.collect_money_status(self.customers, "2026-11")
        facts = money_summary.collect_facts(
            self.customers, "2026-11", customers, []
        )
        totals = status["totals"]
        self.assertEqual(totals["due_current_month"], "$19.77")
        self.assertEqual(facts["still_due"], "$19.77")
        self.assertEqual(totals["due_current_month"], facts["still_due"])
        self.assertEqual(totals["collected_current_month"], facts["collected"])
        self.assertEqual(facts["customers"][0]["mail"], [])

    def test_mail_body_has_no_internal_terms(self):
        report = {
            "month": "2026-11",
            "payment_line": customers_watch.payment_line("2026-11"),
        }
        mail = customers_watch.render_mail(report)
        for term in (
            "customers/",
            ".github",
            "workflows/",
            "scripts/",
            "GH_TOKEN",
            "KingVacua",
            "pre-push-audit",
            "ghp_",
        ):
            self.assertNotIn(term.lower(), mail.lower())
        self.assertEqual(customers_watch.mail_problems("2026-11", mail), [])
        bad = mail.replace(
            customers_watch.CANCEL_LINE,
            "See customers/acme-widgets/reports/2026-11.md.",
        )
        problems = customers_watch.mail_problems("2026-11", bad)
        self.assertTrue(any("internal term" in item for item in problems))

    def test_send_is_never_attempted(self):
        with mock.patch(
            "subprocess.run", side_effect=AssertionError("subprocess run")
        ), mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("network call")
        ), mock.patch(
            "smtplib.SMTP", side_effect=AssertionError("mail send")
        ):
            code, out, err = self.run_main("2026-11-01")
        self.assertEqual(code, 0, err)
        self.assertTrue(
            os.path.isfile(
                os.path.join(self.folder, "reports", "2026-11-mail.txt")
            )
        )

    def test_workflow_runs_by_hand_and_on_day_one_with_a_standard_cron(self):
        path = os.path.join(ROOT, ".github", "workflows", "customers-watch.yml")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("cron: '13 7 1 * *'", text)
        self.assertIn("python3 scripts/customers_watch.py --customers-dir customers", text)
        self.assertIn("permissions: {}", text)
        self.assertIn("contents: write", text)


if __name__ == "__main__":
    unittest.main()
