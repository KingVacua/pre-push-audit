"""Tests for rule P112: the bridge smoke test waits for readiness and reports the response."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "bridge_ready")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_bridge_ready_guard as guard  # noqa: E402

WORKFLOW = ".github/workflows/book-vacua-bridge-tests.yml"
SMOKE = "projects/BOOK-VACUA/bridge/smoke.py"
SERVER = "projects/BOOK-VACUA/bridge/server.py"
OTHER_WORKFLOW = ".github/workflows/other.yml"
REPO = "KingVacua/VacuaInterval"


class BridgeReadyP112Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.copy_from(os.path.join(FIXTURES, "correct_workflow.yml"), WORKFLOW)
        self.copy_from(os.path.join(FIXTURES, "correct_smoke.py"), SMOKE)
        self.copy_from(os.path.join(FIXTURES, "correct_server.py"), SERVER)
        self.copy_from(os.path.join(FIXTURES, "plain_workflow.yml"), OTHER_WORKFLOW)

    def copy_from(self, source, rel):
        target = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def path_of(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def use_file(self, name, rel):
        self.copy_from(os.path.join(FIXTURES, name), rel)

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_bridge_ready_guard.py"),
                self.root,
                "--repo-name",
                REPO,
            ],
            capture_output=True,
            text=True,
        )

    def test_correct_bridge_files_pass_p112(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])
        self.assertEqual(guard.check(self.root, REPO), [])

    def test_other_workflow_is_ignored_p112(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_missing_bridge_core_fixture_fails_p112(self):
        self.use_file("missing_bridge_core.yml", WORKFLOW)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P112")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("bridge_core.py", message)
        self.assertIn("before", message)
        self.assertIn("K-61", message)

    def test_wrong_order_fixture_fails_p112(self):
        self.use_file("wrong_order.yml", WORKFLOW)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P112")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("runs `smoke.py` before `bridge_core.py`", message)
        self.assertIn("K-61", message)

    def test_no_ready_endpoint_fixture_fails_p112(self):
        self.use_file("no_ready_endpoint.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P112")
        self.assertEqual(rel, REPO + "/" + SMOKE)
        self.assertIn("never calls `/readyz`", message)
        self.assertIn("K-61", message)

    def test_probe_before_ready_fixture_fails_p112(self):
        self.use_file("probe_before_ready.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("before checking `/readyz`" in item[3] for item in findings), findings
        )
        self.assertTrue(all(item[2] == "P112" and "K-61" in item[3] for item in findings))

    def test_no_wait_fixture_fails_p112(self):
        self.use_file("no_wait.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P112")
        self.assertEqual(rel, REPO + "/" + SMOKE)
        self.assertIn("no bounded wait loop", message)
        self.assertIn("K-61", message)

    def test_no_start_fixture_fails_p112(self):
        self.use_file("no_start.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("does not start the bridge" in item[3] for item in findings), findings
        )

    def test_accepts_any_status_fixture_fails_p112(self):
        self.use_file("accepts_any_status.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P112")
        self.assertEqual(rel, REPO + "/" + SMOKE)
        self.assertIn("does not require HTTP status 200", message)
        self.assertIn("K-61", message)

    def test_accepts_any_body_fixture_fails_p112(self):
        self.use_file("accepts_any_body.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P112")
        self.assertEqual(rel, REPO + "/" + SMOKE)
        self.assertIn("does not require JSON status `ready`", message)
        self.assertIn("K-61", message)

    def test_generic_raise_fixture_fails_p112(self):
        self.use_file("generic_raise.py", SMOKE)
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("does not raise a RuntimeError before the probe" in item[3] for item in findings),
            findings,
        )

    def test_server_always_ready_fixture_fails_p112(self):
        self.use_file("server_always_ready.py", SERVER)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 2, findings)
        self.assertTrue(all(item[2] == "P112" and "K-61" in item[3] for item in findings))
        self.assertTrue(
            any("does not return status `ready` only when readiness passes" in item[3] for item in findings),
            findings,
        )
        self.assertTrue(
            any("does not return HTTP 200 only when readiness passes" in item[3] for item in findings),
            findings,
        )

    def test_server_200_not_ready_fixture_fails_p112(self):
        self.use_file("server_200_not_ready.py", SERVER)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("does not return HTTP 200 only when readiness passes", findings[0][3])

    def test_server_503_ready_fixture_fails_p112(self):
        self.use_file("server_503_ready.py", SERVER)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("does not return HTTP 200 only when readiness passes", findings[0][3])

    def test_server_missing_readyz_fixture_fails_p112(self):
        self.use_file("server_missing_readyz.py", SERVER)
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("no `/readyz` endpoint", findings[0][3])

    def test_missing_files_on_canonical_fail_p112(self):
        for rel, needle in (
            (WORKFLOW, "bridge smoke workflow is missing"),
            (SMOKE, "bridge smoke script is missing"),
            (SERVER, "bridge server is missing"),
        ):
            with self.subTest(rel=rel):
                saved = self.path_of(rel)
                backup = saved + ".bak"
                os.replace(saved, backup)
                try:
                    findings = guard.check_findings(self.root, REPO)
                    self.assertEqual(len(findings), 1, findings)
                    self.assertIn(needle, findings[0][3])
                    self.assertIn("K-61", findings[0][3])
                finally:
                    os.replace(backup, saved)

    def test_unreadable_files_fail_loud_p112(self):
        for rel in (WORKFLOW, SMOKE, SERVER):
            with self.subTest(rel=rel):
                saved = self.path_of(rel)
                with open(saved, "rb") as handle:
                    original = handle.read()
                try:
                    with open(saved, "wb") as handle:
                        handle.write(b"\xff\xfe broken bytes")
                    findings = guard.check_findings(self.root, REPO)
                    self.assertEqual(len(findings), 1, findings)
                    self.assertEqual(findings[0][0], REPO + "/" + rel)
                    self.assertTrue(
                        "cannot be read" in findings[0][3]
                        or "not valid UTF-8" in findings[0][3],
                        findings[0][3],
                    )
                    self.assertIn("K-61", findings[0][3])
                finally:
                    with open(saved, "wb") as handle:
                        handle.write(original)

    def test_malformed_files_fail_loud_p112(self):
        for rel, bad in (
            (WORKFLOW, "jobs: [unterminated\n"),
            (SMOKE, "def main(:\n"),
            (SERVER, "def ready(:\n"),
        ):
            with self.subTest(rel=rel):
                saved = self.path_of(rel)
                with open(saved, "rb") as handle:
                    original = handle.read()
                try:
                    with open(saved, "w", encoding="utf-8") as handle:
                        handle.write(bad)
                    findings = guard.check_findings(self.root, REPO)
                    self.assertTrue(findings, findings)
                    self.assertTrue(
                        any(
                            item[0] == REPO + "/" + rel
                            and ("cannot be parsed" in item[3] or "cannot be checked" in item[3])
                            and "K-61" in item[3]
                            for item in findings
                        ),
                        findings,
                    )
                finally:
                    with open(saved, "wb") as handle:
                        handle.write(original)

    def test_other_repo_without_bridge_files_is_skipped_p112(self):
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        self.assertEqual(guard.check_findings(empty, "KingVacua/other"), [])

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        self.use_file("probe_before_ready.py", SMOKE)
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P112 ", bad.stdout)
        self.assertIn("K-61", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.use_file("correct_smoke.py", SMOKE)
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p112(self):
        self.assertIn(("P112", "check_bridge_ready_guard.py"), check_all.RULE_SCRIPTS)
        self.use_file("accepts_any_body.py", SMOKE)
        findings = check_all.check_repo(
            self.root,
            REPO,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P112" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
