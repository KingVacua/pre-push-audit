"""Tests for rule P79 (least privilege on workflow permissions, K-93)."""

import contextlib
import io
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
import check_workflow_permissions as wp  # noqa: E402

REPO = "KingVacua/pre-push-audit"
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def workflow(top="permissions: {}\n", job_block="", steps="      - run: echo ok\n"):
    text = "name: demo\non: [push, pull_request]\n"
    if top:
        text += top
    text += "jobs:\n  demo:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
    if job_block:
        text += job_block
    return text + "    steps:\n" + steps


class WorkflowPermissionsP79Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.rel = ".github/workflows/demo.yml"

    def tearDown(self):
        self.temp.cleanup()

    def findings(self, text, rel=None):
        target = rel or self.rel
        path = os.path.join(self.root, *target.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return wp.check_p79_findings(self.root, REPO)

    def test_missing_top_level_permissions_fails_p79(self):
        found = self.findings(workflow(top=""))
        self.assertEqual(len(found), 1, found)
        rel, line, rule, message = found[0]
        self.assertEqual(rule, "P79")
        self.assertEqual(rel, REPO + "/" + self.rel)
        self.assertEqual(line, 1)
        self.assertIn("add `permissions: {}`", message)
        self.assertIn("K-93", message)

    def test_empty_permissions_passes_p79(self):
        self.assertEqual(self.findings(workflow(top="permissions: {}\n")), [])

    def test_read_only_top_level_permissions_pass_p79(self):
        text = workflow(top="permissions:\n  contents: read\n  issues: read\n")
        self.assertEqual(self.findings(text), [])

    def test_write_all_fails_p79(self):
        found = self.findings(workflow(top="permissions: write-all\n"))
        self.assertEqual(len(found), 1, found)
        self.assertIn("`permissions: write-all`", found[0][3])
        self.assertIn("replace it with", found[0][3])
        self.assertIn("K-93", found[0][3])

    def test_job_write_all_fails_p79(self):
        text = workflow(job_block="    permissions: write-all\n")
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("job `demo` declares `permissions: write-all`", found[0][3])

    def test_unused_top_level_write_fails_p79(self):
        text = workflow(top="permissions:\n  contents: write\n")
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][1], 4)
        self.assertIn("workflow grants `contents: write`", found[0][3])
        self.assertIn("no step uses a `contents` write", found[0][3])

    def test_used_top_level_write_passes_p79(self):
        text = workflow(
            top="permissions:\n  contents: write\n",
            steps="      - uses: actions/checkout@%s\n      - run: git push origin HEAD:main\n"
            % SHA,
        )
        self.assertEqual(self.findings(text), [])

    def test_unused_job_write_fails_p79(self):
        text = workflow(job_block="    permissions:\n      issues: write\n")
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("job `demo` grants `issues: write`", found[0][3])
        self.assertIn("no step uses a `issues` write", found[0][3])
        self.assertEqual(found[0][1], 9)

    def test_read_only_scope_write_fails_p79(self):
        text = workflow(
            job_block="    permissions:\n      issues: write\n",
            steps="      - run: gh issue list --repo owner/repo\n",
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("steps only read `issues`", found[0][3])

    def test_job_write_with_step_evidence_passes_p79(self):
        text = workflow(
            job_block="    permissions:\n      issues: write\n",
            steps="      - run: gh issue comment 12 --repo owner/repo --body hello\n",
        )
        self.assertEqual(self.findings(text), [])

    def test_scope_outside_allowlist_fails_p79(self):
        text = workflow(
            job_block="    permissions:\n      packages: write\n",
            steps="      - run: npm publish\n",
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("`packages: write` is not in the P79 write allowlist", found[0][3])
        self.assertIn("K-93", found[0][3])

    def test_pages_action_evidence_passes_p79(self):
        text = workflow(
            job_block="    permissions:\n      pages: write\n",
            steps="      - uses: actions/deploy-pages@%s\n" % SHA,
        )
        self.assertEqual(self.findings(text), [])

    def test_statuses_endpoint_evidence_passes_p79(self):
        text = workflow(
            job_block="    permissions:\n      statuses: write\n",
            steps=(
                "      - run: curl -X POST -H 'Authorization: Bearer $TOKEN' "
                "https://api.github.com/repos/o/r/statuses/abc\n"
            ),
        )
        self.assertEqual(self.findings(text), [])

    def test_deployments_without_evidence_fails_p79(self):
        text = workflow(job_block="    permissions:\n      deployments: write\n")
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("deployments", found[0][3])

    def test_cli_rule_p79_prints_findings(self):
        path = os.path.join(self.root, *self.rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(workflow(top=""))
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wp.main([self.root, "--repo-name", "o/r", "--rule", "P79"])
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
        self.assertIn("o/r/.github/workflows/demo.yml:1: P79", out.getvalue())
        self.assertIn("1 findings", out.getvalue())

    def test_cli_rule_p79_clean_exits_zero(self):
        path = os.path.join(self.root, *self.rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(workflow(top="permissions: {}\n"))
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_workflow_permissions.py"),
                self.root,
                "--repo-name",
                "o/r",
                "--rule",
                "P79",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)

    def test_check_all_includes_p79(self):
        path = os.path.join(self.root, *self.rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(workflow(top=""))
        rules = {finding[2] for finding in check_all.check_repo(self.root, "o/r")}
        self.assertIn("P79", rules)

    def test_nightly_workflow_does_not_skip_p79(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"), encoding="utf-8"
        ) as handle:
            text = handle.read()
        self.assertNotIn("--skip-p79", text)
        self.assertIn("check_all.py", text)
        self.assertIn(("P79", "check_workflow_permissions.py"), check_all.RULE_SCRIPTS)

    def test_shipped_workflows_pass_p79(self):
        self.assertEqual(wp.check_p79(ROOT, REPO), [])


if __name__ == "__main__":
    unittest.main()
