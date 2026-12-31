#!/usr/bin/env python3
"""Tests for scripts/customer_sandbox.py."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_sandbox as sandbox  # noqa: E402
import product_protections as protections  # noqa: E402

REPO = "acme/widgets"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
CLASSES = [
    "root",
    "connections",
    "gaps",
    "errors",
    "erroneous matters",
    "malicious data",
    "viruses",
    "third-party",
]
SCENARIO_IDS = [
    "missing_config",
    "corrupt_config",
    "empty_secrets",
    "network_blocked",
    "registry_unreachable",
    "step_fails_halfway",
    "cancelled_job",
    "fork_pull_request",
    "schedule",
    "manual_run",
]


class FrontOnlyTests(unittest.TestCase):
    def test_report_with_ten_findings_prints_only_two(self):
        findings = []
        for index, letter in enumerate("ABCDEFGHIJ"):
            findings.append(
                sandbox.make_finding(
                    "inventory",
                    "gaps",
                    "Finding %s" % letter,
                    "path/%s.py:1" % letter,
                    "This costs time because of item %s." % letter,
                    "Private detail %s" % letter,
                    weight=10 + index * 9,
                )
            )
        result = {
            "repository": REPO,
            "commit": COMMIT,
            "date": "2026-12-31",
            "findings": findings,
        }
        markdown = sandbox.render_customer_markdown(result)
        self.assertEqual(markdown.count("- Where it starts:"), 2)
        self.assertEqual(markdown.count("- Why it costs time:"), 2)
        self.assertEqual(markdown.count("- What to deal with first:"), 2)
        self.assertNotIn("10", markdown)
        self.assertNotIn("Finding A", markdown)
        self.assertIn("Finding J", markdown)
        self.assertIn("Finding I", markdown)
        self.assertIn("path/J.py:1", markdown)
        self.assertIn("This costs time because of item J.", markdown)

        with tempfile.TemporaryDirectory() as folder:
            customer_path, private_path = sandbox.write_reports(result, folder)
            with open(customer_path, encoding="utf-8") as handle:
                customer = handle.read()
            with open(private_path, encoding="utf-8") as handle:
                private = json.load(handle)
        self.assertEqual(customer.count("- Where it starts:"), 2)
        marker = protections.verify_customer_watermark(customer)
        self.assertEqual(marker["customer_slug"], "acme-widgets")
        body = customer.split("\n\n---\nCustomer:", 1)[0]
        self.assertNotIn("10", body)
        self.assertEqual(len(private["findings"]), 10)

    def test_select_front_keeps_heaviest_first(self):
        findings = [
            sandbox.make_finding("inventory", "gaps", "Small", "a:1", "small cost", weight=10),
            sandbox.make_finding("inventory", "errors", "Heavy", "b:1", "heavy cost", weight=99),
            sandbox.make_finding("inventory", "gaps", "Middle", "c:1", "middle cost", weight=50),
        ]
        front = sandbox.select_front(findings)
        self.assertEqual([item["title"] for item in front], ["Heavy", "Middle"])


class HangFindingTests(unittest.TestCase):
    def test_timeout_finding_says_hangs_past_the_limit(self):
        finding = sandbox.timeout_finding("workflow_audit", 300)
        self.assertIn("hangs past the limit", finding["detail"])
        self.assertIn("hangs past the limit", finding["title"])
        self.assertIn(finding["class"], CLASSES)
        self.assertEqual(finding["class"], "errors")

    def test_dependency_audit_records_hang_and_continues_to_next_file(self):
        payload = json.dumps({"dependencies": [{"name": "demo", "version": "1.0", "vulns": []}]})

        def fake_run(command, cwd, timeout_seconds, env=None):
            if "requirements-a.txt" in command:
                return {"returncode": None, "timed_out": True, "stdout": "", "stderr": ""}
            return {"returncode": 0, "timed_out": False, "stdout": payload, "stderr": ""}

        inventory = {"python_requirements": ["requirements-a.txt", "requirements-b.txt"]}
        with mock.patch.object(sandbox, "run_limited_command", side_effect=fake_run):
            step = sandbox.audit_dependencies(
                "/tmp", inventory, sandbox.Clock(1200), 300, pip_audit_command=["pip-audit"]
            )
        self.assertTrue(step["ran"])
        self.assertEqual(step["status"], "timeout")
        hang_findings = [item for item in step["findings"] if "hangs past the limit" in item["detail"]]
        self.assertEqual(len(hang_findings), 1)
        self.assertIn("requirements-b.txt: 1 dependencies", step["what_happened"])
        self.assertIn("requirements-a.txt hangs past the limit", step["what_happened"])

    def test_build_step_hang_is_a_finding_and_build_still_runs(self):
        calls = [
            {"returncode": None, "timed_out": True, "stdout": "", "stderr": ""},
            {"returncode": 0, "timed_out": False, "stdout": "", "stderr": ""},
            {"returncode": 0, "timed_out": False, "stdout": "OK", "stderr": ""},
        ]
        with tempfile.TemporaryDirectory() as checkout:
            with open(os.path.join(checkout, "app.py"), "w", encoding="utf-8") as handle:
                handle.write("print('ok')\n")
            with open(os.path.join(checkout, "requirements.txt"), "w", encoding="utf-8") as handle:
                handle.write("demo==1.0\n")
            inventory = {"stack": ["Python"], "python_requirements": ["requirements.txt"]}
            with tempfile.TemporaryDirectory() as work_root:
                with mock.patch.object(sandbox, "run_limited_command", side_effect=calls):
                    step = sandbox.attempt_build_test(
                        checkout, inventory, sandbox.Clock(1200), 300, work_root
                    )
        self.assertTrue(step["ran"])
        self.assertIn("hangs past the limit", " ".join(item["detail"] for item in step["findings"]))
        self.assertIn("build ok", step["what_happened"])
        self.assertIn("no tests detected", step["what_happened"])


class InputAndScopeTests(unittest.TestCase):
    def test_repository_and_commit_validation(self):
        self.assertEqual(sandbox.parse_repository("Acme/Widgets"), ("Acme", "Widgets"))
        with self.assertRaises(ValueError):
            sandbox.parse_repository("acme")
        with self.assertRaises(ValueError):
            sandbox.parse_repository("acme/widgets/extra")
        self.assertEqual(sandbox.parse_commit(COMMIT.upper()), COMMIT)
        with self.assertRaises(ValueError):
            sandbox.parse_commit("abc1234")
        with self.assertRaises(ValueError):
            sandbox.parse_commit("g" * 40)

    def test_non_python_stack_is_reported_out_of_scope(self):
        with tempfile.TemporaryDirectory() as checkout:
            with open(os.path.join(checkout, "package.json"), "w", encoding="utf-8") as handle:
                handle.write('{"name": "demo"}\n')
            inventory = sandbox.inventory_checkout(checkout)
            self.assertIn("Node.js", inventory["stack"])
            with tempfile.TemporaryDirectory() as work_root:
                step = sandbox.attempt_build_test(
                    checkout, inventory, sandbox.Clock(1200), 300, work_root
                )
        self.assertFalse(step["ran"])
        self.assertEqual(step["status"], "out_of_scope")
        self.assertIn("out of scope", step["what_happened"])
        self.assertEqual(step["findings"][0]["class"], "gaps")

    def test_inventory_reads_build_files_workflows_manifests_and_secret_shape(self):
        with tempfile.TemporaryDirectory() as checkout:
            os.makedirs(os.path.join(checkout, ".github", "workflows"))
            with open(os.path.join(checkout, "pyproject.toml"), "w", encoding="utf-8") as handle:
                handle.write("[project]\nname = 'demo'\n")
            with open(
                os.path.join(checkout, ".github", "workflows", "ci.yml"), "w", encoding="utf-8"
            ) as handle:
                handle.write("# Purpose: test\n# State: live\n")
            with open(os.path.join(checkout, "app.py"), "w", encoding="utf-8") as handle:
                handle.write('API_KEY = "abcdefghijklmnop"\n')
            inventory = sandbox.inventory_checkout(checkout)
        self.assertIn("Python", inventory["stack"])
        self.assertIn("pyproject.toml", inventory["build_files"])
        self.assertIn(".github/workflows/ci.yml", inventory["workflows"])
        self.assertIn("pyproject.toml", inventory["dependency_manifests"])
        self.assertEqual(len(inventory["secret_shaped_strings"]), 1)
        self.assertTrue(inventory["secret_shaped_strings"][0]["redacted"])


class RefusalTests(unittest.TestCase):
    def test_private_repository_is_refused_with_clear_message(self):
        with self.assertRaises(sandbox.SandboxError) as caught:
            sandbox.check_repository_allowed(
                "KingVacua/kalshi-trading-bot",
                {"kingvacua/apollyon-core"},
                visibility_lookup=lambda repo: "private",
            )
        message = str(caught.exception)
        self.assertIn("Refused:", message)
        self.assertIn("private", message)
        self.assertIn("public repositories only", message)

    def test_repository_not_on_allowlist_is_refused_with_clear_message(self):
        with self.assertRaises(sandbox.SandboxError) as caught:
            sandbox.check_repository_allowed(
                "octocat/Hello-World",
                {"kingvacua/apollyon-core"},
                visibility_lookup=lambda repo: "public",
            )
        message = str(caught.exception)
        self.assertIn("Refused:", message)
        self.assertIn("not on the sandbox allowlist", message)
        self.assertIn("config/customer-sandbox-allowlist.json", message)

    def test_allowlisted_public_repository_passes(self):
        full_name = sandbox.check_repository_allowed(
            "KingVacua/apollyon-core",
            {"kingvacua/apollyon-core"},
            visibility_lookup=lambda repo: "public",
        )
        self.assertEqual(full_name, "KingVacua/apollyon-core")

    def test_allowlist_file_and_default_report_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "allowlist.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"repositories": ["KingVacua/apollyon-core"]}, handle)
            allowed = sandbox.load_allowlist(path)
            self.assertEqual(allowed, {"kingvacua/apollyon-core"})
            report_dir = sandbox.default_report_dir("KingVacua/apollyon-core", folder)
            self.assertEqual(report_dir, os.path.join(folder, "KingVacua-apollyon-core", "reports"))

    def test_missing_or_bad_allowlist_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "missing.json")
            with self.assertRaises(sandbox.SandboxError) as caught:
                sandbox.load_allowlist(path)
        self.assertIn("allowlist could not be read", str(caught.exception))


class ScenarioTests(unittest.TestCase):
    def test_scenario_list_is_fixed_and_each_record_has_required_fields(self):
        self.assertEqual([item["id"] for item in sandbox.SCENARIOS], SCENARIO_IDS)
        for item in sandbox.SCENARIOS:
            self.assertIn(item["class"], CLASSES)
        records = sandbox.run_scenarios(sandbox.Clock(1200), 30)
        self.assertEqual([item["id"] for item in records], SCENARIO_IDS)
        for item in records:
            self.assertIsInstance(item["ran"], bool)
            self.assertIn(item["class"], CLASSES)
            self.assertTrue(item["what_happened"])
        self.assertTrue(all(item["ran"] for item in records))


if __name__ == "__main__":
    unittest.main()
