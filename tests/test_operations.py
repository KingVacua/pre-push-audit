"""Tests for scripts/operations_check.py and docs/OPERATIONS.md."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import customers_watch  # noqa: E402
import operations_check  # noqa: E402

PAGE = """# Operations

- `.github/workflows/ci.yml`
- `scripts/check_all.py`
- `status/health.json`
- `status/ecosystem-report.json`
"""


class OperationsCheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write(".github/workflows/ci.yml", "name: ci\non:\n  push:\n")
        self.write("scripts/check_all.py", "# check\n")
        self.write("status/health.json", "{}\n")
        self.write("status/ecosystem-report.json", "{}\n")
        self.write("docs/OPERATIONS.md", PAGE)
        self.customers = os.path.join(self.root, "customers")
        os.makedirs(self.customers)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as handle:
            return handle.read()

    def run_script(self):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "operations_check.py"), "--root", self.root],
            capture_output=True,
            text=True,
        )

    def test_missing_workflow_fails(self):
        self.write("docs/OPERATIONS.md", PAGE.replace(".github/workflows/ci.yml", ".github/workflows/missing.yml"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("workflow `.github/workflows/missing.yml` does not exist", result.stdout)

    def test_stale_entry_fails(self):
        self.write(
            ".github/workflows/new.yml",
            "name: new\non:\n  schedule:\n    - cron: '0 0 * * *'\n",
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("scheduled workflow `.github/workflows/new.yml` is missing from the list", result.stdout)

    def test_missing_status_file_fails(self):
        os.remove(os.path.join(self.root, "status", "ecosystem-report.json"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("status file `status/ecosystem-report.json` does not exist", result.stdout)

    def test_status_branch_snapshot_is_not_required_on_main(self):
        os.remove(os.path.join(self.root, "status", "health.json"))
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Operations page matches the repository.", result.stdout)

    def test_missing_script_fails(self):
        os.remove(os.path.join(self.root, "scripts", "check_all.py"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("script `scripts/check_all.py` does not exist", result.stdout)

    def add_customers_watch(self):
        self.write(
            ".github/workflows/customers-watch.yml",
            "name: customers watch\n"
            "on:\n"
            "  schedule:\n"
            "    - cron: '13 7 1 * *'\n"
            "  workflow_dispatch:\n"
            "jobs:\n"
            "  watch:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: python3 scripts/customers_watch.py --customers-dir customers\n",
        )
        self.write("scripts/customers_watch.py", "# report\n")
        self.write(
            "docs/SERVICE-RUNBOOK.md",
            "Run `.github/workflows/customers-watch.yml` or `scripts/customers_watch.py`.\n",
        )
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md")
            + "- `.github/workflows/customers-watch.yml` `scripts/customers_watch.py`\n",
        )

    def test_customers_watch_paths_must_be_documented(self):
        self.add_customers_watch()
        clean = self.run_script()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md").replace("`scripts/customers_watch.py`", ""),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required customers-watch path `scripts/customers_watch.py` is missing from the operations page",
            result.stdout,
        )

    def test_customers_watch_workflow_must_call_the_report_script(self):
        self.add_customers_watch()
        self.write(
            ".github/workflows/customers-watch.yml",
            self.read(".github/workflows/customers-watch.yml").replace(
                "scripts/customers_watch.py", "scripts/other.py"
            ),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not call `scripts/customers_watch.py`", result.stdout)

    def test_customers_watch_workflow_path_must_be_documented(self):
        self.add_customers_watch()
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md").replace(
                "`.github/workflows/customers-watch.yml`", ""
            ),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required customers-watch path `.github/workflows/customers-watch.yml` is missing from the operations page",
            result.stdout,
        )

    def test_missing_service_runbook_fails_when_a_required_workflow_exists(self):
        self.add_customers_watch()
        os.remove(os.path.join(self.root, "docs", "SERVICE-RUNBOOK.md"))
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("docs/SERVICE-RUNBOOK.md:1: service runbook is missing", result.stdout)
        self.assertIn(".github/workflows/customers-watch.yml", result.stdout)
        self.assertIn("scripts/customers_watch.py", result.stdout)

    def test_service_runbook_must_name_the_customers_watch_paths(self):
        self.add_customers_watch()
        self.write("docs/SERVICE-RUNBOOK.md", "Monthly reports only.\n")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required customers-watch path `.github/workflows/customers-watch.yml` is missing from the service runbook",
            result.stdout,
        )
        self.assertIn(
            "required customers-watch path `scripts/customers_watch.py` is missing from the service runbook",
            result.stdout,
        )

    def add_money_watchdog(self):
        self.write(
            ".github/workflows/money-watchdog.yml",
            "name: money watchdog\n"
            "on:\n"
            "  schedule:\n"
            "    - cron: '15 12 1 * *'\n"
            "  workflow_dispatch:\n"
            "jobs:\n"
            "  watch:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: python3 scripts/check_money_cycle.py --customers-dir customers\n",
        )
        self.write("scripts/check_money_cycle.py", "# watchdog\n")
        self.write(
            "docs/SERVICE-RUNBOOK.md",
            "Run `.github/workflows/money-watchdog.yml` or `scripts/check_money_cycle.py`.\n",
        )
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md")
            + "- `.github/workflows/money-watchdog.yml` `scripts/check_money_cycle.py`\n",
        )

    def test_money_watchdog_paths_must_be_documented(self):
        self.add_money_watchdog()
        clean = self.run_script()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md").replace("`scripts/check_money_cycle.py`", ""),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required money-watchdog path `scripts/check_money_cycle.py` is missing from the operations page",
            result.stdout,
        )

    def test_money_watchdog_workflow_must_call_the_watchdog_script(self):
        self.add_money_watchdog()
        self.write(
            ".github/workflows/money-watchdog.yml",
            self.read(".github/workflows/money-watchdog.yml").replace(
                "scripts/check_money_cycle.py", "scripts/other.py"
            ),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not call `scripts/check_money_cycle.py`", result.stdout)

    def test_service_runbook_must_name_the_money_watchdog_paths(self):
        self.add_money_watchdog()
        self.write("docs/SERVICE-RUNBOOK.md", "Money watchdog only.\n")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required money-watchdog path `.github/workflows/money-watchdog.yml` is missing from the service runbook",
            result.stdout,
        )
        self.assertIn(
            "required money-watchdog path `scripts/check_money_cycle.py` is missing from the service runbook",
            result.stdout,
        )

    def add_money_summary(self):
        self.write(
            ".github/workflows/money-summary.yml",
            "name: money summary\n"
            "on:\n"
            "  schedule:\n"
            "    - cron: '45 19 1 * *'\n"
            "  workflow_dispatch:\n"
            "jobs:\n"
            "  summary:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: python3 scripts/money_summary.py --customers-dir customers\n",
        )
        self.write("scripts/money_summary.py", "# summary\n")
        self.write(
            "docs/SERVICE-RUNBOOK.md",
            "Run `.github/workflows/money-summary.yml` or `scripts/money_summary.py`.\n",
        )
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md")
            + "- `.github/workflows/money-summary.yml` `scripts/money_summary.py`\n",
        )

    def test_money_summary_paths_must_be_documented(self):
        self.add_money_summary()
        clean = self.run_script()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md").replace("`scripts/money_summary.py`", ""),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required money-summary path `scripts/money_summary.py` is missing from the operations page",
            result.stdout,
        )

    def test_money_summary_workflow_must_call_the_summary_script(self):
        self.add_money_summary()
        self.write(
            ".github/workflows/money-summary.yml",
            self.read(".github/workflows/money-summary.yml").replace(
                "scripts/money_summary.py", "scripts/other.py"
            ),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not call `scripts/money_summary.py`", result.stdout)

    def test_service_runbook_must_name_the_money_summary_paths(self):
        self.add_money_summary()
        self.write("docs/SERVICE-RUNBOOK.md", "Money summary only.\n")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required money-summary path `.github/workflows/money-summary.yml` is missing from the service runbook",
            result.stdout,
        )
        self.assertIn(
            "required money-summary path `scripts/money_summary.py` is missing from the service runbook",
            result.stdout,
        )

    def add_live_breaks(self):
        self.write(
            ".github/workflows/live-breaks.yml",
            "name: live breaks\n"
            "on:\n"
            "  schedule:\n"
            "    - cron: '4,34 * * * *'\n"
            "  workflow_dispatch:\n"
            "jobs:\n"
            "  live-breaks:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: python3 scripts/find_live_breaks.py --repos uptime/repos.txt --dry-run\n",
        )
        self.write("scripts/find_live_breaks.py", "# live breaks\n")
        self.write(
            "docs/SERVICE-RUNBOOK.md",
            "Run `.github/workflows/live-breaks.yml` or `scripts/find_live_breaks.py`.\n",
        )
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md")
            + "- `.github/workflows/live-breaks.yml` `scripts/find_live_breaks.py`\n",
        )

    def test_live_breaks_paths_must_be_documented(self):
        self.add_live_breaks()
        clean = self.run_script()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.write(
            "docs/OPERATIONS.md",
            self.read("docs/OPERATIONS.md").replace("`scripts/find_live_breaks.py`", ""),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required live-breaks path `scripts/find_live_breaks.py` is missing from the operations page",
            result.stdout,
        )

    def test_live_breaks_workflow_must_call_the_script(self):
        self.add_live_breaks()
        self.write(
            ".github/workflows/live-breaks.yml",
            self.read(".github/workflows/live-breaks.yml").replace(
                "scripts/find_live_breaks.py", "scripts/other.py"
            ),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not call `scripts/find_live_breaks.py`", result.stdout)

    def test_service_runbook_must_name_the_live_breaks_paths(self):
        self.add_live_breaks()
        self.write("docs/SERVICE-RUNBOOK.md", "Live breaks only.\n")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "required live-breaks path `.github/workflows/live-breaks.yml` is missing from the service runbook",
            result.stdout,
        )
        self.assertIn(
            "required live-breaks path `scripts/find_live_breaks.py` is missing from the service runbook",
            result.stdout,
        )

    def add_customer_report(self, month, mail_text=None):
        reports = os.path.join(self.customers, "acme-widgets", "reports")
        os.makedirs(reports, exist_ok=True)
        with open(os.path.join(reports, month + ".md"), "w", encoding="utf-8") as handle:
            handle.write("# Monthly report for 2026-12\n")
        if mail_text is not None:
            with open(
                os.path.join(reports, month + "-mail.txt"), "w", encoding="utf-8"
            ) as handle:
                handle.write(mail_text)

    def test_missing_customer_mail_body_fails(self):
        self.add_customer_report("2026-12")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "acme-widgets/reports/2026-12-mail.txt:1: missing mail body",
            result.stdout,
        )
        self.assertIn("K-26", result.stdout)

    def good_mail(self, month="2026-12"):
        return (
            "Status: ready to send. Not sent.\n"
            "Subject: Your monthly report for %s\n\n"
            "Hello,\n\n"
            "Your monthly report for %s is ready. The report is attached.\n\n"
            "%s\n\n"
            "To cancel, reply to this email before the 1st of next month.\n\n"
            "Thank you.\n"
        ) % (month, month, customers_watch.payment_line(month))

    def test_customer_mail_body_with_wrong_due_line_fails(self):
        self.add_customer_report(
            "2026-12",
            self.good_mail().replace(
                "Payment: $19.77 due for 2026-12.",
                "Payment: $0.00 due for 2026-12.",
            ),
        )
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not hold the due line", result.stdout)
        self.assertIn("Payment: $19.77 due for 2026-12.", result.stdout)
        self.assertIn("K-26", result.stdout)

    def test_customer_mail_body_with_due_line_passes(self):
        self.add_customer_report("2026-12", self.good_mail())
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Operations page matches the repository.", result.stdout)

    def test_example_customer_mail_body_is_skipped(self):
        reports = os.path.join(self.customers, "EXAMPLE-owner-repo", "reports")
        os.makedirs(reports)
        with open(os.path.join(reports, "2026-12.md"), "w", encoding="utf-8") as handle:
            handle.write("# Monthly report\n")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_shipped_file_passes(self):
        result = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "operations_check.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Operations page matches the repository.", result.stdout)

    def test_checker_workflow_runs_the_operations_check(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/operations_check.py", workflow)
        self.assertLess(
            workflow.index("python3 scripts/runbook_check.py"),
            workflow.index("python3 scripts/operations_check.py"),
        )


if __name__ == "__main__":
    unittest.main()
