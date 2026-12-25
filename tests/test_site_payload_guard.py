"""Tests for rule P71 (site payload fixture and live drift guard, K-67)."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_site_payload_guard as cspg  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"
SITE_COMMIT = "a" * 40


def blob_sha(body):
    data = body.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def fixture_text(body, commit=SITE_COMMIT, blob=None, repo="KingVacua/vacua-site", path="app/intake.py"):
    return (
        "# Pinned copy of %s %s at site commit %s.\n"
        "# Source blob sha: %s. Refresh when the public site changes this payload.\n"
        "%s"
        % (repo, path, commit, blob or blob_sha(body), body)
    )


def manifest_text(body, commit=SITE_COMMIT, blob=None):
    doc = {
        "schema_version": 1,
        "contracts": [
            {
                "name": "service-request",
                "site_repo": "KingVacua/vacua-site",
                "site_path": "app/intake.py",
                "site_ref": "main",
                "event_type": "service-request",
                "site_commit": commit,
                "site_blob_sha": blob or blob_sha(body),
                "fixture": "tests/fixtures/site_payload/app_intake.py",
                "intake_script": "scripts/add_customer_from_request.py",
                "required_fields": "REQUEST_FIELDS",
            }
        ],
    }
    return json.dumps(doc, indent=2) + "\n"


SCRIPT_TEXT = '''#!/usr/bin/env python3
"""Stub site payload checker."""
DEFAULT_MANIFEST = os.path.join("config", "site_payload.json")
LIVE_FLAG = "--live"

def load_manifest(path=DEFAULT_MANIFEST):
    return []

def validate_fixture(contract):
    return ""

def _check_live_contract(contract):
    return 0

def fetch_url(url):
    raise FetchError("cannot fetch %s" % url)

def main(argv=None):
    print("Site payload infrastructure failure")
    return 0
'''

TEST_TEXT = '''"""Stub site payload tests."""

class SitePayloadTest:
    def test_fixture_changed_without_manifest_update_fails(self):
        pass

    def test_fixture_header_commit_must_match_manifest(self):
        pass

    def test_live_mode_fails_on_stale_fixture_and_payload_drift(self):
        pass

    def test_live_mode_fetch_error_fails_closed(self):
        pass

    def test_live_fetch_error_reports_infrastructure_failure_not_drift(self):
        pass

    def test_manifest_rejects_unknown_keys_and_bad_pin(self):
        pass

    def test_live_workflow_runs_the_scheduled_live_check(self):
        pass
'''

WORKFLOW_TEXT = '''name: site payload drift
on:
  push:
    branches: [main]
  schedule:
    - cron: '27 14 * * *'
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: python3 scripts/check_site_payload.py --live
'''


class SitePayloadGuardP71Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.body = 'REQUEST_FIELDS = ("name", "email", "repository", "note", "site_reference_id")\n'
        self.write("contract/contract.json", '{"repos": {"KingVacua/pre-push-audit": {}}}\n')
        self.write(cspg.SCRIPT_REL, SCRIPT_TEXT)
        self.write(cspg.TESTS_REL, TEST_TEXT)
        self.write(cspg.WORKFLOW_REL, WORKFLOW_TEXT)
        self.write(cspg.MANIFEST_REL, manifest_text(self.body))
        self.write("tests/fixtures/site_payload/app_intake.py", fixture_text(self.body))

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self, repo_name=CANONICAL):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_site_payload_guard.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_missing_check_script_fails_p71(self):
        os.remove(os.path.join(self.root, "scripts", "check_site_payload.py"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.SCRIPT_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-67", message)

    def test_check_script_missing_live_flag_fails_p71(self):
        self.write(cspg.SCRIPT_REL, SCRIPT_TEXT.replace("--live", "LIVE"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.SCRIPT_REL)
        self.assertEqual(line, 1)
        self.assertIn("--live", message)
        self.assertIn("K-67", message)

    def test_check_script_missing_infrastructure_failure_fails_p71(self):
        self.write(
            cspg.SCRIPT_REL,
            SCRIPT_TEXT.replace(
                "Site payload infrastructure failure", "Site payload failure"
            ),
        )
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.SCRIPT_REL)
        self.assertIn("Site payload infrastructure failure", message)
        self.assertIn("K-67", message)

    def test_missing_manifest_fails_p71(self):
        os.remove(os.path.join(self.root, "config", "site_payload.json"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.MANIFEST_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-67", message)

    def test_invalid_manifest_json_fails_p71(self):
        self.write(cspg.MANIFEST_REL, '{"contracts": [\n')
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.MANIFEST_REL)
        self.assertGreaterEqual(line, 1)
        self.assertIn("not valid JSON", message)
        self.assertIn("K-67", message)

    def test_bad_manifest_pin_fails_p71(self):
        self.write(cspg.MANIFEST_REL, manifest_text(self.body, commit="not-a-sha"))
        findings = [
            item
            for item in cspg.check_findings(self.root, CANONICAL)
            if item[0] == CANONICAL + "/" + cspg.MANIFEST_REL
        ]
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.MANIFEST_REL)
        self.assertIn("site_commit", message)
        self.assertIn("K-67", message)

    def test_missing_fixture_fails_p71(self):
        os.remove(os.path.join(self.root, "tests", "fixtures", "site_payload", "app_intake.py"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/tests/fixtures/site_payload/app_intake.py")
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-67", message)

    def test_stale_fixture_header_fails_p71(self):
        self.write(
            "tests/fixtures/site_payload/app_intake.py",
            fixture_text(self.body, commit="b" * 40),
        )
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/tests/fixtures/site_payload/app_intake.py")
        self.assertEqual(line, 1)
        self.assertIn("header", message)
        self.assertIn("K-67", message)

    def test_fixture_body_blob_mismatch_fails_p71(self):
        self.write(
            "tests/fixtures/site_payload/app_intake.py",
            fixture_text("REQUEST_FIELDS = ('name',)\n", blob=blob_sha(self.body)),
        )
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/tests/fixtures/site_payload/app_intake.py")
        self.assertEqual(line, 3)
        self.assertIn("git blob sha", message)
        self.assertIn("K-67", message)

    def test_missing_payload_tests_fails_p71(self):
        os.remove(os.path.join(self.root, "tests", "test_site_payload.py"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn("file is missing", message)
        self.assertIn("K-67", message)

    def test_payload_tests_missing_break_test_fails_p71(self):
        missing = "test_live_mode_fetch_error_fails_closed"
        self.write(cspg.TESTS_REL, TEST_TEXT.replace(missing, "test_other"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn(missing, message)
        self.assertIn("K-67", message)

    def test_payload_tests_missing_fetch_infrastructure_test_fails_p71(self):
        missing = "test_live_fetch_error_reports_infrastructure_failure_not_drift"
        self.write(cspg.TESTS_REL, TEST_TEXT.replace(missing, "test_other"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.TESTS_REL)
        self.assertEqual(line, 1)
        self.assertIn(missing, message)
        self.assertIn("K-67", message)

    def test_missing_workflow_fails_p71(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "site-payload-drift.yml"))
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.WORKFLOW_REL)
        self.assertEqual(line, 1)
        self.assertIn("is missing", message)
        self.assertIn("K-67", message)

    def test_workflow_missing_schedule_fails_p71(self):
        self.write(
            cspg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("  schedule:\n    - cron: '27 14 * * *'\n", ""),
        )
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.WORKFLOW_REL)
        self.assertIn("schedule", message)
        self.assertIn("K-67", message)

    def test_workflow_missing_live_flag_fails_p71(self):
        self.write(
            cspg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("scripts/check_site_payload.py --live", "scripts/check_site_payload.py"),
        )
        findings = cspg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P71")
        self.assertEqual(rel, CANONICAL + "/" + cspg.WORKFLOW_REL)
        self.assertGreaterEqual(line, 1)
        self.assertIn("--live", message)
        self.assertIn("K-67", message)

    def test_clean_site_payload_setup_passes_p71(self):
        self.assertEqual(cspg.check_findings(self.root, CANONICAL), [])

    def test_checkout_without_contract_is_skipped(self):
        os.remove(os.path.join(self.root, "scripts", "check_site_payload.py"))
        os.remove(os.path.join(self.root, "tests", "test_site_payload.py"))
        os.remove(os.path.join(self.root, ".github", "workflows", "site-payload-drift.yml"))
        os.remove(os.path.join(self.root, "config", "site_payload.json"))
        os.remove(os.path.join(self.root, "contract", "contract.json"))
        self.assertEqual(cspg.check_findings(self.root, "KingVacua/Orca"), [])

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        rel = "tests/fixtures/site_payload/app_intake.py"
        good = fixture_text(self.body)
        self.write(rel, fixture_text(self.body, commit="c" * 40))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P71 ", bad.stdout)
        self.assertIn("header", bad.stdout)
        self.assertIn("K-67", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(rel, good)
        clean = self.run_cli()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertEqual(clean.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p71(self):
        self.assertIn(("P71", "check_site_payload_guard.py"), check_all.RULE_SCRIPTS)
        os.remove(os.path.join(self.root, "tests", "fixtures", "site_payload", "app_intake.py"))
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P71" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
