#!/usr/bin/env python3
"""Tests for scripts/check_site_payload.py, its manifest and pinned site fixture."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_site_payload  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "site_payload", "app_intake.py")
INTAKE = os.path.join(SCRIPTS, "add_customer_from_request.py")
MANIFEST = os.path.join(ROOT, "config", "site_payload.json")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
LIVE_WORKFLOW = os.path.join(ROOT, ".github", "workflows", "site-payload-drift.yml")


class SitePayloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo_tmp = tempfile.mkdtemp(dir=ROOT, prefix=".site-payload-test-")
        self.addCleanup(shutil.rmtree, self.repo_tmp)
        with open(FIXTURE, encoding="utf-8") as handle:
            self.site_text = handle.read()
        with open(INTAKE, encoding="utf-8") as handle:
            self.intake_text = handle.read()
        with open(MANIFEST, encoding="utf-8") as handle:
            self.manifest = json.load(handle)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def write_repo_fixture(self, name, text):
        path = os.path.join(self.repo_tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return os.path.relpath(path, ROOT).replace(os.sep, "/")

    def write_manifest(self, name="manifest.json", data=None):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data if data is not None else self.manifest, handle)
        return path

    def run_check(self, *args):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "check_site_payload.py"), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def run_in_process(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = check_site_payload.main(list(args))
        return code, output.getvalue()

    def test_matching_payload_passes_with_one_plain_line(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn("Site payload matches customer intake for service-request", lines[0])
        for key in ("name", "email", "repository", "note", "site_reference_id"):
            self.assertIn(key, lines[0])

    def test_renamed_site_key_fails_and_names_both_sides(self):
        broken = self.site_text.replace('"email": clean_email,', '"email_address": clean_email,')
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("renamed.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("missing key: email", result.stdout)
        self.assertIn("extra key: email_address", result.stdout)
        self.assertNotIn("matches", result.stdout)

    def test_removed_site_key_fails(self):
        broken = self.site_text.replace('        "note": clean_note,\n', "")
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("removed.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("missing key: note", result.stdout)
        self.assertNotIn("extra key", result.stdout)
        self.assertNotIn("matches", result.stdout)

    def test_extra_site_key_is_reported_as_extra(self):
        broken = self.site_text.replace(
            '        "note": clean_note,\n',
            '        "note": clean_note,\n        "phone": "",\n',
        )
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("extra.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("extra key: phone", result.stdout)
        self.assertNotIn("missing key", result.stdout)
        self.assertNotIn("matches", result.stdout)

    def test_renamed_intake_field_fails(self):
        broken = self.intake_text.replace(
            'REQUEST_FIELDS = ("email", "repository")',
            'REQUEST_FIELDS = ("email_address", "repository")',
        )
        self.assertNotEqual(broken, self.intake_text)
        result = self.run_check("--intake-file", self.write("intake.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("missing key: email_address", result.stdout)
        self.assertIn("extra key: email", result.stdout)

    def test_break_check_never_passes_on_mismatch(self):
        broken = self.site_text.replace('"email": clean_email,', '"email_address": clean_email,')
        self.assertNotEqual(broken, self.site_text)
        result = self.run_check("--site-file", self.write("break.py", broken))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Site payload mismatch", result.stdout)
        self.assertNotIn("Site payload matches", result.stdout)

    def test_fixture_changed_without_manifest_update_fails(self):
        broken = self.site_text.replace('"email": clean_email,', '"email_address": clean_email,')
        self.assertNotEqual(broken, self.site_text)
        fixture = self.write_repo_fixture("edited_app_intake.py", broken)
        data = json.loads(json.dumps(self.manifest))
        data["contracts"][0]["fixture"] = fixture
        result = self.run_check("--manifest", self.write_manifest(data=data))
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("Site payload check failed", result.stdout)
        self.assertIn("a fixture edit must update the header and the manifest together", result.stdout)
        self.assertNotIn("Site payload matches", result.stdout)

    def test_fixture_header_commit_must_match_manifest(self):
        lines = self.site_text.splitlines(keepends=True)
        old_commit = self.manifest["contracts"][0]["site_commit"]
        new_commit = "0" * 40
        self.assertNotEqual(old_commit, new_commit)
        lines[0] = lines[0].replace(old_commit, new_commit)
        fixture = self.write_repo_fixture("wrong_commit.py", "".join(lines))
        data = json.loads(json.dumps(self.manifest))
        data["contracts"][0]["fixture"] = fixture
        result = self.run_check("--manifest", self.write_manifest(data=data))
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("has site commit", result.stdout)
        self.assertIn("update the fixture header and the manifest together", result.stdout)

    def test_new_contract_needs_only_one_manifest_entry(self):
        data = json.loads(json.dumps(self.manifest))
        second = json.loads(json.dumps(data["contracts"][0]))
        second["name"] = "service-request-copy"
        second["description"] = "Second contract entry for extension coverage"
        data["contracts"].append(second)
        code, output = self.run_in_process("--manifest", self.write_manifest(data=data))
        self.assertEqual(code, 0, output)
        lines = output.strip().splitlines()
        self.assertEqual(len(lines), 2, output)
        self.assertIn("for service-request:", lines[0])
        self.assertIn("for service-request-copy:", lines[1])

    def test_contract_filter_and_unknown_contract(self):
        data = json.loads(json.dumps(self.manifest))
        second = json.loads(json.dumps(data["contracts"][0]))
        second["name"] = "second"
        data["contracts"].append(second)
        manifest = self.write_manifest(data=data)
        code, output = self.run_in_process("--manifest", manifest, "--contract", "second")
        self.assertEqual(code, 0, output)
        self.assertEqual(len(output.strip().splitlines()), 1, output)
        self.assertIn("for second:", output)
        code, output = self.run_in_process("--manifest", manifest, "--contract", "missing")
        self.assertEqual(code, 2, output)
        self.assertIn("has no contract named 'missing'", output)

    def test_live_mode_passes_when_public_file_matches_fixture(self):
        with open(FIXTURE, "rb") as handle:
            data = handle.read()
        body = b"".join(data.splitlines(keepends=True)[2:])
        with mock.patch.object(check_site_payload, "fetch_url", return_value=body):
            code, output = self.run_in_process("--live")
        self.assertEqual(code, 0, output)
        self.assertIn("Site payload fixture current for service-request", output)
        self.assertIn("Site payload matches customer intake for service-request", output)
        self.assertNotIn("stale", output)

    def test_live_mode_fails_on_stale_fixture_and_payload_drift(self):
        with open(FIXTURE, "rb") as handle:
            data = handle.read()
        lines = data.splitlines(keepends=True)
        body = b"".join(lines[2:]).decode("utf-8")
        live = body.replace('"email": clean_email,', '"email_address": clean_email,').encode("utf-8")
        self.assertNotEqual(live, b"".join(lines[2:]))
        with mock.patch.object(check_site_payload, "fetch_url", return_value=live):
            code, output = self.run_in_process("--live")
        self.assertEqual(code, 1, output)
        self.assertIn("Site payload fixture stale for service-request", output)
        self.assertIn("KingVacua/vacua-site app/intake.py at main", output)
        self.assertIn("missing key: email", output)
        self.assertIn("extra key: email_address", output)
        self.assertNotIn("matches customer intake", output)

    def test_live_mode_fetch_error_fails_closed(self):
        error = check_site_payload.FetchError("cannot fetch test URL: offline")
        with mock.patch.object(check_site_payload, "fetch_url", side_effect=error):
            code, output = self.run_in_process("--live")
        self.assertEqual(code, 2, output)
        self.assertIn("Site payload infrastructure failure", output)
        self.assertIn("cannot fetch test URL", output)
        self.assertNotIn("Site payload drift", output)
        self.assertNotIn("Site payload fixture stale", output)
        self.assertNotIn("Site payload mismatch", output)

    def test_live_fetch_error_reports_infrastructure_failure_not_drift(self):
        url = check_site_payload.live_url(check_site_payload.load_manifest()[0])
        error = urllib.error.HTTPError(
            url, 503, "Backend.max_conn reached", {}, None
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            code, output = self.run_in_process("--live")
        self.assertEqual(code, 2, output)
        self.assertIn("Site payload infrastructure failure", output)
        self.assertIn("HTTP Error 503: Backend.max_conn reached", output)
        self.assertNotIn("Site payload drift", output)
        self.assertNotIn("Site payload fixture stale", output)
        self.assertNotIn("Site payload mismatch", output)
        self.assertNotIn("drift", output.lower())

    def test_live_mode_rejects_site_file_override(self):
        code, output = self.run_in_process("--live", "--site-file", FIXTURE)
        self.assertEqual(code, 2, output)
        self.assertIn("--live uses the manifest fixture", output)

    def test_manifest_rejects_unknown_keys_and_bad_pin(self):
        data = json.loads(json.dumps(self.manifest))
        data["contracts"][0]["extra"] = True
        code, output = self.run_in_process("--manifest", self.write_manifest(data=data))
        self.assertEqual(code, 2, output)
        self.assertIn("unknown keys", output)
        data = json.loads(json.dumps(self.manifest))
        data["contracts"][0]["site_commit"] = "main"
        code, output = self.run_in_process("--manifest", self.write_manifest(data=data))
        self.assertEqual(code, 2, output)
        self.assertIn("site_commit must be a 40-character lowercase hex SHA", output)

    def test_workflow_checker_runs_the_payload_check(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_site_payload.py", workflow)
        self.assertNotIn("scripts/check_site_payload.py --live", workflow)

    def test_live_workflow_runs_the_scheduled_live_check(self):
        with open(LIVE_WORKFLOW, encoding="utf-8") as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_site_payload.py --live", workflow)
        self.assertIn("schedule:", workflow)
        self.assertIn("cron: '27 14 * * *'", workflow)
        self.assertIn("push:", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertNotIn("git push", workflow)


if __name__ == "__main__":
    unittest.main()
