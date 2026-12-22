"""Tests for rule P72 (Godot GDScript style gate, K-65)."""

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
import check_gdscript_gate as cgg  # noqa: E402

RIFT = "KingVacua/VacuaInterval-RiftWardens"
WORKFLOW_TEXT = '''name: godot
on:
  push:
  pull_request:
jobs:
  gdscript:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/setup-python@0b93645e9fea7318ecaed2b359559ac225c90a2b
      - name: Install gdtoolkit
        run: pip install "gdtoolkit==4.3.4"
      - name: Syntax check (blocking)
        run: |
          files=$(git ls-files 'game/*.gd')
          gdparse $files
      - name: Lint (advisory)
        continue-on-error: true
        run: gdlint game
      - name: Format check (advisory)
        continue-on-error: true
        run: gdformat --check game
  headless:
    runs-on: ubuntu-latest
    steps:
      - run: godot --headless --path game --script res://tests/play_through_check.gd
'''


class GdscriptGateP72Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write(cgg.WORKFLOW_REL, WORKFLOW_TEXT)
        self.write("game/main.gd", "extends Node\n")
        self.write("game/tests/play_through_check.gd", "extends SceneTree\n")

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self, repo_name=RIFT):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_gdscript_gate.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_clean_godot_setup_passes_p72(self):
        self.assertEqual(cgg.check_findings(self.root, RIFT), [])

    def test_checkout_without_godot_workflow_is_skipped(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "godot.yml"))
        self.assertEqual(cgg.check_findings(self.root, "KingVacua/pre-push-audit"), [])

    def test_missing_gdscript_job_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("  gdscript:\n", "  other:\n"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("no gdscript job", message)
        self.assertIn("K-65", message)

    def test_missing_gdtoolkit_pin_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace('"gdtoolkit==4.3.4"', "gdtoolkit"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("pin an exact gdtoolkit==X.Y.Z", message)
        self.assertIn("K-65", message)

    def test_missing_gdparse_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("          gdparse $files\n", "          echo skip\n"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("does not run gdparse", message)
        self.assertIn("K-65", message)

    def test_advisory_gdparse_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace(
                "      - name: Syntax check (blocking)\n        run: |",
                "      - name: Syntax check (blocking)\n        continue-on-error: true\n        run: |",
            ),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("made gdparse advisory", message)
        self.assertIn("K-65", message)

    def test_missing_gdlint_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("        run: gdlint game\n", "        run: \"true\"\n"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("does not run gdlint", message)
        self.assertIn("K-65", message)

    def test_gdlint_without_game_target_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("        run: gdlint game\n", "        run: gdlint .\n"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("without the game target", message)
        self.assertIn("K-65", message)

    def test_gdformat_without_check_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("        run: gdformat --check game\n", "        run: gdformat game\n"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("without --check", message)
        self.assertIn("K-65", message)

    def test_missing_gdformat_fails_p72(self):
        self.write(
            cgg.WORKFLOW_REL,
            WORKFLOW_TEXT.replace("        run: gdformat --check game\n", "        run: \"true\"\n"),
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("does not run gdformat", message)
        self.assertIn("K-65", message)

    def test_missing_named_test_script_fails_p72(self):
        os.remove(
            os.path.join(self.root, "game", "tests", "play_through_check.gd")
        )
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertEqual(rel, RIFT + "/" + cgg.WORKFLOW_REL)
        self.assertIn("res://tests/play_through_check.gd", message)
        self.assertIn("is missing", message)
        self.assertIn("K-65", message)

    def test_empty_named_test_script_fails_p72(self):
        self.write("game/tests/play_through_check.gd", "")
        findings = cgg.check_findings(self.root, RIFT)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P72")
        self.assertIn("is empty", message)
        self.assertIn("K-65", message)

    def test_malformed_workflow_yaml_is_skipped_for_p43(self):
        self.write(cgg.WORKFLOW_REL, "name: godot\non: [\n")
        self.assertEqual(cgg.check_findings(self.root, RIFT), [])

    def test_cli_catches_bad_workflow_and_prints_zero_on_clean(self):
        rel = cgg.WORKFLOW_REL
        good = WORKFLOW_TEXT
        self.write(rel, good.replace("        run: gdlint game\n", "        run: \"true\"\n"))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P72 ", bad.stdout)
        self.assertIn("gdlint", bad.stdout)
        self.assertIn("K-65", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(rel, good)
        clean = self.run_cli()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertEqual(clean.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p72(self):
        self.assertIn(("P72", "check_gdscript_gate.py"), check_all.RULE_SCRIPTS)
        os.remove(os.path.join(self.root, "game", "tests", "play_through_check.gd"))
        findings = check_all.check_repo(
            self.root,
            RIFT,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P72" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
