"""Tests for rule P65: every contract repo at every shared path, not only listed repos."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "shared_files")
sys.path.insert(0, SCRIPTS)

import check_shared_drift as csd  # noqa: E402

CANONICAL = os.path.join(FIXTURES, "canonical")
TABLE = os.path.join(FIXTURES, "table.json")
ALPHA = os.path.join(FIXTURES, "repos", "Alpha")
BETA = os.path.join(FIXTURES, "repos", "Beta")


class SharedDriftP65Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = self.temp.name
        self.clones = os.path.join(self.work, "clones")
        os.makedirs(self.clones)
        self.contract = os.path.join(self.work, "contract.json")
        with open(self.contract, "w", encoding="utf-8") as handle:
            handle.write(
                '{"repos": {"KingVacua/Alpha": {}, "KingVacua/Beta": {}}}\n'
            )
        shutil.copytree(ALPHA, os.path.join(self.clones, "Alpha"))
        shutil.copytree(BETA, os.path.join(self.clones, "Beta"))

    def tearDown(self):
        self.temp.cleanup()

    def clean_beta(self):
        beta = os.path.join(self.clones, "Beta")
        os.remove(os.path.join(beta, "hooks", "pre-push-audit.sh"))
        with open(os.path.join(CANONICAL, "install.sh"), "rb") as handle:
            data = handle.read()
        with open(os.path.join(beta, "install.sh"), "wb") as handle:
            handle.write(data)

    def p65(self):
        return csd.check_p65_clones(
            CANONICAL,
            self.clones,
            table_path=TABLE,
            canonical_dir=CANONICAL,
            contract_path=self.contract,
        )

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_shared_drift.py"),
                CANONICAL,
                "--clones",
                self.clones,
                "--table",
                TABLE,
                "--canonical-dir",
                CANONICAL,
                "--contract",
                self.contract,
                "--p65",
            ],
            capture_output=True,
            text=True,
        )

    def test_differing_copy_fails_p65_with_repo_path_and_byte_difference(self):
        self.clean_beta()
        alpha = os.path.join(self.clones, "Alpha")
        changed = b"#!/bin/sh\n# Changed installer.\nexit 0\n"
        with open(os.path.join(alpha, "install.sh"), "wb") as handle:
            handle.write(changed)
        findings, repos, copies = self.p65()
        self.assertEqual(repos, 2)
        self.assertEqual(copies, 6)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P65")
        self.assertEqual(rel, "KingVacua/Alpha/install.sh")
        self.assertGreaterEqual(line, 1)
        self.assertIn("KingVacua/Alpha install.sh", message)
        self.assertIn("differs from canonical", message)
        self.assertIn("bytes here", message)
        self.assertIn("bytes there", message)
        with open(os.path.join(CANONICAL, "install.sh"), "rb") as handle:
            canonical = handle.read()
        difference = abs(len(changed) - len(canonical))
        self.assertIn("by %d bytes" % difference, message)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        self.assertTrue(any(": P65 " in line for line in lines), result.stdout)
        self.assertEqual(lines[-1], "drift (2 repos, 6 copies, 1 drift)")

    def test_unlisted_repo_at_shared_path_fails_p65(self):
        findings, repos, copies = self.p65()
        self.assertEqual(repos, 2)
        self.assertEqual(copies, 6)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P65")
        self.assertEqual(rel, "KingVacua/Beta/hooks/pre-push-audit.sh")
        self.assertEqual(line, 1)
        self.assertIn("KingVacua/Beta", message)
        self.assertIn("hooks/pre-push-audit.sh", message)
        self.assertIn("does not list KingVacua/Beta", message)

    def test_templated_carrier_that_renders_wrong_fails_p65(self):
        self.clean_beta()
        workflow = os.path.join(
            self.clones, "Alpha", ".github", "workflows", "self-check.yml"
        )
        with open(workflow, "a", encoding="utf-8") as handle:
            handle.write("# local edit\n")
        findings, repos, copies = self.p65()
        self.assertEqual(repos, 2)
        self.assertEqual(copies, 6)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P65")
        self.assertEqual(
            rel, "KingVacua/Alpha/.github/workflows/self-check.yml"
        )
        self.assertGreaterEqual(line, 1)
        self.assertIn("does not match the render from scripts/self_check.py", message)
        self.assertIn("bytes here", message)
        self.assertIn("bytes rendered", message)

    def test_clean_clones_print_ok_summary_line(self):
        self.clean_beta()
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.strip(), "ok (2 repos, 6 copies, 0 drift)"
        )


if __name__ == "__main__":
    unittest.main()
