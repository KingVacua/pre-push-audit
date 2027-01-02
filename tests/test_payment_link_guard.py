"""Tests for rule P125: payment links must come from one constant (K-213)."""

import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_payment_link_guard as guard  # noqa: E402
import knowledge_check  # noqa: E402

REPO = "KingVacua/example"


def write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def clean_text():
    return (
        "PAYMENT_LINKS = (\n"
        "    %r\n"
        ")\n" % guard.EXPECTED_PAYMENT_LINKS
    )


def make_clean_fixture(root):
    write(root, "scripts/customers_watch.py", clean_text())
    write(
        root,
        "scripts/owner_dues.py",
        "from customers_watch import PAYMENT_LINKS\n\n"
        "def body():\n"
        "    return 'Amount due: $19.77 a month.\\n' + PAYMENT_LINKS\n",
    )


def old_address():
    return "paypal.me/" + "Jermont" + "powell"


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class PaymentLinkGuardP125Test(unittest.TestCase):
    def assert_finding(self, findings, rel, needle):
        matching = [
            item
            for item in findings
            if item[2] == "P125"
            and "K-213" in item[3]
            and item[0] == REPO + "/" + rel
            and item[1] >= 1
            and needle.lower() in item[3].lower()
        ]
        self.assertTrue(matching, "\n".join(item[3] for item in findings))
        for _label, _line, rule, message in findings:
            self.assertEqual(rule, "P125")
            self.assertIn("K-213", message)

    def test_clean_fixture_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            self.assertEqual(guard.check_findings(tmp, REPO), [])

    def test_hand_written_paypal_link_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            write(
                tmp,
                "scripts/report_text.py",
                "BODY = 'PayPal: %s'\n" % guard.PAYPAL_URL,
            )
            findings = guard.check_findings(tmp, REPO)
            self.assert_finding(findings, "scripts/report_text.py", "PayPal link by hand")

    def test_hand_written_cashapp_link_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            write(
                tmp,
                "templates/report.txt",
                "Cash App: %s\n" % guard.CASHAPP_URL,
            )
            findings = guard.check_findings(tmp, REPO)
            self.assert_finding(findings, "templates/report.txt", "Cash App link by hand")

    def test_dead_address_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            write(
                tmp,
                "reports/old-payment.md",
                "Old link: https://%s\n" % old_address(),
            )
            findings = guard.check_findings(tmp, REPO)
            self.assert_finding(findings, "reports/old-payment.md", "dead old PayPal address")

    def test_paypal_handle_in_template_text_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            write(
                tmp,
                "templates/payment.md",
                "PayPal handle: %s\n" % guard.PAYPAL_HANDLE,
            )
            findings = guard.check_findings(tmp, REPO)
            self.assert_finding(
                findings,
                "templates/payment.md",
                "hardcodes the PayPal handle in template or report text",
            )

    def test_missing_or_changed_constant_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "scripts/customers_watch.py", "OTHER = 'x'\n")
            findings = guard.check_findings(tmp, REPO)
            self.assert_finding(findings, "scripts/customers_watch.py", "PAYMENT_LINKS")

        with tempfile.TemporaryDirectory() as tmp:
            write(
                tmp,
                "scripts/customers_watch.py",
                "PAYMENT_LINKS = 'PayPal: https://paypal.me/Wrong/19.77USD'\n",
            )
            findings = guard.check_findings(tmp, REPO)
            self.assert_finding(
                findings, "scripts/customers_watch.py", "does not hold the exact"
            )

    def test_repo_without_payment_watch_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "README.md", "No customer money scripts here.\n")
            self.assertEqual(guard.check_findings(tmp, REPO), [])

    def test_this_repo_has_zero_findings(self):
        findings = guard.check_findings(ROOT, "KingVacua/pre-push-audit")
        self.assertEqual(findings, [], "\n".join(item[3] for item in findings))

    def test_cli_reports_file_line_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            write(
                tmp,
                "scripts/owner_dues.py",
                "from customers_watch import PAYMENT_LINKS\n"
                "BODY = 'PayPal: %s'\n" % guard.PAYPAL_URL,
            )
            bad = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "scripts", "check_payment_link_guard.py"),
                    tmp,
                    "--repo-name",
                    REPO,
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
            lines = bad.stdout.strip().splitlines()
            self.assertIn("P125", lines[0])
            self.assertIn("K-213", lines[0])
            self.assertIn("scripts/owner_dues.py:", lines[0])
            self.assertTrue(lines[-1].endswith(" findings"), lines[-1])
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            good = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "scripts", "check_payment_link_guard.py"),
                    tmp,
                    "--repo-name",
                    REPO,
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
            self.assertEqual(good.stdout.strip(), "0 findings")

    def test_unreadable_file_fails_loud(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can read a mode 000 file")
        with tempfile.TemporaryDirectory() as tmp:
            make_clean_fixture(tmp)
            locked = write(tmp, "reports/unreadable.txt", "PayPal text\n")
            os.chmod(locked, 0)
            try:
                with self.assertRaises(OSError):
                    guard.check_findings(tmp, REPO)
                result = subprocess.run(
                    [
                        sys.executable,
                        os.path.join(ROOT, "scripts", "check_payment_link_guard.py"),
                        tmp,
                        "--repo-name",
                        REPO,
                    ],
                    text=True,
                    capture_output=True,
                    check=False,
                )
            finally:
                os.chmod(locked, stat.S_IRUSR | stat.S_IWUSR)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("P125", result.stdout)
            self.assertIn("K-213", result.stdout)
            self.assertIn("check itself failed", result.stdout)
            self.assertIn("1 findings", result.stdout)

    def test_break_hand_written_link_in_real_owner_dues_fails(self):
        watch = read(os.path.join(ROOT, "scripts", "customers_watch.py"))
        dues = read(os.path.join(ROOT, "scripts", "owner_dues.py"))
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "scripts/customers_watch.py", watch)
            dues_path = write(tmp, "scripts/owner_dues.py", dues)
            self.assertEqual(guard.check_findings(tmp, REPO), [])
            broke = dues + "\nEXTRA = 'PayPal: %s'\n" % guard.PAYPAL_URL
            write(tmp, "scripts/owner_dues.py", broke)
            findings = guard.check_findings(tmp, REPO)
            expected_line = broke.splitlines().index("EXTRA = 'PayPal: %s'" % guard.PAYPAL_URL) + 1
            matching = [
                item
                for item in findings
                if item[2] == "P125"
                and item[0] == REPO + "/scripts/owner_dues.py"
                and item[1] == expected_line
                and "PayPal link by hand" in item[3]
            ]
            self.assertTrue(matching, "\n".join(item[3] for item in findings))
            self.assertNotEqual(dues_path, "")

    def test_wired_into_check_all_knowledge_workflow_readme_and_docs(self):
        self.assertIn(
            ("P125", "check_payment_link_guard.py"), check_all.RULE_SCRIPTS
        )
        self.assertEqual(
            knowledge_check.RULE_SCRIPT_DEFAULTS.get(125),
            "check_payment_link_guard",
        )
        readme = read(os.path.join(ROOT, "README.md"))
        self.assertIn("| P125 |", readme)
        self.assertIn("scripts/check_payment_link_guard.py", readme)
        audit = read(os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml"))
        self.assertIn("scripts/check_payment_link_guard.py", audit)
        runbook = read(os.path.join(ROOT, "docs", "RUNBOOK.md"))
        self.assertIn("### K-213 - ", runbook)
        self.assertIn("check_payment_link_guard.py", runbook)
        breaks = read(os.path.join(ROOT, "reports", "guard-breaks-2026-12-17.md"))
        self.assertIn("| P125 |", breaks)
        causes = read(os.path.join(ROOT, "plans", "knowledge", "ci-causes.md"))
        self.assertIn("Guard: P125", causes)
        self.assertIn("(K-213)", causes)


if __name__ == "__main__":
    unittest.main()
