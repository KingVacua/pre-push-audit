"""Hardening tests for the P79 workflow permissions checker (K-93).

Each test pins one clear answer: one finding line or a clean pass. None of the
bad paths may end in a traceback.
"""

import contextlib
import io
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_workflow_permissions as wp  # noqa: E402

REPO = "KingVacua/pre-push-audit"
REAL = ".github/workflows/demo.yml"
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
FINDING_LINE = re.compile(
    r"^%s/[^:]+:\d+: P79 .+ \(K-93\)\.$" % re.escape(REPO)
)


def workflow(top="permissions: {}\n", job_block="", steps="      - run: echo ok\n"):
    text = "name: demo\non: [push, pull_request]\n"
    if top:
        text += top
    text += "jobs:\n  demo:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
    if job_block:
        text += job_block
    return text + "    steps:\n" + steps


class WorkflowPermissionsHardeningTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.outside = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp.cleanup()
        self.outside.cleanup()

    def write_text(self, rel, text, encoding="utf-8", newline=""):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding=encoding, newline=newline) as handle:
            handle.write(text)
        return path

    def write_bytes(self, rel, data):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def assert_clean(self):
        found = wp.check_p79_findings(self.root, REPO)
        self.assertEqual(found, [], found)
        self.assertEqual(wp.check_p79(self.root, REPO), [])

    def assert_one(self, line=None, contains=()):
        found = wp.check_p79_findings(self.root, REPO)
        self.assertEqual(len(found), 1, found)
        rel, number, rule, message = found[0]
        self.assertEqual(rule, "P79")
        self.assertTrue(rel.startswith(REPO + "/"), rel)
        self.assertTrue(message.endswith("(K-93)."), message)
        if line is not None:
            self.assertEqual(number, line, found)
        for part in contains:
            self.assertIn(part, message)
        lines = wp.check_p79(self.root, REPO)
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], FINDING_LINE)
        return found[0]

    def test_malformed_yaml_tab_indentation_reports_finding(self):
        text = (
            "name: demo\n"
            "on: [push]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  demo:\n"
            "    runs-on: ubuntu-latest\n"
            "\tsteps:\n"
            "      - run: echo ok\n"
        )
        self.write_text(REAL, text)
        self.assert_one(
            line=1,
            contains=("workflow cannot be parsed", "tab indentation", "cannot be checked"),
        )

    def test_malformed_yaml_unclosed_flow_reports_finding(self):
        self.write_text(REAL, workflow(top="permissions: {contents: write\n"))
        self.assert_one(
            line=1,
            contains=("workflow cannot be parsed", "Workflow permissions cannot be checked"),
        )

    def test_non_utf8_file_reports_finding(self):
        data = b"name: demo\non: [push]\npermissions: {}\n# caf\xe9\njobs: {}\n"
        self.write_bytes(REAL, data)
        self.assert_one(line=1, contains=("not valid UTF-8 text", "cannot be checked"))

    def test_crlf_file_reports_finding_on_the_scope_line(self):
        text = workflow(top="permissions:\n  contents: write\n")
        self.write_bytes(REAL, text.replace("\n", "\r\n").encode("utf-8"))
        self.assert_one(
            line=4,
            contains=("workflow grants `contents: write`", "no step uses a `contents` write"),
        )

    def test_scalar_read_all_passes(self):
        self.write_text(REAL, workflow(top="permissions: read-all\n"))
        self.assert_clean()

    def test_scalar_write_all_reports_finding(self):
        self.write_text(REAL, workflow(top="permissions: write-all\n"))
        self.assert_one(
            line=3,
            contains=("`permissions: write-all`", "replace it with `permissions: {}`"),
        )

    def test_flow_empty_permissions_pass(self):
        self.write_text(REAL, workflow(top="permissions: {}\n"))
        self.assert_clean()

    def test_empty_block_permissions_pass(self):
        self.write_text(REAL, workflow(top="permissions:\n"))
        self.assert_clean()

    def test_top_level_write_overridden_to_read_reports_job_level_wins(self):
        text = workflow(
            top="permissions:\n  contents: write\n",
            job_block="    permissions:\n      contents: read\n",
            steps=("      - uses: actions/checkout@%s\n      - run: git push origin HEAD:main\n" % SHA),
        )
        self.write_text(REAL, text)
        self.assert_one(
            line=4,
            contains=(
                "workflow grants `contents: write`",
                "job `demo` sets `contents: read`",
                "job-level `permissions:` replaces the top-level block, so the job level wins",
                "no step in a job that inherits the top-level block uses a `contents` write",
            ),
        )

    def test_top_level_write_used_by_inheriting_job_still_passes(self):
        text = (
            "name: demo\n"
            "on: [push]\n"
            "permissions:\n"
            "  contents: write\n"
            "jobs:\n"
            "  overridden:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    permissions:\n"
            "      contents: read\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  inheriting:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - uses: actions/checkout@%s\n"
            "      - run: git push origin HEAD:main\n" % SHA
        )
        self.write_text(REAL, text)
        self.assert_clean()

    def test_scope_outside_allowlist_reports_finding(self):
        text = workflow(
            job_block="    permissions:\n      packages: write\n",
            steps="      - run: npm publish\n",
        )
        self.write_text(REAL, text)
        self.assert_one(
            line=9,
            contains=("`packages: write` is not in the P79 write allowlist",),
        )

    def test_allowlisted_scope_with_no_step_use_reports_finding(self):
        text = workflow(job_block="    permissions:\n      statuses: write\n")
        self.write_text(REAL, text)
        self.assert_one(
            line=9,
            contains=(
                "job `demo` grants `statuses: write`",
                "no step uses a `statuses` write",
                "change it to `statuses: read`",
            ),
        )

    def test_anchors_and_aliases_pass_when_read_only(self):
        text = (
            "name: demo\n"
            "on: [push]\n"
            "permissions: &readonly\n"
            "  contents: read\n"
            "jobs:\n"
            "  demo:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    permissions: *readonly\n"
            "    steps:\n"
            "      - run: echo ok\n"
        )
        self.write_text(REAL, text)
        self.assert_clean()

    def test_unknown_alias_reports_finding_without_crash(self):
        self.write_text(REAL, workflow(top="permissions: *missing\n"))
        self.assert_one(
            line=1,
            contains=("workflow cannot be parsed", "unknown YAML alias *missing"),
        )

    def test_scope_inside_step_is_ignored(self):
        text = workflow(
            steps=(
                "      - uses: actions/checkout@%s\n"
                "        with:\n"
                "          permissions: write-all\n"
                "      - name: note\n"
                "        permissions:\n"
                "          contents: write\n"
                "        run: echo ok\n" % SHA
            ),
        )
        self.write_text(REAL, text)
        self.assert_clean()

    def test_very_large_workflow_file_passes(self):
        parts = ["name: big\n", "on: [push]\n", "permissions: {}\n", "jobs:\n"]
        for index in range(1200):
            parts.append(
                "  job%d:\n"
                "    runs-on: ubuntu-latest\n"
                "    timeout-minutes: 5\n"
                "    steps:\n"
                "      - run: echo %d\n" % (index, index)
            )
        text = "".join(parts)
        self.assertGreater(len(text), 100000)
        self.write_text(REAL, text)
        self.assert_clean()

    def test_workflow_over_size_limit_reports_finding(self):
        data = b"name: demo\n" + b"# pad line to pass one megabyte\n" * 40000
        self.write_bytes(REAL, data)
        self.assert_one(
            line=1,
            contains=("larger than the 1048576-byte size limit", "refusing to read it"),
        )

    def test_symlinked_workflow_file_inside_repo_passes(self):
        self.write_text(".github/perms/shared.yml", workflow())
        link = os.path.join(self.root, ".github", "workflows", "link.yml")
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(os.path.join("..", "perms", "shared.yml"), link)
        self.assert_clean()

    def test_workflow_symlink_outside_repo_reports_finding(self):
        target = os.path.join(self.outside.name, "outside.yml")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(workflow())
        link = os.path.join(self.root, ".github", "workflows", "escape.yml")
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(target, link)
        found = self.assert_one(
            line=1,
            contains=(
                "symlink or resolves outside the repository",
                "refusing to read it",
                "Workflow permissions cannot be checked",
            ),
        )
        self.assertIn(".github/workflows/escape.yml", found[0])

    def test_workflows_folder_symlink_outside_repo_reports_finding(self):
        target = os.path.join(self.outside.name, "workflows")
        os.makedirs(target, exist_ok=True)
        with open(os.path.join(target, "outside.yml"), "w", encoding="utf-8") as handle:
            handle.write(workflow())
        folder = os.path.join(self.root, ".github", "workflows")
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        os.symlink(target, folder)
        found = self.assert_one(
            line=1,
            contains=("workflows folder is a symlink or resolves outside the repository",),
        )
        self.assertEqual(found[0], REPO + "/.github/workflows")

    def test_repo_without_workflows_folder_passes(self):
        self.write_text("README.md", "# no workflows here\n")
        self.assert_clean()

    def test_non_yaml_files_in_workflows_folder_are_ignored(self):
        self.write_text(".github/workflows/README.md", "permissions: write-all\n")
        self.write_text(".github/workflows/deploy.sh", "#!/bin/sh\necho ok\n")
        self.assert_clean()

    def test_every_hardening_case_ends_in_a_finding_or_clean_pass(self):
        cases = [
            (
                "malformed-tab",
                b"name: demo\non: [push]\npermissions: {}\njobs:\n\tdemo:\n",
            ),
            (
                "malformed-flow",
                b"name: demo\non: [push]\npermissions: {contents: write\njobs: {}\n",
            ),
            ("non-utf8", b"name: demo\npermissions: {}\n# caf\xe9\n"),
            ("crlf", workflow(top="permissions:\n  contents: write\n").replace("\n", "\r\n").encode()),
            ("read-all", workflow(top="permissions: read-all\n").encode()),
            ("write-all", workflow(top="permissions: write-all\n").encode()),
            ("flow-empty", workflow(top="permissions: {}\n").encode()),
            ("empty-block", workflow(top="permissions:\n").encode()),
            (
                "override",
                workflow(
                    top="permissions:\n  contents: write\n",
                    job_block="    permissions:\n      contents: read\n",
                    steps="      - run: git push origin HEAD:main\n",
                ).encode(),
            ),
            (
                "outside-allowlist",
                workflow(
                    job_block="    permissions:\n      packages: write\n",
                    steps="      - run: npm publish\n",
                ).encode(),
            ),
            (
                "unused-allowlist",
                workflow(job_block="    permissions:\n      statuses: write\n").encode(),
            ),
            (
                "anchors",
                b"name: demo\non: [push]\npermissions: &r\n  contents: read\n"
                b"jobs:\n  demo:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
                b"    permissions: *r\n    steps:\n      - run: echo ok\n",
            ),
            ("unknown-alias", workflow(top="permissions: *missing\n").encode()),
            (
                "step-scope",
                workflow(
                    steps=(
                        "      - name: note\n"
                        "        permissions:\n"
                        "          contents: write\n"
                        "        run: echo ok\n"
                    )
                ).encode(),
            ),
        ]
        for label, data in cases:
            with self.subTest(label=label):
                self.write_bytes(REAL, data)
                out = io.StringIO()
                err = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = wp.main([self.root, "--repo-name", REPO, "--rule", "P79"])
                text = out.getvalue() + err.getvalue()
                self.assertNotIn("Traceback", text)
                self.assertIn(code, (0, 1))
                lines = out.getvalue().strip().splitlines()
                self.assertTrue(lines, text)
                count_line = lines[-1]
                self.assertRegex(count_line, r"^\d+ findings$", text)
                count = int(count_line.split()[0])
                self.assertEqual(code, 1 if count else 0, text)
                for finding_line in lines[:-1]:
                    self.assertRegex(finding_line, FINDING_LINE)


if __name__ == "__main__":
    unittest.main()
