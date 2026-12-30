"""Tests for scripts/permissions_audit.py (no network)."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import permissions_audit as pa  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "permissions_audit")
REPO = "KingVacua/Fixture"
NAMES = (
    "clean",
    "no_block",
    "write_all",
    "unused_write",
    "widened_job",
    "untrusted_checkout",
)


def fixture_root(name):
    return os.path.join(FIXTURES, name)


def only_record(name):
    records = pa.scan_local(REPO, fixture_root(name))
    return records[0]


def kinds(record):
    return [finding["kind"] for finding in record["findings"]]


class PermissionsAuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def make_contract(self, names):
        clones = os.path.join(self.temp.name, "clones")
        workflows = os.path.join(clones, "Fixture", ".github", "workflows")
        os.makedirs(workflows, exist_ok=True)
        for name in names:
            source = os.path.join(fixture_root(name), ".github", "workflows")
            for file_name in sorted(os.listdir(source)):
                shutil.copyfile(
                    os.path.join(source, file_name),
                    os.path.join(workflows, "%s.yml" % name),
                )
        contract = os.path.join(self.temp.name, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {REPO: {"role": "app"}}}, handle)
        return contract, clones

    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pa.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_clean_workflow_has_no_findings_and_records_permissions(self):
        record = only_record("clean")
        self.assertEqual(record["name"], "Clean permission workflow")
        self.assertTrue(record["permissions_present"])
        self.assertEqual(record["permissions"], "{}")
        self.assertEqual(
            record["job_permissions"],
            [{"job": "test", "permissions": "contents: read"}],
        )
        self.assertEqual(record["findings"], [])

    def test_no_block_fixture(self):
        record = only_record("no_block")
        self.assertFalse(record["permissions_present"])
        self.assertIsNone(record["permissions"])
        self.assertEqual(kinds(record), ["no block"])

    def test_write_all_fixture(self):
        record = only_record("write_all")
        self.assertTrue(record["permissions_present"])
        self.assertEqual(record["permissions"], "write-all")
        self.assertEqual(kinds(record), ["write-all"])

    def test_unused_write_fixture(self):
        record = only_record("unused_write")
        self.assertEqual(record["permissions"], "issues: write")
        self.assertEqual(kinds(record), ["unused write"])
        self.assertEqual(record["findings"][0]["scope"], "issues")

    def test_widened_job_fixture(self):
        record = only_record("widened_job")
        self.assertEqual(record["permissions"], "contents: read")
        self.assertEqual(
            record["job_permissions"],
            [{"job": "push", "permissions": "contents: write"}],
        )
        self.assertEqual(kinds(record), ["widened job"])
        self.assertEqual(record["findings"][0]["job"], "push")
        self.assertEqual(record["findings"][0]["scope"], "contents")

    def test_untrusted_checkout_fixture(self):
        record = only_record("untrusted_checkout")
        self.assertEqual(kinds(record), ["untrusted checkout"])
        self.assertEqual(record["findings"][0]["job"], "build")
        self.assertIn("pull_request_target", record["findings"][0]["detail"])

    def test_report_mode_summary_and_table_exit_zero(self):
        contract, clones = self.make_contract(NAMES)
        code, out, err = self.run_main(["--contract", contract, "--clones", clones])
        self.assertEqual(code, 0, out + err)
        summary = out.splitlines()[0]
        self.assertEqual(
            summary,
            "Permissions audit: 6 workflows across 1 repos; 5 findings: "
            "1 no block, 1 write-all, 1 unused write, 1 widened job, "
            "1 untrusted checkout.",
        )
        self.assertIn("| Repo | Workflow file | Name | Top permissions | Job permissions | Findings |", out)
        self.assertIn("write_all.yml", out)
        self.assertIn("issues: write", out)
        self.assertIn("contents: write", out)

        code, out, err = self.run_main(
            ["--contract", contract, "--clones", clones, "--json"]
        )
        self.assertEqual(code, 0, out + err)
        report = json.loads(out)
        self.assertEqual(
            report["summary"],
            {
                "findings": 5,
                "no_block": 1,
                "repos": 1,
                "untrusted_checkout": 1,
                "unused_write": 1,
                "widened_job": 1,
                "workflows": 6,
                "write_all": 1,
            },
        )

    def test_check_mode_fails_only_on_hard_kinds(self):
        soft = ("clean", "no_block", "unused_write", "widened_job")
        contract, clones = self.make_contract(soft)
        code, out, err = self.run_main(
            ["--contract", contract, "--clones", clones, "--check"]
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("3 findings: 1 no block, 0 write-all, 1 unused write, 1 widened job, 0 untrusted checkout.", out)

        for hard in ("write_all", "untrusted_checkout"):
            contract, clones = self.make_contract(soft + (hard,))
            code, out, err = self.run_main(
                ["--contract", contract, "--clones", clones, "--check"]
            )
            self.assertEqual(code, 1, hard + "\n" + out + err)

    def test_contract_error_exits_two(self):
        code, out, err = self.run_main(["--contract", "/tmp/does-not-exist-contract.json"])
        self.assertEqual(code, 2, out + err)
        self.assertIn("Error:", err)


if __name__ == "__main__":
    unittest.main()
