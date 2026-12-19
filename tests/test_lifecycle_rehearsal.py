#!/usr/bin/env python3
"""Tests for scripts/lifecycle_rehearsal.py."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import add_customer_from_request  # noqa: E402
import check_money_cycle  # noqa: E402
import customer_cancel  # noqa: E402
import customer_rehearsal  # noqa: E402
import intake_rehearsal  # noqa: E402
import lifecycle_rehearsal  # noqa: E402
import money_summary  # noqa: E402
import new_customer_issue  # noqa: E402
import owner_dues  # noqa: E402
import payment_ledger  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "site_payload", "app_intake.py")
RUNBOOK = os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md")


def snapshot(root, skip_dirs=(".git", "__pycache__", ".pytest_cache")):
    found = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in skip_dirs)
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                with open(path, "rb") as handle:
                    found[rel] = handle.read()
            except OSError:
                found[rel] = b"<unreadable>"
    return found


class LifecycleRehearsalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_main(self, args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = lifecycle_rehearsal.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def copy_repo(self):
        target = os.path.join(self.tmp.name, "repo-copy")
        shutil.copytree(
            ROOT,
            target,
            ignore=shutil.ignore_patterns(
                ".git", "__pycache__", ".pytest_cache"
            ),
        )
        return target

    def run_copy(self, root, args):
        return subprocess.run(
            [sys.executable, os.path.join("scripts", "lifecycle_rehearsal.py")]
            + list(args),
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_pass_path_walks_every_stage_and_checks_artifacts(self):
        before = snapshot(ROOT)
        outcome = lifecycle_rehearsal.rehearse(
            month="2026-12", keep=True
        )
        self.addCleanup(shutil.rmtree, outcome["temp_dir"], True)
        self.assertTrue(outcome["passed"], outcome["message"])
        self.assertEqual(
            outcome["message"],
            "lifecycle rehearsal passed for acme/widgets: "
            "2026-12, 2027-01, 2027-02",
        )
        self.assertTrue(
            intake_rehearsal._is_plain_line(outcome["message"])
        )
        joined = "\n".join(outcome["lines"])
        stages = (
            "site_payload",
            "intake",
            "repeat",
            "monthly_watch",
            "dues_and_summary",
            "payment",
            "month_rollover",
            "cancel",
        )
        for stage in stages:
            prefix = stage + ": pass - "
            self.assertEqual(joined.count(stage + ":"), 1, stage)
            matching = [
                line
                for line in outcome["lines"]
                if line.startswith(prefix)
            ]
            self.assertEqual(len(matching), 1, stage)
            self.assertTrue(
                intake_rehearsal._is_plain_line(matching[0]), matching[0]
            )

        temp_dir = outcome["temp_dir"]
        customers = os.path.join(temp_dir, "customers")
        folder = os.path.join(customers, "acme-widgets")
        self.assertTrue(os.path.isdir(folder))
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "ready to send")
        self.assertTrue(os.path.isfile(os.path.join(folder, "FIRST-REPORT.md")))

        contract = intake_rehearsal._contract("service-request")
        site_keys = intake_rehearsal.load_site_keys(contract, FIXTURE)
        with open(os.path.join(temp_dir, "request.json"), encoding="utf-8") as handle:
            request = json.load(handle)
        self.assertEqual(list(request), list(site_keys))

        with open(
            os.path.join(customers, "index.json"), encoding="utf-8"
        ) as handle:
            index = json.load(handle)
        self.assertEqual(len(index["customers"]), 1)
        self.assertEqual(index["customers"][0]["folder"], "acme-widgets")
        self.assertEqual(index["customers"][0]["state"], "ready to send")

        issues = outcome["issue_client"].issues
        self.assertEqual(len(issues), 6)
        titles = [issue["title"] for issue in issues]
        self.assertIn(new_customer_issue.issue_title("acme/widgets"), titles)
        self.assertIn(owner_dues.issue_title("2026-12"), titles)
        self.assertIn(owner_dues.issue_title("2027-01"), titles)
        self.assertNotIn(owner_dues.issue_title("2027-02"), titles)
        self.assertIn(money_summary.issue_title("2026-12"), titles)
        self.assertIn(money_summary.issue_title("2027-01"), titles)
        self.assertIn(money_summary.issue_title("2027-02"), titles)

        ledger_path = payment_ledger.ledger_path(
            customers, "acme-widgets", "2026-12"
        )
        self.assertTrue(os.path.isfile(ledger_path))
        with open(ledger_path, encoding="utf-8") as handle:
            ledger = json.load(handle)
        self.assertEqual(ledger["customer"], "acme-widgets")
        self.assertEqual(ledger["month"], "2026-12")
        self.assertEqual(ledger["amount"], payment_ledger.amount_text())
        self.assertEqual(ledger["date"], "2026-12-05")

        reports = os.path.join(folder, "reports")
        for month in ("2026-12", "2027-01"):
            for suffix in (".md", ".json", "-mail.txt"):
                self.assertTrue(
                    os.path.isfile(os.path.join(reports, month + suffix)),
                    month + suffix,
                )
        for suffix in (".md", ".json", "-mail.txt"):
            self.assertFalse(
                os.path.exists(os.path.join(reports, "2027-02" + suffix))
            )

        cancel_path = os.path.join(folder, "cancel.json")
        self.assertTrue(os.path.isfile(cancel_path))
        with open(cancel_path, encoding="utf-8") as handle:
            cancel = json.load(handle)
        self.assertEqual(
            cancel,
            customer_cancel.record_document(
                "acme-widgets",
                "2027-02",
                "2027-02-05",
                lifecycle_rehearsal.CANCEL_NOTE,
            ),
        )
        self.assertEqual(snapshot(ROOT), before)

    def test_main_prints_plain_summary_and_cleans_temp_folder(self):
        before = snapshot(ROOT)
        created = []
        real_mkdtemp = tempfile.mkdtemp

        def record_mkdtemp(*args, **kwargs):
            path = real_mkdtemp(*args, **kwargs)
            created.append(path)
            return path

        with mock.patch.object(
            lifecycle_rehearsal.tempfile,
            "mkdtemp",
            side_effect=record_mkdtemp,
        ):
            code, out, err = self.run_main(["--month", "2026-12"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(
            lines[-1],
            "lifecycle rehearsal passed for acme/widgets: "
            "2026-12, 2027-01, 2027-02",
        )
        self.assertNotIn("rehearsal folder:", out)
        lifecycle_dirs = [
            path
            for path in created
            if os.path.basename(path).startswith("lifecycle-rehearsal-")
        ]
        self.assertEqual(len(lifecycle_dirs), 1)
        self.assertFalse(os.path.exists(lifecycle_dirs[0]))
        self.assertEqual(snapshot(ROOT), before)

    def test_bad_month_is_refused_with_plain_line(self):
        code, out, err = self.run_main(["--month", "2026-1"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("YYYY-MM", err)
        self.assertTrue(err.startswith("Error:"), err)

    def test_break_intake_payload_key_fails_lifecycle(self):
        root = self.copy_repo()
        path = os.path.join(root, "scripts", "add_customer_from_request.py")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace(
            'REQUEST_FIELDS = ("email", "repository")',
            'REQUEST_FIELDS = ("repository",)',
        )
        self.assertNotEqual(broken, text)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(broken)
        result = self.run_copy(root, ["--month", "2026-12"])
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("lifecycle rehearsal failed at step site_payload", combined)
        self.assertIn("site payload does not match customer intake", combined)
        self.assertIn("email", combined)
        self.assertNotIn("lifecycle rehearsal passed", combined)

    def test_break_record_payment_not_writing_ledger_fails_lifecycle(self):
        root = self.copy_repo()
        path = os.path.join(root, "scripts", "record_payment.py")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace("        os.replace(temp, path)\n", "        pass\n")
        self.assertNotEqual(broken, text)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(broken)
        result = self.run_copy(root, ["--month", "2026-12"])
        combined = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, combined)
        self.assertIn("lifecycle rehearsal failed at step payment", combined)
        self.assertIn("payment: gap - ", combined)
        self.assertIn("payment ledger file was not written", combined)
        self.assertNotIn("lifecycle rehearsal passed", combined)

    def test_runbook_has_exact_command(self):
        with open(RUNBOOK, encoding="utf-8") as handle:
            runbook = handle.read()
        self.assertIn(
            "python3 scripts/lifecycle_rehearsal.py --month 2026-12", runbook
        )
        self.assertIn("Lifecycle rehearsal", runbook)


if __name__ == "__main__":
    unittest.main()
