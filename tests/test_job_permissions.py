"""Tests for rule P73 (job permissions, K-88)."""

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
import check_job_permissions as cjp  # noqa: E402

REPO = "KingVacua/automations"
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def workflow(permissions, job_block, steps):
    text = "name: demo\non: push\n"
    if permissions is not None:
        text += permissions
    text += "jobs:\n  demo:\n    runs-on: ubuntu-latest\n"
    if job_block is not None:
        text += job_block
    text += "    steps:\n"
    return text + steps


class JobPermissionsP73Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.rel = ".github/workflows/demo.yml"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_cli(self, root=None, repo_name="o/r"):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_job_permissions.py"),
                root or self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def findings(self, text=None, repo_name=REPO):
        if text is not None:
            self.write(self.rel, text)
        return cjp.check_findings(self.root, repo_name)

    def test_clean_workflow_without_permissions_or_api_passes(self):
        text = workflow(
            None,
            None,
            "      - uses: actions/checkout@%s\n"
            "      - run: python3 -m unittest discover -s tests\n"
            "      - run: python3 -m build\n" % SHA,
        )
        self.assertEqual(self.findings(text), [])

    def test_file_tests_and_build_need_no_missing_scope(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions:\n      contents: read\n",
            "      - uses: actions/checkout@%s\n"
            "      - run: python3 -m pytest\n"
            "      - run: python3 -m build\n" % SHA,
        )
        self.assertEqual(self.findings(text), [])

    def test_job_reads_issues_with_no_issues_grant_fails_p73(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions: {}\n",
            "      - run: gh issue list --repo owner/repo\n",
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        rel, line, rule, message = found[0]
        self.assertEqual(rule, "P73")
        self.assertEqual(rel, REPO + "/" + self.rel)
        self.assertIn("job `demo` reads issues", message)
        self.assertIn("`issues: read`", message)
        self.assertIn("K-88", message)

    def test_missing_release_write_scope_fails_p73(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions:\n      contents: read\n",
            "      - uses: softprops/action-gh-release@v2\n",
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("`contents: write`", found[0][3])
        self.assertIn("writes a release", found[0][3])

    def test_missing_package_write_scope_fails_p73(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions:\n      contents: read\n",
            "      - uses: actions/checkout@%s\n"
            "      - run: docker push ghcr.io/example/pkg:latest\n" % SHA,
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("`packages: write`", found[0][3])
        self.assertIn("uploads a package", found[0][3])

    def test_missing_pull_request_write_scope_fails_p73(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions:\n      contents: read\n",
            "      - uses: actions/checkout@%s\n"
            "      - run: gh pr comment 12 --repo owner/repo --body hello\n" % SHA,
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("`pull-requests: write`", found[0][3])
        self.assertIn("pull request", found[0][3])

    def test_job_without_block_under_top_level_list_fails_p73(self):
        text = workflow(
            "permissions:\n  contents: read\n",
            None,
            "      - uses: actions/checkout@%s\n"
            "      - run: gh issue list --repo owner/repo\n" % SHA,
        )
        found = self.findings(text)
        messages = [item[3] for item in found]
        self.assertTrue(any("has no `permissions:` block" in item for item in messages), messages)
        self.assertTrue(any("reads issues" in item for item in messages), messages)

    def test_workflow_write_all_fails_p73(self):
        text = workflow(
            "permissions: write-all\n",
            "    permissions:\n      contents: read\n",
            "      - uses: actions/checkout@%s\n" % SHA,
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("workflow grants `write-all`", found[0][3])

    def test_job_write_all_fails_p73(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions: write-all\n",
            "      - uses: actions/checkout@%s\n" % SHA,
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("job `demo` grants `write-all`", found[0][3])

    def test_job_excess_grant_fails_p73(self):
        text = workflow(
            "permissions: {}\n",
            "    permissions:\n      contents: read\n      issues: write\n",
            "      - uses: actions/checkout@%s\n"
            "      - run: python3 -m pytest\n" % SHA,
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("grants `issues: write`", found[0][3])
        self.assertIn("does not use", found[0][3])

    def test_fixed_automations_snapshot_passes(self):
        root = os.path.join(ROOT, "tests", "fixtures", "job_permissions", "automations-3808e6d")
        self.assertEqual(cjp.check_findings(root, REPO), [])

    def test_broken_automations_snapshot_names_digest_job(self):
        root = os.path.join(ROOT, "tests", "fixtures", "job_permissions", "automations-eb8fc017")
        found = cjp.check_findings(root, REPO)
        messages = [item[3] for item in found]
        self.assertTrue(any("`digest`" in item for item in messages), messages)
        self.assertTrue(any("reads issues" in item for item in messages), messages)
        self.assertTrue(any("has no `permissions:` block" in item for item in messages), messages)

    def test_python_script_issue_read_and_write_are_traced(self):
        self.write(
            "scripts/bot.py",
            "import urllib.request\n"
            "def request(path, data=None, method='GET'):\n"
            "    return urllib.request.urlopen(path, data)\n"
            "def read_issues():\n"
            "    return request('/repos/o/r/issues')\n"
            "def post_issue():\n"
            "    return request('/repos/o/r/issues', b'{}', 'POST')\n"
            "def main():\n"
            "    read_issues()\n"
            "    post_issue()\n"
            "if __name__ == '__main__':\n"
            "    main()\n",
        )
        text = workflow(
            "permissions: {}\n",
            "    permissions:\n      contents: read\n",
            "      - uses: actions/checkout@%s\n"
            "      - run: python3 scripts/bot.py\n" % SHA,
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("`issues: write`", found[0][3])

    def test_cli_prints_zero_on_clean_and_one_on_fault(self):
        self.write(
            self.rel,
            workflow(None, None, "      - run: python3 -m unittest\n"),
        )
        ok = self.run_cli()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("0 findings", ok.stdout)
        self.write(
            self.rel,
            workflow(
                "permissions: write-all\n",
                "    permissions:\n      contents: read\n",
                "      - uses: actions/checkout@%s\n" % SHA,
            ),
        )
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P73 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_check_all_runs_p73_and_can_skip_p73(self):
        self.write(
            self.rel,
            workflow(
                "permissions: {}\n",
                "    permissions:\n      contents: read\n",
                "      - uses: softprops/action-gh-release@v2\n",
            ),
        )
        rules = {item[2] for item in check_all.check_repo(self.root, "o/r")}
        self.assertIn("P73", rules)
        skipped = {
            item[2]
            for item in check_all.check_repo(self.root, "o/r", include_job_permissions=False)
        }
        self.assertNotIn("P73", skipped)

    def test_malformed_yaml_is_left_to_p43(self):
        self.write(self.rel, "name: [\n")
        self.assertEqual(self.findings(), [])


if __name__ == "__main__":
    unittest.main()
