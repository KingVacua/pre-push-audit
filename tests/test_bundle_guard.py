"""Tests for rule P110: a git bundle fetch must build and verify the bundle."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "bundle_guard")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_bundle_guard as guard  # noqa: E402

WORKFLOW = ".github/workflows/apply.yml"
PLAIN_WORKFLOW = ".github/workflows/build.yml"
REPO = "KingVacua/pre-push-audit"


class BundleP110Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.copy_from(os.path.join(FIXTURES, "correct_workflow.yml"), WORKFLOW)
        self.copy_from(os.path.join(FIXTURES, "plain_workflow.yml"), PLAIN_WORKFLOW)
        for folder in ("p50-parts", "empty-parts"):
            shutil.copytree(
                os.path.join(FIXTURES, folder),
                os.path.join(self.root, folder),
            )

    def copy_from(self, source, rel):
        target = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def use_workflow(self, name):
        self.copy_from(os.path.join(FIXTURES, name), WORKFLOW)

    def workflow_path(self):
        return os.path.join(self.root, *WORKFLOW.split("/"))

    def workflow_text(self):
        with open(self.workflow_path(), encoding="utf-8") as handle:
            return handle.read()

    def write_workflow(self, text):
        with open(self.workflow_path(), "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_bundle_guard.py"),
                self.root,
                "--repo-name",
                REPO,
            ],
            capture_output=True,
            text=True,
        )

    def test_correct_workflow_passes_p110(self):
        self.assertEqual(guard.check_findings(self.root, REPO), [])
        self.assertEqual(guard.check(self.root, REPO), [])

    def test_plain_workflow_without_bundle_passes_p110(self):
        findings = guard.check_findings(self.root, REPO)
        self.assertFalse(
            any("build.yml" in item[0] for item in findings),
            findings,
        )

    def test_missing_build_fixture_fails_p110(self):
        self.use_workflow("missing_build.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertGreater(line, 1)
        self.assertIn("without building it in the same job", message)
        self.assertIn("/tmp/p50.bundle", message)
        self.assertIn("K-63", message)

    def test_missing_verify_fixture_fails_p110(self):
        self.use_workflow("missing_verify.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("never runs `git bundle verify /tmp/p50.bundle` before fetching", message)
        self.assertIn("K-63", message)

    def test_verify_after_fetch_fixture_fails_p110(self):
        self.use_workflow("verify_after_fetch.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("runs `git bundle verify /tmp/p50.bundle` after fetching", message)
        self.assertIn("K-63", message)

    def test_missing_part_guard_fixture_fails_p110(self):
        self.use_workflow("missing_part_guard.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("part glob `p50-parts/part-*` has no empty-glob guard", message)
        self.assertIn("K-63", message)

    def test_missing_empty_check_fixture_fails_p110(self):
        self.use_workflow("missing_empty_check.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("does not check that the decoded bundle is non-empty", message)
        self.assertIn("[ -s /tmp/p50.bundle ]", message)
        self.assertIn("K-63", message)

    def test_missing_parts_fixture_fails_p110(self):
        self.use_workflow("missing_parts.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("part glob `missing-parts/part-*` matches no files in the branch", message)
        self.assertIn("K-63", message)

    def test_empty_part_fixture_fails_p110(self):
        self.use_workflow("empty_part.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("part file `empty-parts/part-00` is empty", message)
        self.assertIn("K-63", message)

    def test_split_job_fixture_fails_p110(self):
        self.use_workflow("split_job.yml")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertIn("without building it in the same job", message)
        self.assertIn("K-63", message)

    def test_created_bundle_with_verify_passes_p110(self):
        self.write_workflow(
            "name: create bundle\n"
            "on: workflow_dispatch\n"
            "jobs:\n"
            "  apply:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: |\n"
            "          git bundle create /tmp/x.bundle --all\n"
            "          git bundle verify /tmp/x.bundle\n"
            "          git fetch /tmp/x.bundle refs/heads/x:refs/heads/y\n"
        )
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_bundle_variable_path_passes_p110(self):
        self.write_workflow(
            "name: create bundle variable\n"
            "on: workflow_dispatch\n"
            "jobs:\n"
            "  apply:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: |\n"
            "          BUNDLE=/tmp/x.bundle\n"
            "          git bundle create \"$BUNDLE\" --all\n"
            "          git bundle verify \"$BUNDLE\"\n"
            "          git fetch \"$BUNDLE\" refs/heads/x:refs/heads/y\n"
        )
        self.assertEqual(guard.check_findings(self.root, REPO), [])

    def test_unreadable_workflow_fails_loud_p110(self):
        with open(self.workflow_path(), "wb") as handle:
            handle.write(b"\xff\xfe broken bytes")
        findings = guard.check_findings(self.root, REPO)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P110")
        self.assertEqual(rel, REPO + "/" + WORKFLOW)
        self.assertIn("cannot be checked", message)
        self.assertIn("K-63", message)

    def test_malformed_workflow_fails_loud_p110(self):
        self.write_workflow("name: fixture apply\non: [\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be parsed" in item[3] and "K-63" in item[3] for item in findings),
            findings,
        )

    def test_missing_steps_fails_loud_p110(self):
        self.write_workflow("name: fixture apply\non: push\njobs:\n  apply: {}\n")
        findings = guard.check_findings(self.root, REPO)
        self.assertTrue(findings, findings)
        self.assertTrue(
            any("cannot be checked" in item[3] and "K-63" in item[3] for item in findings),
            findings,
        )

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        self.use_workflow("missing_verify.yml")
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P110 ", bad.stdout)
        self.assertIn("K-63", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.use_workflow("correct_workflow.yml")
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p110(self):
        self.assertIn(("P110", "check_bundle_guard.py"), check_all.RULE_SCRIPTS)
        self.use_workflow("missing_verify.yml")
        findings = check_all.check_repo(
            self.root,
            REPO,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P110" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
