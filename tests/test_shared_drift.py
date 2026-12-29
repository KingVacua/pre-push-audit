"""Tests for rule P57: shared-file drift and the shared-files table."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "shared_files")
sys.path.insert(0, SCRIPTS)

import check_shared_drift as csd  # noqa: E402

CANONICAL = os.path.join(FIXTURES, "canonical")
TABLE = os.path.join(FIXTURES, "table.json")
CONTRACT = os.path.join(FIXTURES, "contract.json")
ALPHA = os.path.join(FIXTURES, "repos", "Alpha")
BETA = os.path.join(FIXTURES, "repos", "Beta")


def line_of(findings, text):
    for rel, line, rule, message in findings:
        if text in message:
            return rel, line, rule, message
    raise AssertionError("no finding contains %r: %r" % (text, findings))


class SharedDriftTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = self.temp.name

    def tearDown(self):
        self.temp.cleanup()

    def copy_tree(self, source, name):
        target = os.path.join(self.work, name)
        shutil.copytree(source, target)
        return target

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def findings(self, root=ALPHA, repo_name="KingVacua/Alpha", **kwargs):
        options = {
            "table_path": TABLE,
            "canonical_dir": CANONICAL,
        }
        options.update(kwargs)
        return csd.check_findings(root, repo_name, **options)

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "check_shared_drift.py")] + list(args),
            capture_output=True,
            text=True,
        )

    def test_fixture_repo_that_matches_passes(self):
        self.assertEqual(self.findings(), [])
        result = self.run_script(
            ALPHA, "--repo-name", "KingVacua/Alpha", "--table", TABLE,
            "--canonical-dir", CANONICAL, "--contract", CONTRACT,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "0 findings")

    def _schedule_setup(self):
        canonical = os.path.join(self.work, "schedcanon")
        table = os.path.join(self.work, "schedtable.json")
        workflow = ".github/workflows/alert-guard.yml"
        body = (
            "name: security alert guard\n"
            "on:\n"
            "  schedule:\n"
            "    - cron: '29 9 * * 1'\n"
            "  workflow_dispatch:\n"
        )
        self.write(os.path.join(canonical, workflow), body)
        self.write(
            table,
            json.dumps(
                {
                    "schema_version": 1,
                    "canonical_repo": "KingVacua/Canon",
                    "files": [
                        {
                            "name": "guard-workflow",
                            "rule": "P87",
                            "canonical": workflow,
                            "copy": workflow,
                            "compare": "schedule",
                            "repos": ["KingVacua/Alpha", "KingVacua/Canon"],
                        }
                    ],
                }
            ),
        )
        return canonical, table, body, workflow

    def test_schedule_copy_with_a_different_minute_passes(self):
        canonical, table, body, workflow = self._schedule_setup()
        alpha = os.path.join(self.work, "schedalpha")
        self.write(
            os.path.join(alpha, workflow),
            body.replace("29 9 * * 1", "03 9 * * 1"),
        )
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(findings, [])

    def test_schedule_copy_same_minute_as_canonical_is_a_finding(self):
        canonical, table, body, workflow = self._schedule_setup()
        alpha = os.path.join(self.work, "schedalpha")
        self.write(os.path.join(alpha, workflow), body)
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("must use a different minute", findings[0][3])
        self.assertIn("P57", findings[0][2])

    def test_schedule_copy_may_not_change_more_than_the_minute(self):
        canonical, table, body, workflow = self._schedule_setup()
        alpha = os.path.join(self.work, "schedalpha")
        self.write(
            os.path.join(alpha, workflow),
            body.replace("29 9 * * 1", "03 10 * * 1"),
        )
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("changes more than the minute", findings[0][3])

    def test_schedule_copy_with_another_edit_is_a_finding(self):
        canonical, table, body, workflow = self._schedule_setup()
        alpha = os.path.join(self.work, "schedalpha")
        self.write(
            os.path.join(alpha, workflow),
            body.replace("29 9 * * 1", "03 9 * * 1") + "# local edit\n",
        )
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("differs from the canonical workflow", findings[0][3])

    def test_schedule_copy_needs_exactly_one_cron_line(self):
        canonical, table, body, workflow = self._schedule_setup()
        alpha = os.path.join(self.work, "schedalpha")
        self.write(
            os.path.join(alpha, workflow),
            body.replace("29 9 * * 1", "03 9 * * 1") + "    - cron: '04 9 * * 1'\n",
        )
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("must hold one cron line", findings[0][3])

    def test_schedule_copy_with_a_disjoint_stepped_minute_passes(self):
        canonical, table, body, workflow = self._schedule_setup()
        canon_path = os.path.join(canonical, workflow)
        with open(canon_path, encoding="utf-8") as handle:
            canon_body = handle.read()
        with open(canon_path, "w", encoding="utf-8") as handle:
            handle.write(canon_body.replace("29 9 * * 1", "0-59/5 * * * *"))
        alpha = os.path.join(self.work, "schedalpha")
        self.write(
            os.path.join(alpha, workflow),
            body.replace("29 9 * * 1", "2-59/5 * * * *"),
        )
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(findings, [])

    def test_schedule_copy_with_an_overlapping_stepped_minute_is_a_finding(self):
        canonical, table, body, workflow = self._schedule_setup()
        canon_path = os.path.join(canonical, workflow)
        with open(canon_path, encoding="utf-8") as handle:
            canon_body = handle.read()
        with open(canon_path, "w", encoding="utf-8") as handle:
            handle.write(canon_body.replace("29 9 * * 1", "0-59/5 * * * *"))
        alpha = os.path.join(self.work, "schedalpha")
        self.write(
            os.path.join(alpha, workflow),
            body.replace("29 9 * * 1", "0-59/10 * * * *"),
        )
        findings = csd.check_findings(
            alpha, "KingVacua/Alpha", table_path=table,
            canonical_dir=canonical, contract_path=None,
        )
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("must use a different minute", findings[0][3])
        self.assertIn("P57", findings[0][2])

    def test_unlisted_shared_file_is_a_finding(self):
        findings = self.findings(BETA, "KingVacua/Beta")
        rel, line, rule, message = line_of(findings, "does not list it")
        self.assertEqual(rel, "KingVacua/Beta/hooks/pre-push-audit.sh")
        self.assertEqual(line, 1)
        self.assertEqual(rule, "P57")
        self.assertIn("KingVacua/Beta", message)
        self.assertIn("hooks/pre-push-audit.sh", message)
        result = self.run_script(BETA, "--repo-name", "KingVacua/Beta", "--table", TABLE, "--canonical-dir", CANONICAL)
        self.assertEqual(result.returncode, 1)
        self.assertIn("KingVacua/Beta/hooks/pre-push-audit.sh:1: P57", result.stdout)
        self.assertIn("does not list it", result.stdout)

    def test_missing_listed_file_is_a_finding(self):
        findings = self.findings(BETA, "KingVacua/Beta")
        rel, line, rule, message = line_of(findings, "install.sh is missing from KingVacua/Beta")
        self.assertEqual(rel, "KingVacua/Beta/install.sh")
        self.assertEqual(line, 1)
        self.assertEqual(rule, "P57")
        self.assertIn("shared-files table lists this repo", message)
        result = self.run_script(BETA, "--repo-name", "KingVacua/Beta", "--table", TABLE, "--canonical-dir", CANONICAL)
        self.assertEqual(result.returncode, 1)
        self.assertIn("KingVacua/Beta/install.sh:1: P57", result.stdout)

    def test_different_exact_file_reports_first_different_line(self):
        alpha = self.copy_tree(ALPHA, "alpha")
        self.write(os.path.join(alpha, "install.sh"), "#!/bin/sh\n# Changed installer.\nexit 0\n")
        findings = self.findings(alpha)
        rel, line, rule, message = line_of(findings, "differs from the canonical copy")
        self.assertEqual(rel, "KingVacua/Alpha/install.sh")
        self.assertEqual(line, 2)
        self.assertEqual(rule, "P57")
        self.assertIn("Copy install.sh from KingVacua/pre-push-audit over it", message)

    def test_render_mismatch_is_a_finding(self):
        alpha = self.copy_tree(ALPHA, "alpha")
        workflow = os.path.join(alpha, ".github", "workflows", "self-check.yml")
        self.write(workflow, self.read(workflow) + "# local edit\n")
        findings = self.findings(alpha)
        rel, line, rule, message = line_of(findings, "does not match the render")
        self.assertEqual(rel, "KingVacua/Alpha/.github/workflows/self-check.yml")
        self.assertEqual(rule, "P57")
        self.assertIn("scripts/self_check.py", message)

    def test_render_needs_two_cron_lines(self):
        alpha = self.copy_tree(ALPHA, "alpha")
        workflow = os.path.join(alpha, ".github", "workflows", "self-check.yml")
        self.write(workflow, "name: self-check\non:\n  schedule:\n    - cron: '9,24,39,54 * * * *'\n")
        findings = self.findings(alpha)
        rel, line, rule, message = line_of(findings, "must hold two cron lines")
        self.assertEqual(line, 1)
        self.assertIn("holds 1", message)

    def test_unlisted_canonical_script_copy_is_a_finding_but_same_name_app_script_is_not(self):
        alpha = self.copy_tree(ALPHA, "alpha")
        os.makedirs(os.path.join(alpha, "scripts"), exist_ok=True)
        copy = os.path.join(alpha, "scripts", "self_check.py")
        shutil.copyfile(os.path.join(CANONICAL, "scripts", "self_check.py"), copy)
        self.write(os.path.join(alpha, "scripts", "check_workflows.py"), "#!/usr/bin/env python3\n# App script, not the canonical checker.\n")
        findings = self.findings(alpha)
        message = line_of(findings, "scripts/self_check.py is a shared-file copy")[3]
        self.assertIn("does not list it", message)
        self.assertFalse(any("check_workflows.py" in item[3] for item in findings))

    def test_canonical_source_files_are_not_unlisted_copies(self):
        findings = csd.check_findings(
            CANONICAL, "KingVacua/pre-push-audit", table_path=TABLE,
            canonical_dir=CANONICAL, contract_path=CONTRACT,
        )
        self.assertEqual(findings, [])

    def test_invalid_table_is_a_finding_not_a_pass(self):
        table = os.path.join(self.work, "table.json")
        self.write(table, "{not json")
        findings = self.findings(table_path=table)
        self.assertTrue(findings)
        self.assertIn("is not JSON", findings[0][3])

        self.write(table, json.dumps({
            "schema_version": 1,
            "canonical_repo": "KingVacua/pre-push-audit",
            "files": [
                {
                    "name": "bad-path",
                    "canonical": "../install.sh",
                    "copy": "install.sh",
                    "compare": "exact",
                    "repos": ["KingVacua/Alpha"],
                }
            ],
        }))
        findings = self.findings(table_path=table)
        self.assertTrue(any("unsafe or empty canonical path" in item[3] for item in findings), findings)

        self.write(table, json.dumps({
            "schema_version": 1,
            "canonical_repo": "KingVacua/pre-push-audit",
            "files": [
                {
                    "name": "unknown-repo",
                    "canonical": "install.sh",
                    "copy": "install.sh",
                    "compare": "exact",
                    "repos": ["KingVacua/NotInContract"],
                }
            ],
        }))
        findings = self.findings(table_path=table, contract_path=CONTRACT)
        self.assertTrue(any("unknown repo KingVacua/NotInContract" in item[3] for item in findings), findings)

    def test_unreadable_canonical_file_and_bad_template_are_findings(self):
        canonical = self.copy_tree(CANONICAL, "canonical")
        os.remove(os.path.join(canonical, "install.sh"))
        findings = self.findings(canonical_dir=canonical)
        self.assertTrue(any("canonical file" in item[3] and "does not exist" in item[3] for item in findings), findings)

        self.write(os.path.join(canonical, "install.sh"), self.read(os.path.join(CANONICAL, "install.sh")))
        self.write(os.path.join(canonical, "scripts", "self_check.py"), "def no_render():\n    return ''\n")
        findings = self.findings(canonical_dir=canonical)
        self.assertTrue(any("has no workflow_text function" in item[3] for item in findings), findings)

    def test_clones_mode_checks_every_contract_repo(self):
        clones = os.path.join(self.work, "clones")
        shutil.copytree(ALPHA, os.path.join(clones, "Alpha"))
        shutil.copytree(BETA, os.path.join(clones, "Beta"))
        findings = csd.check_clones(
            ALPHA, clones, repo_name="", table_path=TABLE, canonical_dir=CANONICAL,
            contract_path=CONTRACT,
        )
        labels = {item[0] for item in findings}
        self.assertIn("KingVacua/Beta/hooks/pre-push-audit.sh", labels)
        self.assertIn("KingVacua/Beta/install.sh", labels)
        self.assertFalse(any(label.startswith("KingVacua/Alpha/") for label in labels), findings)

    def test_crash_is_reported_as_a_p57_finding(self):
        line = csd.failed(RuntimeError("boom"))
        self.assertIn("checker:1: P57", line)
        self.assertIn("the check itself failed", line)
        self.assertIn("K-73", line)

    def test_shipped_table_lists_every_shared_file_and_canonical_repo_matches(self):
        table = os.path.join(ROOT, "config", "shared-files.json")
        contract = os.path.join(ROOT, "contract", "contract.json")
        with open(table, encoding="utf-8") as handle:
            data = json.load(handle)
        entries, canonical_repo, findings = csd.load_table(table, csd.load_contract(contract)[0])
        self.assertEqual(findings, [])
        self.assertEqual(canonical_repo, "KingVacua/pre-push-audit")
        by_name = {entry["name"]: entry for entry in entries}
        expected = {
            "pre-push-hook": (18, "hooks/pre-push-audit.sh"),
            "installer": (18, "install.sh"),
            "config-example": (18, ".pre-push-audit.conf.example"),
            "workflow-checker": (4, "scripts/check_workflows.py"),
            "template-checker": (4, ".github/self-check/check_template.py"),
            "self-check-script": (7, "scripts/self_check.py"),
            "heal-script": (8, "scripts/heal_missed_schedules.py"),
            "heal-workflow": (8, ".github/workflows/heal-schedules.yml"),
            "self-check-workflow": (7, ".github/workflows/self-check.yml"),
            "self-check-template-workflow": (4, ".github/workflows/self-check-template.yml"),
            "alert-guard-script": (18, "scripts/alert_guard.py"),
            "alert-guard-workflow": (18, ".github/workflows/alert-guard.yml"),
            "heal-backstop-workflow": (4, "templates/heal-backstop.yml"),
            "heal-backstop-script": (4, "scripts/dispatch_heal_schedule.py"),
            "github-request": (4, "scripts/github_request.py"),
        }
        self.assertEqual(set(by_name), set(expected))
        for name, (count, canonical) in expected.items():
            self.assertEqual(len(by_name[name]["repos"]), count, name)
            self.assertEqual(by_name[name]["canonical"], canonical, name)
        self.assertEqual(
            csd.check_findings(
                ROOT, "KingVacua/pre-push-audit", table_path=table,
                canonical_dir=ROOT, contract_path=contract,
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
