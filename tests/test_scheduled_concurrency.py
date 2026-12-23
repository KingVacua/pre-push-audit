"""Tests for rule P78 (scheduled concurrency group ref, K-92)."""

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
import check_scheduled_concurrency as csc  # noqa: E402

REPO = "KingVacua/VacuaInterval"
GROUP = "${{ github.workflow }}-${{ github.ref }}"


def workflow(trigger="schedule", group="pre-push-audit", concurrency=True, cancel="false"):
    text = "name: demo\n"
    if trigger == "schedule":
        text += "on:\n  schedule:\n    - cron: '1 2 3 * *'\n  workflow_dispatch:\n"
    else:
        text += "on:\n  %s:\n" % trigger
    text += "permissions: {}\n"
    if concurrency is True:
        text += "concurrency:\n  group: %s\n  cancel-in-progress: %s\n" % (
            group,
            cancel,
        )
    elif isinstance(concurrency, str):
        text += "concurrency: %s\n" % concurrency
    text += (
        "jobs:\n"
        "  audit:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 5\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    return text


class ScheduledConcurrencyP78Test(unittest.TestCase):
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
                os.path.join(SCRIPTS, "check_scheduled_concurrency.py"),
                root or self.root,
                "--repo-name",
                repo_name,
            ],
            capture_output=True,
            text=True,
        )

    def findings(self, text=None, repo_name=REPO, rel=None):
        target = rel or self.rel
        if text is not None:
            self.write(target, text)
        return csc.check_findings(self.root, repo_name)

    def test_scheduled_fixed_group_fails_p78(self):
        found = self.findings(workflow(group="pre-push-audit"))
        self.assertEqual(len(found), 1, found)
        rel, line, rule, message = found[0]
        self.assertEqual(rule, "P78")
        self.assertEqual(rel, REPO + "/" + self.rel)
        self.assertEqual(line, 8)
        self.assertIn("workflow `schedule` concurrency group line", message)
        self.assertIn("group: pre-push-audit", message)
        self.assertIn("add `${{ github.ref }}`", message)
        self.assertIn("K-92", message)

    def test_string_group_without_ref_fails_p78(self):
        found = self.findings(workflow(concurrency="pre-push-audit"))
        self.assertEqual(len(found), 1, found)
        self.assertIn("group: pre-push-audit", found[0][3])
        self.assertIn("K-92", found[0][3])

    def test_ref_keys_pass(self):
        for group in (
            GROUP,
            "ci-${{ github.ref_name }}",
            "ci-${{ github.head_ref }}",
            "ci-${{ github.base_ref }}",
        ):
            with self.subTest(group=group):
                self.assertEqual(self.findings(workflow(group=group)), [])

    def test_non_scheduled_fixed_group_passes(self):
        self.assertEqual(self.findings(workflow(trigger="push", group="ci")), [])

    def test_status_writers_main_passes(self):
        self.assertEqual(
            self.findings(workflow(group="status-writers-main")),
            [],
        )

    def test_self_check_workflow_passes(self):
        rel = ".github/workflows/self-check.yml"
        group = "self-check-${{ github.event.schedule || 'manual' }}"
        self.assertEqual(
            self.findings(workflow(group=group), rel=rel),
            [],
        )

    def test_self_check_group_only_exempt_in_self_check_file(self):
        group = "self-check-${{ github.event.schedule || 'manual' }}"
        found = self.findings(workflow(group=group))
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][2], "P78")

    def test_no_concurrency_block_is_left_to_p13(self):
        self.assertEqual(
            self.findings(workflow(concurrency=False)),
            [],
        )

    def test_malformed_yaml_is_left_to_p43(self):
        self.write(self.rel, "name: [\n")
        self.assertEqual(self.findings(), [])

    def test_cli_prints_zero_on_clean_and_one_on_fault(self):
        self.write(self.rel, workflow(group=GROUP))
        ok = self.run_cli()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("0 findings", ok.stdout)
        self.write(self.rel, workflow(group="pre-push-audit"))
        bad = self.run_cli()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn(": P78 ", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_check_all_runs_p78(self):
        self.write(self.rel, workflow(group="pre-push-audit"))
        rules = {item[2] for item in check_all.check_repo(self.root, "o/r")}
        self.assertIn("P78", rules)

    def test_shipped_workflows_pass_p78(self):
        self.assertEqual(
            csc.check_findings(ROOT, "KingVacua/pre-push-audit"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
