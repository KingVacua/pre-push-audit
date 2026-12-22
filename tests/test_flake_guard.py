"""Tests for rule P68 (flake ledger guard, K-76)."""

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
import check_flake_guard as cfg  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"

FLAKE_WORKFLOW = """\
# Purpose: Weekly flake ledger for same-commit red-then-green runs.
# State: live
name: flake ledger
on:
  schedule:
    - cron: '05 10 * * 2'
  workflow_dispatch:
permissions: {}
jobs:
  ledger:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - name: Record flakes for every repository
        run: |-
          python3 scripts/flake_ledger.py \\
            --all-repos \\
            --contract contract/contract.json \\
            --ledger plans/knowledge/flakes.json
"""

FLAKE_SCRIPT = """\
#!/usr/bin/env python3
def main():
    return 0
"""

FLAKE_LEDGER = """\
{
  "schema_version": 1,
  "flakes": [
    {
      "repo": "KingVacua/pre-push-audit",
      "commit": "064de472d4e4855d24eac2c73fbec4981c432534",
      "workflow": "workflow checker",
      "status": "open"
    }
  ]
}
"""


class FlakeGuardP68Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write("contract/contract.json", '{"repos": {"KingVacua/pre-push-audit": {}}}\n')
        self.write("scripts/flake_ledger.py", FLAKE_SCRIPT)
        self.write("plans/knowledge/flakes.json", FLAKE_LEDGER)
        self.write(".github/workflows/flake-ledger.yml", FLAKE_WORKFLOW)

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
                os.path.join(SCRIPTS, "check_flake_guard.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_missing_flake_workflow_fails_p68(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "flake-ledger.yml"))
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/flake-ledger.yml")
        self.assertEqual(line, 1)
        self.assertIn("workflow is missing", message)
        self.assertIn("K-76", message)

    def test_missing_flake_script_fails_p68(self):
        os.remove(os.path.join(self.root, "scripts", "flake_ledger.py"))
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/scripts/flake_ledger.py")
        self.assertEqual(line, 1)
        self.assertIn("script is missing", message)
        self.assertIn("K-76", message)

    def test_missing_flake_ledger_fails_p68(self):
        os.remove(os.path.join(self.root, "plans", "knowledge", "flakes.json"))
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/plans/knowledge/flakes.json")
        self.assertEqual(line, 1)
        self.assertIn("ledger is missing", message)
        self.assertIn("K-76", message)

    def test_invalid_flake_ledger_fails_p68(self):
        self.write("plans/knowledge/flakes.json", '{\n  "flakes": [\n')
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/plans/knowledge/flakes.json")
        self.assertGreaterEqual(line, 1)
        self.assertIn("not valid JSON", message)
        self.assertIn("K-76", message)

    def test_ledger_without_flakes_list_fails_p68(self):
        self.write("plans/knowledge/flakes.json", '{"schema_version": 1}\n')
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/plans/knowledge/flakes.json")
        self.assertEqual(line, 1)
        self.assertIn("must be a JSON object with a flakes list", message)
        self.assertIn("K-76", message)

    def test_missing_schedule_trigger_fails_p68(self):
        text = FLAKE_WORKFLOW.replace(
            "  schedule:\n    - cron: '05 10 * * 2'\n", ""
        )
        self.write(".github/workflows/flake-ledger.yml", text)
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/flake-ledger.yml")
        self.assertEqual(line, 4)
        self.assertIn("no schedule trigger", message)
        self.assertIn("K-76", message)

    def test_missing_flake_invocation_fails_p68(self):
        text = FLAKE_WORKFLOW.replace(
            "          python3 scripts/flake_ledger.py \\\n"
            "            --all-repos \\\n"
            "            --contract contract/contract.json \\\n"
            "            --ledger plans/knowledge/flakes.json\n",
            "          echo no flake ledger\n",
        )
        self.write(".github/workflows/flake-ledger.yml", text)
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/flake-ledger.yml")
        self.assertGreaterEqual(line, 1)
        self.assertIn("does not run scripts/flake_ledger.py", message)
        self.assertIn("K-76", message)

    def test_missing_all_repos_flag_fails_p68(self):
        self.write(
            ".github/workflows/flake-ledger.yml",
            FLAKE_WORKFLOW.replace("            --all-repos \\\n", ""),
        )
        findings = cfg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P68")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/flake-ledger.yml")
        self.assertIn("without --all-repos", message)
        self.assertIn("K-76", message)
        self.assertGreaterEqual(line, 1)

    def test_clean_flake_setup_passes_p68(self):
        self.assertEqual(cfg.check_findings(self.root, CANONICAL), [])

    def test_checkout_without_contract_is_skipped(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "flake-ledger.yml"))
        os.remove(os.path.join(self.root, "scripts", "flake_ledger.py"))
        os.remove(os.path.join(self.root, "plans", "knowledge", "flakes.json"))
        os.remove(os.path.join(self.root, "contract", "contract.json"))
        self.assertEqual(cfg.check_findings(self.root, "KingVacua/Orca"), [])

    def test_cli_catches_bad_workflow_and_prints_zero_on_clean(self):
        self.write(
            ".github/workflows/flake-ledger.yml",
            FLAKE_WORKFLOW.replace(
                "  schedule:\n    - cron: '05 10 * * 2'\n", ""
            ),
        )
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P68 ", bad.stdout)
        self.assertIn("no schedule trigger", bad.stdout)
        self.assertIn("K-76", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(".github/workflows/flake-ledger.yml", FLAKE_WORKFLOW)
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p68(self):
        self.assertIn(("P68", "check_flake_guard.py"), check_all.RULE_SCRIPTS)
        os.remove(os.path.join(self.root, "plans", "knowledge", "flakes.json"))
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P68" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
