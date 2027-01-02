"""Real-process self-break checks for the money scripts and rehearsals.

Each case runs a real script in a child Python process against a temporary
folder. Bad inputs must exit nonzero with a clear line; good inputs must exit
0. Every case also checks that the script wrote nothing outside the temporary
folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
CUSTOMERS_DIR_NAME = "custom" + "ers"
MONTHLY_PRICE = "$19.77 a month"
PAYMENT_LINKS = (
    "PayPal: https://paypal.me/VacuaInterval/19.77USD\n"
    "Cash App: https://cash.app/$JermontPowell6/19.77"
)
CANCEL_LINE = "To cancel, reply to this email before the 1st of next month."
SKIP_NAMES = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}

DRIVER = r'''
import importlib
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.environ["BREAK_SCRIPTS"])
spec = json.loads(os.environ["BREAK_SPEC"])
module = importlib.import_module(spec["module"])


class FakeIssueClient:
    def __init__(self, issues, next_number):
        self.issues = [dict(item) for item in issues]
        self.calls = []
        self.posts = []
        self.patches = []
        self.comments = []
        self.next_number = next_number

    def _parts(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos" or parts[3] != "issues":
            raise AssertionError("unexpected issue path: %s" % path)
        return parsed, parts

    def get(self, path):
        parsed, _ = self._parts(path)
        self.calls.append(("GET", path))
        query = urllib.parse.parse_qs(parsed.query)
        page = int((query.get("page") or ["1"])[0])
        per_page = int((query.get("per_page") or ["100"])[0])
        start = (page - 1) * per_page
        return [dict(item) for item in self.issues[start:start + per_page]]

    def post(self, path, payload):
        _, parts = self._parts(path)
        self.calls.append(("POST", path))
        self.posts.append((path, payload))
        if len(parts) == 4:
            number = self.next_number
            self.next_number += 1
            issue = {
                "number": number,
                "title": payload.get("title", ""),
                "body": payload.get("body", ""),
                "state": "open",
                "assignees": list(payload.get("assignees") or []),
                "html_url": "https://github.com/KingVacua/pre-push-audit/issues/%d"
                % number,
            }
            self.issues.append(issue)
            return dict(issue)
        if len(parts) == 6 and parts[5] == "comments":
            number = int(parts[4])
            comment = {
                "id": len(self.comments) + 1,
                "issue": number,
                "body": payload.get("body", ""),
            }
            self.comments.append(comment)
            return dict(comment)
        raise AssertionError("unexpected POST path: %s" % path)

    def patch(self, path, payload):
        _, parts = self._parts(path)
        self.calls.append(("PATCH", path))
        self.patches.append((path, payload))
        number = int(parts[4])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return dict(issue)
        raise AssertionError("no issue #%s" % number)


class FakeScanClient:
    def __init__(self, files):
        self.files = files
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        return ([dict(item) for item in self.files], [])


kwargs = {}
if spec.get("client") == "issue":
    kwargs["client"] = FakeIssueClient(
        spec.get("issues", []), spec.get("next_number", 100)
    )
elif spec.get("client") == "scan":
    kwargs["client"] = FakeScanClient(spec.get("files", []))

patch_spec = spec.get("patch")
patcher = None
if patch_spec:
    from unittest import mock

    target = patch_spec["target"]
    mode = patch_spec.get("mode", "return")
    value = patch_spec.get("value")
    if mode == "return":
        patcher = mock.patch(target, return_value=value)
    elif mode == "main_fail":
        patcher = mock.patch(target, return_value=(1, "", value))
    else:
        raise AssertionError("bad patch mode: %s" % mode)
    patcher.start()

try:
    try:
        code = module.main(spec["args"], **kwargs)
    except SystemExit as error:
        code = error.code if isinstance(error.code, int) else 1
finally:
    if patcher is not None:
        patcher.stop()

result = {"code": code}
client = kwargs.get("client")
if isinstance(client, FakeIssueClient):
    result["issues"] = client.issues
    result["posts"] = client.posts
    result["patches"] = client.patches
    result["comments"] = client.comments
if isinstance(client, FakeScanClient):
    result["scan_calls"] = client.calls
with open(os.environ["BREAK_RESULT"], "w", encoding="utf-8") as handle:
    json.dump(result, handle)
sys.exit(code)
'''


def snapshot_tree(path):
    """Return a stable snapshot of every file under one folder."""
    items = {}
    if not os.path.isdir(path):
        return items
    for folder, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_NAMES)
        for name in sorted(files):
            full = os.path.join(folder, name)
            rel = os.path.relpath(full, path).replace(os.sep, "/")
            try:
                with open(full, "rb") as handle:
                    items[rel] = handle.read()
            except OSError:
                items[rel] = b"<unreadable>"
    return items


def folder_line(folder, month):
    return "- `%s/%s/` - %s. Mail body: `%s/%s/reports/%s-mail.txt`" % (
        CUSTOMERS_DIR_NAME,
        folder,
        MONTHLY_PRICE,
        CUSTOMERS_DIR_NAME,
        folder,
        month,
    )


def good_mail(repository, month, price=MONTHLY_PRICE):
    amount = price.split()[0]
    return (
        "Status: ready to send. Not sent.\n"
        "Subject: Your monthly report for %s\n\n"
        "Hello,\n\n"
        "Your monthly report for %s is ready. The report is attached.\n\n"
        "Payment: %s due for %s.\n%s\n\n"
        "To cancel, reply to this email before the 1st of next month.\n\n"
        "Thank you.\n"
    ) % (month, month, amount, month, PAYMENT_LINKS)


def customer_readme(repository, start_month="2026-12", price=MONTHLY_PRICE):
    return (
        "# %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: %s-01\n"
        "- Price: %s\n"
        "- Day 1 findings: 0\n"
        "- Last monthly report: 2026-12-01\n"
        "- Fixed: 0\n"
    ) % (repository, repository, start_month, price)


def due_body(month, customers, count=None, total=None):
    amount = 19.77
    expected_count = len(customers) if count is None else count
    expected_total = amount * len(customers) if total is None else total
    lines = [
        "<!-- owner-dues:%s -->" % month,
        "# Collect $19.77 from each customer for %s" % month,
        "",
        "Amount due: %s per customer." % MONTHLY_PRICE,
        "Customers: %d." % expected_count,
        "Total due: $%.2f for %s." % (expected_total, month),
        "",
        "## Customers",
        "",
    ]
    for folder in customers:
        lines.append(folder_line(folder, month))
    lines.extend(
        [
            "",
            "## What to do",
            "",
            "Send each customer the month's mail body with the payment link.",
            "",
            "Collect the payment by hand. This workflow sends no mail and takes no money.",
            "",
        ]
    )
    return "\n".join(lines)


def due_issue(month, customers, number=50, state="open", count=None, total=None):
    return {
        "number": number,
        "title": "Collect $19.77 from each customer for %s" % month,
        "body": due_body(month, customers, count=count, total=total),
        "state": state,
        "assignees": ["KingVacua"],
    }


def gap_body(month, gaps, title_month=None):
    shown = title_month or month
    lines = [
        "<!-- money-watchdog:%s -->" % month,
        "# Money cycle gap for %s" % shown,
        "",
        "The monthly money cycle for %s has %d %s:"
        % (shown, len(gaps), "gap" if len(gaps) == 1 else "gaps"),
        "",
    ]
    for gap in gaps:
        lines.append("- %s" % gap)
    lines.extend(["", "The watchdog sends no mail and takes no money.", ""])
    return "\n".join(lines)


class MoneyBreakTest(unittest.TestCase):
    def setUp(self):
        self.temp_root = tempfile.mkdtemp(prefix="money-break-")
        self.customers_dir = os.path.join(self.temp_root, CUSTOMERS_DIR_NAME)
        self.work_dir = os.path.join(self.temp_root, "work")
        self.tmp_dir = os.path.join(self.temp_root, "tmp")
        self.home_dir = os.path.join(self.temp_root, "home")
        for path in (self.customers_dir, self.work_dir, self.tmp_dir, self.home_dir):
            os.makedirs(path, exist_ok=True)
        self.repo_before = snapshot_tree(ROOT)
        self.work_before = snapshot_tree(self.work_dir)

    def tearDown(self):
        shutil.rmtree(self.temp_root, ignore_errors=True)

    def write_customer(
        self,
        repository="acme/widgets",
        folder=None,
        price="$19.77 per month",
        readme=None,
        month="2026-12",
        report=True,
        mail=True,
        mail_text=None,
    ):
        folder = folder or repository.replace("/", "-")
        path = os.path.join(self.customers_dir, folder)
        os.makedirs(path, exist_ok=True)
        if readme is None:
            readme = (
                "# %s\n\n"
                "- Repository: https://github.com/%s\n"
                "- Start date: 2026-12-01\n"
                "- Price: %s\n"
                "- Day 1 findings: 0\n"
                "- Last monthly report: %s-01\n"
                "- Fixed: 0\n"
            ) % (repository, repository, price, month)
        with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(readme)
        if report or mail:
            reports = os.path.join(path, "reports")
            os.makedirs(reports, exist_ok=True)
            if report:
                with open(
                    os.path.join(reports, month + ".md"), "w", encoding="utf-8"
                ) as handle:
                    handle.write("# Monthly report for %s - %s\n" % (repository, month))
                with open(
                    os.path.join(reports, month + ".json"), "w", encoding="utf-8"
                ) as handle:
                    handle.write('{"findings": []}\n')
            if mail:
                with open(
                    os.path.join(reports, month + "-mail.txt"),
                    "w",
                    encoding="utf-8",
                ) as handle:
                    handle.write(
                        mail_text
                        if mail_text is not None
                        else good_mail(repository, month)
                    )
        return folder

    def write_report(self, folder, month, text=None):
        reports = os.path.join(self.customers_dir, folder, "reports")
        os.makedirs(reports, exist_ok=True)
        with open(
            os.path.join(reports, month + ".md"), "w", encoding="utf-8"
        ) as handle:
            handle.write(
                text
                if text is not None
                else "# Monthly report for %s - %s\n" % (folder, month)
            )

    def write_ledger(
        self,
        folder,
        month="2026-12",
        data=None,
        name=None,
    ):
        payments = os.path.join(self.customers_dir, folder, "payments")
        os.makedirs(payments, exist_ok=True)
        path = os.path.join(payments, name or (month + ".json"))
        if data is None:
            data = {
                "schema_version": 1,
                "customer": folder,
                "month": month,
                "amount": "19.77",
                "date": month + "-05",
                "note": "payment link ref",
            }
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(data, str):
                handle.write(data)
            else:
                json.dump(data, handle, indent=2)
                handle.write("\n")
        return path

    def write_cancel(self, folder, month="2026-12", data=None):
        path = os.path.join(self.customers_dir, folder, "cancel.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if data is None:
            data = {
                "schema_version": 1,
                "customer": folder,
                "month": month,
                "date": month + "-05",
                "note": "customer asked to stop",
            }
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(data, str):
                handle.write(data)
            else:
                json.dump(data, handle, indent=2)
                handle.write("\n")
        return path

    def cancel_args(self, folder="acme-widgets", **overrides):
        values = {
            "customer": folder,
            "month": "2026-12",
            "date": "2026-12-05",
            "note": "customer asked to stop",
        }
        values.update(overrides)
        args = ["--customers-dir", self.customers_dir]
        for key in ("customer", "month", "date", "note"):
            if values.get(key) is not None:
                args.extend(["--" + key, values[key]])
        if values.get("dry_run"):
            args.append("--dry-run")
        if values.get("undo"):
            args.append("--undo")
        return args

    def run_case(self, module, args, client=None, issues=None, files=None, patch=None):
        driver_path = os.path.join(self.temp_root, "driver.py")
        with open(driver_path, "w", encoding="utf-8") as handle:
            handle.write(DRIVER)
        result_path = os.path.join(self.temp_root, "result.json")
        if os.path.exists(result_path):
            os.remove(result_path)
        spec = {"module": module, "args": args}
        if client == "issue":
            spec["client"] = "issue"
            spec["issues"] = issues or []
        elif client == "scan":
            spec["client"] = "scan"
            spec["files"] = files or []
        if patch:
            spec["patch"] = patch
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["BREAK_SCRIPTS"] = SCRIPTS
        env["BREAK_SPEC"] = json.dumps(spec)
        env["BREAK_RESULT"] = result_path
        env["TMPDIR"] = self.tmp_dir
        env["TEMP"] = self.tmp_dir
        env["TMP"] = self.tmp_dir
        env["HOME"] = self.home_dir
        for key in ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
            env.pop(key, None)
        completed = subprocess.run(
            [sys.executable, driver_path],
            cwd=self.work_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        result = None
        if os.path.isfile(result_path):
            with open(result_path, encoding="utf-8") as handle:
                result = json.load(handle)
        return completed, result

    def assert_no_outside_writes(self):
        self.assertEqual(snapshot_tree(ROOT), self.repo_before)
        self.assertEqual(snapshot_tree(self.work_dir), self.work_before)

    def assert_bad(self, completed, *needles):
        output = (completed.stdout or "") + (completed.stderr or "")
        self.assertNotEqual(completed.returncode, 0, output)
        self.assertNotIn("Traceback (most recent call last)", output)
        for needle in needles:
            self.assertIn(needle.lower(), output.lower())
        self.assert_no_outside_writes()

    def assert_good(self, completed):
        output = (completed.stdout or "") + (completed.stderr or "")
        self.assertEqual(completed.returncode, 0, output)
        self.assert_no_outside_writes()

    # customers_watch

    def test_customers_watch_empty_readme_fails(self):
        self.write_customer(readme="")
        completed, _ = self.run_case(
            "customers_watch",
            ["--customers-dir", self.customers_dir, "--date", "2026-12-01"],
            client="scan",
            files=[],
        )
        self.assert_bad(completed, "acme-widgets", "missing field")

    def test_customers_watch_malformed_readme_fails(self):
        self.write_customer(readme="- Price: $19.77 per month\n")
        completed, _ = self.run_case(
            "customers_watch",
            ["--customers-dir", self.customers_dir, "--date", "2026-12-01"],
            client="scan",
            files=[],
        )
        self.assert_bad(completed, "acme-widgets", "missing field")

    def test_customers_watch_malformed_previous_report_fails(self):
        folder = self.write_customer(report=False, mail=False)
        reports = os.path.join(self.customers_dir, folder, "reports")
        os.makedirs(reports, exist_ok=True)
        with open(os.path.join(reports, "2026-11.json"), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with open(os.path.join(reports, "2026-11.md"), "w", encoding="utf-8") as handle:
            handle.write("")
        completed, _ = self.run_case(
            "customers_watch",
            ["--customers-dir", self.customers_dir, "--date", "2026-12-01"],
            client="scan",
            files=[],
        )
        self.assert_bad(completed, "previous report")

    def test_customers_watch_missing_customers_folder_fails(self):
        missing = os.path.join(self.temp_root, "missing-" + CUSTOMERS_DIR_NAME)
        completed, _ = self.run_case(
            "customers_watch",
            ["--customers-dir", missing, "--date", "2026-12-01"],
            client="scan",
            files=[],
        )
        self.assert_bad(completed, "does not exist")

    def test_customers_watch_missing_reports_folder_is_good(self):
        folder = self.write_customer(report=False, mail=False)
        completed, _ = self.run_case(
            "customers_watch",
            ["--customers-dir", self.customers_dir, "--date", "2026-12-01"],
            client="scan",
            files=[],
        )
        self.assert_good(completed)
        reports = os.path.join(self.customers_dir, folder, "reports")
        self.assertTrue(os.path.isfile(os.path.join(reports, "2026-12.md")))
        self.assertTrue(os.path.isfile(os.path.join(reports, "2026-12.json")))
        self.assertTrue(os.path.isfile(os.path.join(reports, "2026-12-mail.txt")))

    def test_customers_watch_example_folder_is_ignored(self):
        example = os.path.join(self.customers_dir, "EXAMPLE-owner-repo")
        os.makedirs(example, exist_ok=True)
        with open(os.path.join(example, "README.md"), "w", encoding="utf-8") as handle:
            handle.write("")
        completed, _ = self.run_case(
            "customers_watch",
            ["--customers-dir", self.customers_dir, "--date", "2026-12-01"],
            client="scan",
            files=[],
        )
        self.assert_good(completed)
        self.assertFalse(os.path.exists(os.path.join(example, "reports")))

    # owner_dues

    def test_owner_dues_never_bills_own_repo_entry(self):
        outside = self.write_customer("outside/widgets")
        own = self.write_customer("KingVacua/internal-repo")
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_good(completed)
        self.assertEqual(len(result["posts"]), 1)
        body = result["posts"][0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Skipped entries: 1 (demo or own-repo, not billed).", body)
        self.assertIn(outside, body)
        self.assertNotIn(own, body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)

    def test_owner_dues_wrong_price_fails(self):
        self.write_customer(price="$0.00 per month")
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_bad(completed, "price")
        self.assertEqual(result["posts"], [])

    def test_owner_dues_missing_cancel_line_fails(self):
        self.write_customer(
            mail_text=good_mail("acme/widgets", "2026-12").replace(
                CANCEL_LINE, "No cancel line here."
            )
        )
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_bad(completed, "cancel line")
        self.assertEqual(result["posts"], [])

    def test_owner_dues_missing_customer_in_existing_issue_fails(self):
        self.write_customer("acme/widgets")
        self.write_customer("beta/tools")
        issue = due_issue("2026-12", ["acme-widgets"])
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "missing customer", "beta-tools")
        self.assertEqual(result["posts"], [])

    def test_owner_dues_closed_month_marker_opens_no_second_issue(self):
        self.write_customer("acme/widgets")
        issue = due_issue("2026-12", ["acme-widgets"], number=50, state="closed")
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_good(completed)
        self.assertEqual(result["posts"], [])
        self.assertEqual(len(result["issues"]), 1)
        self.assertEqual(result["issues"][0]["state"], "closed")

    def test_owner_dues_same_month_marker_opens_no_second_issue(self):
        self.write_customer("acme/widgets")
        issue = due_issue("2026-12", ["acme-widgets"], number=51, state="open")
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_good(completed)
        self.assertEqual(result["posts"], [])
        self.assertEqual(len(result["issues"]), 1)
        self.assertEqual(result["issues"][0]["number"], 51)
        self.assertEqual(result["issues"][0]["state"], "open")

    def test_owner_dues_missing_mail_body_is_listed(self):
        self.write_customer(mail=False)
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_good(completed)
        self.assertEqual(len(result["posts"]), 1)
        self.assertIn("Mail body missing", result["posts"][0][1]["body"])

    def test_owner_dues_shows_earlier_arrears_and_ignores_later_start(self):
        acme = self.write_customer(
            "acme/widgets",
            readme=customer_readme("acme/widgets", "2026-10"),
        )
        self.write_report(acme, "2026-10")
        self.write_report(acme, "2026-11")
        beta = self.write_customer(
            "beta/tools",
            readme=customer_readme("beta/tools", "2026-12"),
        )
        self.write_report(beta, "2026-11")
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_good(completed)
        self.assertEqual(len(result["posts"]), 1)
        body = result["posts"][0][1]["body"]
        self.assertIn(
            "- `customers/acme-widgets/`: owes for earlier months "
            "2026-10, 2026-11; total owed $39.54.",
            body,
        )
        self.assertIn(
            "Total owed from earlier months by everyone: $39.54.", body
        )
        self.assertIn("not counted as late", body)
        self.assertNotIn("- `customers/beta-tools/`: owes", body)
        self.assertIn("Amount due: $19.77 a month per customer.", body)
        self.assertIn("Total due: $39.54 for 2026-12.", body)

    # check_money_cycle

    def test_check_money_cycle_gap_fails(self):
        self.write_customer(report=False, mail=False)
        issue = due_issue("2026-12", ["acme-widgets"])
        completed, result = self.run_case(
            "check_money_cycle",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "gap")
        self.assertEqual(len(result["posts"]), 1)

    def test_check_money_cycle_gap_body_wrong_month_fails(self):
        self.write_customer(report=False, mail=False)
        issue = due_issue("2026-12", ["acme-widgets"])
        gap = {
            "number": 100,
            "title": "Money cycle gap for 2026-11",
            "body": gap_body("2026-12", ["Report missing or empty."], title_month="2026-11"),
            "state": "open",
            "assignees": ["KingVacua"],
        }
        completed, _ = self.run_case(
            "check_money_cycle",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue, gap],
        )
        self.assert_bad(completed, "wrong month")

    def test_check_money_cycle_clean_month_passes(self):
        self.write_customer("acme/widgets")
        issue = due_issue("2026-12", ["acme-widgets"])
        completed, result = self.run_case(
            "check_money_cycle",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_good(completed)
        self.assertEqual(result["posts"], [])

    # money_summary

    def test_money_summary_wrong_count_fails(self):
        self.write_customer("acme/widgets")
        issue = due_issue("2026-12", ["acme-widgets"], count=99)
        completed, _ = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "count")

    def test_money_summary_wrong_total_fails(self):
        self.write_customer("acme/widgets")
        issue = due_issue("2026-12", ["acme-widgets"], total=0.0)
        completed, _ = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "total")

    def test_money_summary_shows_paid_unpaid_and_arrears_lines(self):
        acme = self.write_customer(
            "acme/widgets",
            readme=customer_readme("acme/widgets", "2026-10"),
        )
        self.write_report(acme, "2026-10")
        self.write_report(acme, "2026-11")
        self.write_ledger(acme, month="2026-12")
        beta = self.write_customer(
            "beta/tools",
            readme=customer_readme("beta/tools", "2026-12"),
        )
        self.write_report(beta, "2026-11")
        issue = due_issue("2026-12", ["acme-widgets", "beta-tools"])
        completed, result = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_good(completed)
        self.assertEqual(len(result["posts"]), 1)
        body = result["posts"][0][1]["body"]
        self.assertIn(
            "- `acme-widgets`: paid for 2026-12 ($19.77 on 2026-12-05).",
            body,
        )
        self.assertIn("- `beta-tools`: unpaid for 2026-12.", body)
        self.assertIn(
            "- `acme-widgets`: owes for earlier months 2026-10, "
            "2026-11; total owed $39.54.",
            body,
        )
        self.assertIn(
            "- `beta-tools`: owes for earlier months none; total owed $0.00.",
            body,
        )
        self.assertIn(
            "Total owed from earlier months by everyone: $39.54.", body
        )
        self.assertIn("not counted as late", body)
        self.assertNotIn("beta-tools`: owes for earlier months 2026-11", body)

    def test_money_summary_wrong_arrears_total_in_dues_issue_fails(self):
        acme = self.write_customer(
            "acme/widgets",
            readme=customer_readme("acme/widgets", "2026-10"),
        )
        self.write_report(acme, "2026-10")
        self.write_report(acme, "2026-11")
        issue = due_issue("2026-12", ["acme-widgets"])
        issue["body"] += (
            "\n## Earlier unpaid months\n\n"
            "- `customers/acme-widgets/`: owes for earlier months "
            "2026-10, 2026-11; total owed $39.54.\n"
            "Total owed from earlier months by everyone: $0.01.\n"
        )
        completed, _ = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "wrong arrears total", "arrears")

    def test_check_money_cycle_wrong_arrears_total_fails(self):
        acme = self.write_customer(
            "acme/widgets",
            readme=customer_readme("acme/widgets", "2026-10"),
        )
        self.write_report(acme, "2026-10")
        self.write_report(acme, "2026-11")
        issue = due_issue("2026-12", ["acme-widgets"])
        issue["body"] += (
            "\n## Earlier unpaid months\n\n"
            "- `customers/acme-widgets/`: owes for earlier months "
            "2026-10, 2026-11; total owed $39.54.\n"
            "Total owed from earlier months by everyone: $0.01.\n"
        )
        completed, _ = self.run_case(
            "check_money_cycle",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "wrong arrears total", "arrears")

    def test_money_summary_clean_month_passes(self):
        self.write_customer("acme/widgets")
        issue = due_issue("2026-12", ["acme-widgets"])
        completed, result = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_good(completed)
        self.assertEqual(len(result["posts"]), 1)

    # payment ledger

    def test_record_payment_wrong_amount_fails(self):
        folder = self.write_customer("acme/widgets")
        completed, _ = self.run_case(
            "record_payment",
            [
                "--customers-dir",
                self.customers_dir,
                "--customer",
                folder,
                "--month",
                "2026-12",
                "--amount",
                "20.00",
                "--date",
                "2026-12-05",
                "--note",
                "payment link ref",
            ],
        )
        self.assert_bad(completed, "amount", "19.77")

    def test_record_payment_duplicate_fails(self):
        folder = self.write_customer("acme/widgets")
        self.write_ledger(folder)
        completed, _ = self.run_case(
            "record_payment",
            [
                "--customers-dir",
                self.customers_dir,
                "--customer",
                folder,
                "--month",
                "2026-12",
                "--amount",
                "19.77",
                "--date",
                "2026-12-05",
                "--note",
                "payment link ref",
            ],
        )
        self.assert_bad(completed, "duplicate", "--replace")

    def test_record_payment_example_folder_fails(self):
        example = os.path.join(self.customers_dir, "EXAMPLE-owner-repo")
        os.makedirs(example, exist_ok=True)
        completed, _ = self.run_case(
            "record_payment",
            [
                "--customers-dir",
                self.customers_dir,
                "--customer",
                "EXAMPLE-owner-repo",
                "--month",
                "2026-12",
                "--amount",
                "19.77",
                "--date",
                "2026-12-05",
                "--note",
                "payment link ref",
            ],
        )
        self.assert_bad(completed, "example-")

    def test_check_money_cycle_corrupt_ledger_fails(self):
        folder = self.write_customer("acme/widgets")
        self.write_ledger(folder, data="{not json")
        issue = due_issue("2026-12", [folder])
        completed, _ = self.run_case(
            "check_money_cycle",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "corrupt", "ledger")

    def test_check_money_cycle_paid_month_missing_summary_fails(self):
        folder = self.write_customer("acme/widgets")
        self.write_ledger(folder)
        issue = due_issue("2026-12", [folder])
        completed, _ = self.run_case(
            "check_money_cycle",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "paid month", "money summary issue")

    def test_money_summary_corrupt_ledger_fails(self):
        folder = self.write_customer("acme/widgets")
        self.write_ledger(folder, data="{not json")
        issue = due_issue("2026-12", [folder])
        completed, _ = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[issue],
        )
        self.assert_bad(completed, "corrupt", "ledger")

    # customer cancellation

    def test_cancel_customer_success_and_undo_are_good(self):
        folder = self.write_customer("acme/widgets")
        completed, _ = self.run_case(
            "cancel_customer",
            self.cancel_args(folder, date="20261205"),
        )
        self.assert_good(completed)
        self.assertIn("acme-widgets", completed.stdout)
        self.assertIn("2026-12", completed.stdout)
        path = os.path.join(self.customers_dir, folder, "cancel.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["customer"], folder)
        self.assertEqual(data["month"], "2026-12")
        self.assertEqual(data["date"], "2026-12-05")
        self.assertEqual(data["note"], "customer asked to stop")
        completed, _ = self.run_case(
            "cancel_customer",
            self.cancel_args(folder, undo=True),
        )
        self.assert_good(completed)
        self.assertIn("Removed", completed.stdout)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.isdir(os.path.join(self.customers_dir, folder)))
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_good(completed)
        self.assertIn(folder, result["posts"][0][1]["body"])

    def test_cancel_customer_refuses_bad_inputs(self):
        self.write_customer("acme/widgets")
        example = os.path.join(self.customers_dir, "EXAMPLE-owner-repo")
        os.makedirs(example, exist_ok=True)
        cases = (
            (
                "unknown customer",
                self.cancel_args("ghost-co"),
                "unknown customer",
            ),
            (
                "example folder",
                self.cancel_args("EXAMPLE-owner-repo"),
                "example-",
            ),
            (
                "bad month",
                self.cancel_args(month="2026-1"),
                "month must be YYYY-MM",
            ),
            (
                "bad date",
                self.cancel_args(date="2026-02-30"),
                "date must be YYYY-MM-DD",
            ),
            (
                "missing field",
                self.cancel_args(date=None),
                "missing required field --date",
            ),
            (
                "before first recorded month",
                self.cancel_args(month="2026-11"),
                "first recorded month",
            ),
        )
        for label, args, needle in cases:
            with self.subTest(case=label):
                completed, _ = self.run_case("cancel_customer", args)
                self.assert_bad(completed, needle)
        self.assertFalse(
            os.path.exists(
                os.path.join(self.customers_dir, "acme-widgets", "cancel.json")
            )
        )
        self.assertFalse(
            os.path.exists(
                os.path.join(
                    self.customers_dir, "EXAMPLE-owner-repo", "cancel.json"
                )
            )
        )

    def test_cancel_customer_refuses_duplicate_without_undo(self):
        folder = self.write_customer("acme/widgets")
        path = self.write_cancel(folder)
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        completed, _ = self.run_case(
            "cancel_customer", self.cancel_args(folder)
        )
        self.assert_bad(completed, "already cancelled", "--undo")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_cancelled_after_paying_is_not_counted(self):
        paid = self.write_customer("acme/widgets")
        other = self.write_customer("beta/tools")
        self.write_ledger(paid, month="2026-12")
        completed, _ = self.run_case(
            "cancel_customer", self.cancel_args(paid)
        )
        self.assert_good(completed)
        completed, result = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[due_issue("2026-12", [other])],
        )
        self.assert_good(completed)
        body = result["posts"][0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertNotIn(paid, body)
        self.assertIn(other, body)
        self.assertIn("Total collected for 2026-12: $0.00.", body)
        self.assertIn("Total still due for 2026-12: $19.77.", body)
        self.assertTrue(
            os.path.isfile(os.path.join(self.customers_dir, paid, "cancel.json"))
        )

    def test_cancelled_while_owing_earlier_month_is_cleared_at_stop(self):
        owing = self.write_customer(
            "acme/widgets", readme=customer_readme("acme/widgets", "2026-10")
        )
        other = self.write_customer("beta/tools")
        self.write_report(owing, "2026-10")
        self.write_report(owing, "2026-11")
        completed, _ = self.run_case(
            "cancel_customer", self.cancel_args(owing)
        )
        self.assert_good(completed)
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-11-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_good(completed)
        earlier_body = result["posts"][0][1]["body"]
        self.assertIn(
            "- `customers/acme-widgets/`: owes for earlier months 2026-10; "
            "total owed $19.77.",
            earlier_body,
        )
        completed, result = self.run_case(
            "money_summary",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--month",
                "2026-12",
            ],
            client="issue",
            issues=[due_issue("2026-12", [other])],
        )
        self.assert_good(completed)
        body = result["posts"][0][1]["body"]
        self.assertNotIn(owing, body)
        self.assertIn(other, body)
        self.assertIn("Total owed from earlier months by everyone: $0.00.", body)

    def test_cancelled_before_current_month_dues_run_is_not_listed(self):
        stopped = self.write_customer("acme/widgets")
        other = self.write_customer("beta/tools")
        completed, _ = self.run_case(
            "cancel_customer", self.cancel_args(stopped)
        )
        self.assert_good(completed)
        completed, result = self.run_case(
            "owner_dues",
            [
                "--customers-dir",
                self.customers_dir,
                "--repo",
                "KingVacua/pre-push-audit",
                "--date",
                "2026-12-01",
            ],
            client="issue",
            issues=[],
        )
        self.assert_good(completed)
        body = result["posts"][0][1]["body"]
        self.assertIn("Customers: 1.", body)
        self.assertIn("Total due: $19.77 for 2026-12.", body)
        self.assertNotIn(stopped, body)
        self.assertIn(other, body)

    def test_bad_cancel_file_is_a_finding(self):
        for label, needle in (("corrupt", "corrupt"), ("misplaced", "misplaced")):
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as temp_dir:
                    old_dir = self.customers_dir
                    self.customers_dir = os.path.join(temp_dir, "customers")
                    os.makedirs(self.customers_dir)
                    try:
                        folder = self.write_customer("acme/widgets")
                        issue = due_issue("2026-12", [folder])
                        if label == "corrupt":
                            self.write_cancel(folder, data="{not json")
                        else:
                            self._write_top_cancel(folder)
                        completed, _ = self.run_case(
                            "check_money_cycle",
                            [
                                "--customers-dir",
                                self.customers_dir,
                                "--repo",
                                "KingVacua/pre-push-audit",
                                "--month",
                                "2026-12",
                            ],
                            client="issue",
                            issues=[issue],
                        )
                        self.assert_bad(completed, "cancel", needle)
                    finally:
                        self.customers_dir = old_dir

    def _write_top_cancel(self, folder):
        path = os.path.join(self.customers_dir, "cancel.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "customer": folder,
                    "month": "2026-12",
                    "date": "2026-12-05",
                    "note": "customer asked to stop",
                },
                handle,
                indent=2,
            )
            handle.write("\n")
        return path

    # rehearsals

    def test_month_rehearsal_broken_step_fails(self):
        completed, _ = self.run_case(
            "month_rehearsal",
            ["--month", "2026-12"],
            patch={
                "target": "month_rehearsal.customers_watch.render_mail",
                "mode": "return",
                "value": "",
            },
        )
        self.assert_bad(completed, "failed at step customers_watch")

    def test_month_rehearsal_wrong_payment_line_fails(self):
        for label, line in (
            ("wrong amount", "Payment: $0.00 due for 2026-12."),
            ("wrong month", "Payment: $19.77 due for 2026-11."),
        ):
            with self.subTest(case=label):
                completed, _ = self.run_case(
                    "month_rehearsal",
                    ["--month", "2026-12"],
                    patch={
                        "target": "month_rehearsal.customers_watch.payment_line",
                        "mode": "return",
                        "value": line,
                    },
                )
                self.assert_bad(
                    completed, "failed at step customers_watch"
                )

    def test_month_rehearsal_good_passes(self):
        completed, _ = self.run_case("month_rehearsal", ["--month", "2026-12"])
        self.assert_good(completed)
        self.assertIn("rehearsal passed for 2026-12", completed.stdout)

    def test_customer_rehearsal_broken_step_fails(self):
        completed, _ = self.run_case(
            "customer_rehearsal",
            ["--month", "2026-12"],
            patch={
                "target": "customer_rehearsal.customer_dispatch.main",
                "mode": "main_fail",
                "value": "forced failure",
            },
        )
        self.assert_bad(completed, "failed at step customer_dispatch")

    def test_customer_rehearsal_good_passes(self):
        completed, _ = self.run_case("customer_rehearsal", ["--month", "2026-12"])
        self.assert_good(completed)
        self.assertIn("customer rehearsal passed for 2026-12", completed.stdout)


if __name__ == "__main__":
    unittest.main()
