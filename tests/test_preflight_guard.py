"""Tests for rule P67 (pre-merge preflight guard, K-78)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_preflight_guard as cpg  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"

PREFLIGHT_WORKFLOW = """\
# Purpose: Check every open pull request before merge.
# State: live
name: pr preflight
on:
  schedule:
    - cron: '56 */6 * * *'
  workflow_dispatch:
permissions: {}
jobs:
  preflight:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - name: Check open PRs
        run: |-
          python3 scripts/pr_preflight.py \\
            --all-repos \\
            --contract contract/contract.json
"""

PREFLIGHT_SCRIPT = """\
#!/usr/bin/env python3
def main():
    return 0
"""


class PreflightGuardP67Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.write("contract/contract.json", '{"repos": {"KingVacua/pre-push-audit": {}}}\n')
        self.write("scripts/pr_preflight.py", PREFLIGHT_SCRIPT)
        self.write(".github/workflows/pr-preflight.yml", PREFLIGHT_WORKFLOW)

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
                os.path.join(SCRIPTS, "check_preflight_guard.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_missing_preflight_workflow_fails_p67(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "pr-preflight.yml"))
        findings = cpg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P67")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/pr-preflight.yml")
        self.assertEqual(line, 1)
        self.assertIn("workflow is missing", message)
        self.assertIn("K-78", message)

    def test_missing_preflight_script_fails_p67(self):
        os.remove(os.path.join(self.root, "scripts", "pr_preflight.py"))
        findings = cpg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P67")
        self.assertEqual(rel, CANONICAL + "/scripts/pr_preflight.py")
        self.assertEqual(line, 1)
        self.assertIn("script is missing", message)
        self.assertIn("K-78", message)

    def test_missing_schedule_trigger_fails_p67(self):
        text = PREFLIGHT_WORKFLOW.replace(
            "  schedule:\n    - cron: '56 */6 * * *'\n", ""
        )
        self.write(".github/workflows/pr-preflight.yml", text)
        findings = cpg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P67")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/pr-preflight.yml")
        self.assertEqual(line, 4)
        self.assertIn("no schedule trigger", message)
        self.assertIn("K-78", message)

    def test_missing_preflight_invocation_fails_p67(self):
        text = PREFLIGHT_WORKFLOW.replace(
            "          python3 scripts/pr_preflight.py \\\n"
            "            --all-repos \\\n"
            "            --contract contract/contract.json\n",
            "          echo no preflight\n",
        )
        self.write(".github/workflows/pr-preflight.yml", text)
        findings = cpg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P67")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/pr-preflight.yml")
        self.assertGreaterEqual(line, 1)
        self.assertIn("does not run scripts/pr_preflight.py", message)
        self.assertIn("K-78", message)

    def test_missing_all_repos_flag_fails_p67(self):
        self.write(
            ".github/workflows/pr-preflight.yml",
            PREFLIGHT_WORKFLOW.replace("            --all-repos \\\n", ""),
        )
        findings = cpg.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P67")
        self.assertEqual(rel, CANONICAL + "/.github/workflows/pr-preflight.yml")
        self.assertIn("without --all-repos", message)
        self.assertIn("K-78", message)
        self.assertGreaterEqual(line, 1)

    def test_clean_preflight_passes_p67(self):
        self.assertEqual(cpg.check_findings(self.root, CANONICAL), [])

    def test_noncanonical_repo_without_contract_is_skipped(self):
        os.remove(os.path.join(self.root, ".github", "workflows", "pr-preflight.yml"))
        os.remove(os.path.join(self.root, "scripts", "pr_preflight.py"))
        os.remove(os.path.join(self.root, "contract", "contract.json"))
        self.assertEqual(cpg.check_findings(self.root, "KingVacua/Orca"), [])

    def test_cli_catches_bad_workflow_and_prints_zero_on_clean(self):
        self.write(
            ".github/workflows/pr-preflight.yml",
            PREFLIGHT_WORKFLOW.replace(
                "  schedule:\n    - cron: '56 */6 * * *'\n", ""
            ),
        )
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P67 ", bad.stdout)
        self.assertIn("no schedule trigger", bad.stdout)
        self.assertIn("K-78", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.write(".github/workflows/pr-preflight.yml", PREFLIGHT_WORKFLOW)
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p67(self):
        self.assertIn(("P67", "check_preflight_guard.py"), check_all.RULE_SCRIPTS)
        os.remove(os.path.join(self.root, ".github", "workflows", "pr-preflight.yml"))
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P67" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
