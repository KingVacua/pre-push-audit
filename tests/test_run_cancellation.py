"""Tests for rule P74 (run cancellation, K-90)."""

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
import check_run_cancellation as crc  # noqa: E402

REPO = "KingVacua/VacuaInterval-GraphicNovel"
GROUP = "${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}"


def workflow(group, cancel, job_extra="", job_group=None, job_cancel=None):
    text = (
        "name: demo\n"
        "on:\n"
        "  push:\n"
        "  pull_request:\n"
        "concurrency:\n"
        "  group: %s\n"
        "  cancel-in-progress: %s\n"
        "jobs:\n"
        "  audit:\n"
        "    runs-on: ubuntu-latest\n"
        % (group, cancel)
    )
    if job_group is not None:
        text += "    concurrency:\n      group: %s\n      cancel-in-progress: %s\n" % (
            job_group,
            job_cancel,
        )
    text += job_extra
    text += "    steps:\n      - run: echo ok\n"
    return text


class RunCancellationP74Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.rel = ".github/workflows/pre-push-audit.yml"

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
                os.path.join(SCRIPTS, "check_run_cancellation.py"),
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
        return crc.check_findings(self.root, repo_name)

    def test_ref_only_key_with_cancel_true_fails_p74(self):
        found = self.findings(workflow("pre-push-audit-${{ github.ref }}", "true"))
        self.assertEqual(len(found), 1, found)
        rel, line, rule, message = found[0]
        self.assertEqual(rule, "P74")
        self.assertEqual(rel, REPO + "/" + self.rel)
        self.assertEqual(line, 6)
        self.assertIn("workflow concurrency group line", message)
        self.assertIn("group: pre-push-audit-${{ github.ref }}", message)
        self.assertIn("add the commit id", message)
        self.assertIn("github.sha", message)
        self.assertIn("K-90", message)

    def test_ref_name_and_head_ref_fail_p74(self):
        for ref in ("${{ github.ref_name }}", "${{ github.head_ref }}"):
            with self.subTest(ref=ref):
                self.write(
                    self.rel,
                    workflow("ci-${{ github.ref_name }}", "true", job_group=ref, job_cancel="true"),
                )
                found = crc.check_findings(self.root, REPO)
                self.assertEqual(len(found), 2, found)
                messages = [item[3] for item in found]
                self.assertTrue(any("workflow concurrency" in text for text in messages))
                self.assertTrue(any("job `audit` concurrency" in text for text in messages))
                self.assertTrue(all("K-90" in text for text in messages))

    def test_job_concurrency_reports_job_and_group_line(self):
        text = workflow(
            GROUP,
            "true",
            job_group="pre-push-audit-${{ github.ref }}",
            job_cancel="true",
        )
        found = self.findings(text)
        self.assertEqual(len(found), 1, found)
        rel, line, rule, message = found[0]
        self.assertEqual(rule, "P74")
        self.assertEqual(line, 12)
        self.assertIn("job `audit` concurrency group line", message)
        self.assertIn("group: pre-push-audit-${{ github.ref }}", message)

    def test_sha_key_passes(self):
        self.assertEqual(self.findings(workflow(GROUP, "true")), [])

    def test_pull_request_head_sha_key_passes(self):
        group = "${{ github.workflow }}-${{ github.ref }}-${{ github.event.pull_request.head.sha }}"
        self.assertEqual(self.findings(workflow(group, "true")), [])

    def test_cancel_false_passes(self):
        self.assertEqual(
            self.findings(workflow("pre-push-audit-${{ github.ref }}", "false")),
            [],
        )

    def test_group_without_ref_key_passes(self):
        self.assertEqual(
            self.findings(workflow("rate-limit-${{ github.event_name }}", "true")),
            [],
        )

    def test_cli_prints_zero_on_clean_and_one_on_fault(self):
        self.write(self.rel, workflow("pre-push-audit-${{ github.ref }}", "false"))
        ok = self.run_cli()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("0 findings", ok.stdout)
        self.write(self.rel, workflow("pre-push-audit-${{ github.ref }}", "true"))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P74 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_check_all_runs_p74_and_can_skip_p74(self):
        self.write(self.rel, workflow("pre-push-audit-${{ github.ref }}", "true"))
        rules = {item[2] for item in check_all.check_repo(self.root, "o/r")}
        self.assertIn("P74", rules)
        skipped = {
            item[2]
            for item in check_all.check_repo(
                self.root, "o/r", include_run_cancellation=False
            )
        }
        self.assertNotIn("P74", skipped)

    def test_malformed_yaml_is_left_to_p43(self):
        self.write(self.rel, "name: [\n")
        self.assertEqual(self.findings(), [])


if __name__ == "__main__":
    unittest.main()
