"""Tests for rule P107: organizer commit lookup, branch encoding and error print path."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "organizer_commit")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_organizer_commit_guard as guard  # noqa: E402

CANONICAL = "KingVacua/pre-push-audit"
HOSTS = "scripts/organizer_hosts.py"
WORKFLOW = ".github/workflows/organizer-report.yml"
TEST_FILE = "tests/test_repo_organizer.py"


class OrganizerCommitP107Test(unittest.TestCase):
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
        self.copy_from(os.path.join(FIXTURES, "correct_hosts.py"), HOSTS)
        self.copy_from(os.path.join(ROOT, *WORKFLOW.split("/")), WORKFLOW)
        self.copy_from(os.path.join(ROOT, *TEST_FILE.split("/")), TEST_FILE)

    def use_fixture(self, name, rel):
        self.copy_from(os.path.join(FIXTURES, name), rel)

    def run_cli(self, repo_name=CANONICAL):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_organizer_commit_guard.py"),
                self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def test_wrong_endpoint_fixture_fails_p107(self):
        self.use_fixture("wrong_endpoint_hosts.py", HOSTS)
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P107")
        self.assertEqual(rel, CANONICAL + "/" + HOSTS)
        self.assertGreater(line, 1)
        self.assertIn("/commits?sha=", message)
        self.assertIn("K-102", message)
        self.assertTrue(guard.check(self.root, CANONICAL))

    def test_raw_branch_fixture_fails_p107(self):
        self.use_fixture("raw_branch_hosts.py", HOSTS)
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("raw branch", findings[0][3])
        self.assertIn("K-102", findings[0][3])

    def test_correct_fixture_passes_p107(self):
        self.assertEqual(guard.check_findings(self.root, CANONICAL), [])

    def test_workflow_missing_error_print_fails_p107(self):
        self.use_fixture("workflow_missing_error_print.yml", WORKFLOW)
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P107")
        self.assertEqual(rel, CANONICAL + "/" + WORKFLOW)
        self.assertIn("drops the error print path", message)
        self.assertIn("K-102", message)

    def test_bare_command_substitution_fails_p107(self):
        path = os.path.join(self.root, *WORKFLOW.split("/"))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace(
            '          if ! output="$(python3 scripts/repo_organizer.py --dry-run --save)"; then\n'
            "            printf '%s\\n' \"$output\"\n"
            "            exit 2\n"
            "          fi\n",
            '          output="$(python3 scripts/repo_organizer.py --dry-run --save)"\n',
        )
        self.write(WORKFLOW, text)
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("bare `$(...)`", findings[0][3])

    def test_unreadable_host_file_fails_loud_p107(self):
        self.write(HOSTS, b"\xff\xfe broken bytes", binary=True)
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        rel, line, rule, message = findings[0]
        self.assertEqual(rule, "P107")
        self.assertEqual(rel, CANONICAL + "/" + HOSTS)
        self.assertEqual(line, 1)
        self.assertIn("cannot be read", message)
        self.assertIn("K-102", message)

    def test_malformed_workflow_fails_loud_p107(self):
        self.write(WORKFLOW, "name: CI\non: [\n")
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("cannot be parsed", findings[0][3])
        self.assertIn("K-102", findings[0][3])

    def test_missing_fake_transport_test_fails_loud_p107(self):
        os.remove(os.path.join(self.root, *TEST_FILE.split("/")))
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("is missing", findings[0][3])
        self.assertIn("K-102", findings[0][3])

    def test_test_file_without_plus_branch_fails_p107(self):
        path = os.path.join(self.root, *TEST_FILE.split("/"))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace("fix/old#1+2", "fix/old#1").replace("%2B2", "1")
        self.write(TEST_FILE, text)
        findings = guard.check_findings(self.root, CANONICAL)
        self.assertTrue(findings, findings)
        self.assertEqual({item[2] for item in findings}, {"P107"})
        self.assertTrue(
            any("branch name with `/`, `#` and `+`" in item[3] for item in findings)
        )

    def test_other_repository_is_skipped_p107(self):
        self.use_fixture("wrong_endpoint_hosts.py", HOSTS)
        self.assertEqual(guard.check_findings(self.root, "KingVacua/Orca"), [])

    def test_repository_files_pass_p107(self):
        self.assertEqual(guard.check_findings(ROOT, CANONICAL), [])

    def test_cli_catches_bad_fixture_and_prints_zero_on_clean(self):
        self.use_fixture("wrong_endpoint_hosts.py", HOSTS)
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P107 ", bad.stdout)
        self.assertIn("K-102", bad.stdout)
        self.assertEqual(bad.stdout.splitlines()[-1], "1 findings")
        self.use_fixture("correct_hosts.py", HOSTS)
        good = self.run_cli()
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertEqual(good.stdout.splitlines()[-1], "0 findings")

    def test_check_all_wires_p107(self):
        self.assertIn(("P107", "check_organizer_commit_guard.py"), check_all.RULE_SCRIPTS)
        self.use_fixture("wrong_endpoint_hosts.py", HOSTS)
        findings = check_all.check_repo(
            self.root,
            CANONICAL,
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P107" for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
