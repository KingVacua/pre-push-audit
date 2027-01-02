"""Tests for rule P108: launch-gated scheduled workflows need one shared skip gate."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "launch_gate")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_launch_gate as guard  # noqa: E402

GATED_REPO = "KingVacua/vacua-site"
HELPER = "scripts/launch_gate.py"
WORKFLOW = ".github/workflows/fixture.yml"
PLAIN_WORKFLOW = ".github/workflows/plain.yml"


class LaunchGateP108Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.base()

    def write(self, rel, text, binary=False):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = "wb" if binary else "w"
        with open(path, mode) as handle:
            if binary:
                handle.write(text)
            else:
                handle.write(text)
        return path

    def copy_from(self, source, rel):
        target = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def base(self):
        self.copy_from(os.path.join(FIXTURES, "launch_gate.py"), HELPER)
        self.copy_from(os.path.join(FIXTURES, "correct_workflow.yml"), WORKFLOW)
        self.copy_from(os.path.join(FIXTURES, "plain_scheduled.yml"), PLAIN_WORKFLOW)

    def use_helper(self, name):
        self.copy_from(os.path.join(FIXTURES, name), HELPER)

    def use_workflow(self, name):
        self.copy_from(os.path.join(FIXTURES, name), WORKFLOW)

    def run_cli(self, repo_name=GATED_REPO):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_launch_gate.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_correct_workflow_passes_p108(self):
        self.assertEqual(guard.check_findings(self.root, GATED_REPO), [])
        self.assertEqual(guard.check(self.root, GATED_REPO), [])

    def test_plain_scheduled_workflow_without_launch_values_passes_p108(self):
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertFalse(
            any("plain.yml" in item[0] for item in findings),
            findings,
        )

    def test_missing_value_not_named_fixture_fails_p108(self):
        self.use_helper("launch_gate_missing_value_not_named.py")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any(
                "missing value is not named in the skip line" in item[3]
                and "FIXTURE_TOKEN" in item[3]
                and "K-87" in item[3]
                for item in findings
            ),
            findings,
        )

    def test_skip_while_all_values_set_fixture_fails_p108(self):
        self.use_helper("launch_gate_skips_when_all_set.py")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any(
                "skip line is written while every value is set" in item[3]
                and "fixture run" in item[3]
                and "K-87" in item[3]
                for item in findings
            ),
            findings,
        )

    def test_network_before_gate_fixture_fails_p108(self):
        self.use_workflow("network_before_gate.yml")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P108")
        self.assertEqual(rel, GATED_REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("network work before the gate", message)
        self.assertIn("Network before the gate", message)
        self.assertIn("K-87", message)

    def test_unguarded_dependent_step_fixture_fails_p108(self):
        self.use_workflow("unguarded_step.yml")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P108")
        self.assertEqual(rel, GATED_REPO + "/" + WORKFLOW)
        self.assertIn("unguarded dependent step", message)
        self.assertIn("Do the work", message)
        self.assertIn("steps.launch_gate.outputs.ready == 'true'", message)
        self.assertIn("K-87", message)

    def test_no_skip_step_fixture_fails_p108(self):
        self.use_workflow("no_gate.yml")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P108")
        self.assertEqual(rel, GATED_REPO + "/" + WORKFLOW)
        self.assertIn("gated workflow has no skip step", message)
        self.assertIn("job `run`", message)
        self.assertIn("K-87", message)

    def test_unnamed_launch_value_fixture_fails_p108(self):
        self.use_workflow("unnamed_value.yml")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("missing value is not named", findings[0][3])
        self.assertIn("FIXTURE_EXTRA_TOKEN", findings[0][3])

    def test_construction_flag_in_guarded_step_passes_p108(self):
        workflow = os.path.join(self.root, *WORKFLOW.split("/"))
        with open(workflow, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace(
            "          FIXTURE_TOKEN: ${{ secrets.FIXTURE_TOKEN }}\n        run: python3 scripts/fixture_work.py",
            "          FIXTURE_TOKEN: ${{ secrets.FIXTURE_TOKEN }}\n"
            "          VACUA_CONSTRUCTION: ${{ vars.VACUA_CONSTRUCTION }}\n"
            "        run: python3 scripts/fixture_work.py",
        )
        with open(workflow, "w", encoding="utf-8") as handle:
            handle.write(text)
        self.assertEqual(guard.check_findings(self.root, GATED_REPO), [])

    def test_payment_link_guard_without_gate_passes_p108(self):
        self.write(
            "/".join([".github", "workflows", "payment-links-check.yml"]),
            "name: payment links check\n"
            "on:\n  schedule:\n    - cron: \"49 18 * * 1\"\n  workflow_dispatch:\n\n"
            "permissions: {}\n\nconcurrency:\n  group: payment-links-${{ github.ref }}\n  cancel-in-progress: false\n\n"
            "jobs:\n  check:\n    runs-on: ubuntu-24.04\n    timeout-minutes: 10\n"
            "    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
            "      - name: Check links\n        env:\n"
            "          VACUA_PAYPAL_LINK: ${{ vars.VACUA_PAYPAL_LINK }}\n"
            "          VACUA_SQUARE_LINK: ${{ vars.VACUA_SQUARE_LINK }}\n"
            "        run: python3 scripts/payment_links_check.py\n",
        )
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertFalse(any("payment-links-check.yml" in item[0] for item in findings), findings)

    def test_gate_not_reading_a_needed_value_fails_p108(self):
        path = os.path.join(self.root, *WORKFLOW.split("/"))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        old = (
            "          FIXTURE_URL: ${{ vars.FIXTURE_URL }}\n"
            "          FIXTURE_TOKEN: ${{ secrets.FIXTURE_TOKEN }}\n"
            '        run: python3 scripts/launch_gate.py "fixture run"'
        )
        new = (
            "          FIXTURE_URL: ${{ vars.FIXTURE_URL }}\n"
            '        run: python3 scripts/launch_gate.py "fixture run"'
        )
        self.assertIn(old, text)
        self.write(WORKFLOW, text.replace(old, new))
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("does not read FIXTURE_TOKEN", findings[0][3])

    def test_helper_with_network_import_fails_p108(self):
        path = os.path.join(self.root, *HELPER.split("/"))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.write(HELPER, text.replace("import os\n", "import os\nimport socket\n"))
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(
            any(
                "imports socket" in item[3] and "no network call" in item[3]
                for item in findings
            ),
            findings,
        )

    def test_repository_without_launch_gate_is_skipped_p108(self):
        os.remove(os.path.join(self.root, *HELPER.split("/")))
        os.remove(os.path.join(self.root, *WORKFLOW.split("/")))
        findings = guard.check_findings(self.root, "KingVacua/Orca")
        self.assertEqual(findings, [])

    def test_canonical_repo_without_helper_fails_loud_p108(self):
        os.remove(os.path.join(self.root, *HELPER.split("/")))
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(findings, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P108")
        self.assertEqual(rel, GATED_REPO + "/" + HELPER)
        self.assertEqual(line, 1)
        self.assertIn("is missing", message)
        self.assertIn("K-87", message)

    def test_unreadable_workflow_fails_loud_p108(self):
        self.write(WORKFLOW, b"\xff\xfe broken bytes", binary=True)
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P108")
        self.assertEqual(rel, GATED_REPO + "/" + WORKFLOW)
        self.assertEqual(line, 1)
        self.assertIn("cannot be checked", message)
        self.assertIn("K-87", message)

    def test_malformed_workflow_fails_loud_p108(self):
        self.write(WORKFLOW, "name: fixture run\non: [\n")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be parsed" in item[3] and "K-87" in item[3] for item in findings),
            findings,
        )

    def test_malformed_helper_fails_loud_p108(self):
        self.write(HELPER, "def (\n")
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be parsed" in item[3] and "K-87" in item[3] for item in findings),
            findings,
        )

    def test_missing_catalogued_workflow_fails_p108(self):
        os.remove(os.path.join(self.root, *WORKFLOW.split("/")))
        findings = guard.check_findings(self.root, GATED_REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any(
                "catalog lists `fixture run`" in item[3]
                and "fixture.yml is missing" in item[3]
                for item in findings
            ),
            findings,
        )

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        self.use_workflow("no_gate.yml")
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P108 ", bad.stdout)
        self.assertIn("K-87", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.use_workflow("correct_workflow.yml")
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p108(self):
        self.assertIn(("P108", "check_launch_gate.py"), check_all.RULE_SCRIPTS)
        self.use_workflow("no_gate.yml")
        findings = check_all.check_repo(
            self.root,
            GATED_REPO,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P108" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
