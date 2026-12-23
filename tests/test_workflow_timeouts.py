"""Tests for rule P83 (workflow job timeout-minutes, K-95)."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_workflow_timeouts as wt  # noqa: E402

REPO = "KingVacua/demo"
FINDING_RE = re.compile(
    r'^%s/\.github/workflows/(?P<file>[^:]+):(?P<line>\d+): P83 '
    r'job "(?P<job>[^"]+)" has no timeout-minutes \(or is above 60\)$'
    % re.escape(REPO)
)

HEADER = (
    "name: demo\n"
    "on: [push]\n"
    "permissions:\n"
    "  contents: read\n"
    "jobs:\n"
)


def one_job(
    job_id="demo",
    timeout="    timeout-minutes: 5\n",
    job_extra="",
    steps="      - run: echo ok\n",
):
    """Build a one-job workflow; the job id is on line 6."""
    return (
        HEADER
        + "  %s:\n" % job_id
        + "    runs-on: ubuntu-latest\n"
        + timeout
        + job_extra
        + "    steps:\n"
        + steps
    )


class TimeoutsP83Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.rel = ".github/workflows/demo.yml"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text, root=None):
        target = os.path.join(root or self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return target

    def lines(self, text, rel=None):
        self.write(rel or self.rel, text)
        return wt.check(self.root, REPO)

    def assert_finding(self, text, job_id="demo", line=6, rel=None):
        lines = self.lines(text, rel)
        expected = '%s/%s:%d: P83 job "%s" has no timeout-minutes (or is above 60)' % (
            REPO,
            rel or self.rel,
            line,
            job_id,
        )
        self.assertEqual(lines, [expected])
        match = FINDING_RE.match(lines[0])
        self.assertIsNotNone(match, lines[0])
        self.assertEqual(match.group("job"), job_id)
        self.assertEqual(int(match.group("line")), line)

    # ------------------------------------------------------------------ #
    # Missing and out-of-range values
    # ------------------------------------------------------------------ #

    def test_missing_timeout_reports_job_id_line_and_exact_format(self):
        self.assert_finding(one_job(timeout=""))

    def test_timeout_above_60_fails(self):
        for value in ("61", "90", "360"):
            with self.subTest(value=value):
                self.assert_finding(one_job(timeout="    timeout-minutes: %s\n" % value))

    def test_timeout_exactly_60_and_below_pass(self):
        for value in ("60", "59", "10", "1"):
            with self.subTest(value=value):
                self.assertEqual(
                    self.lines(one_job(timeout="    timeout-minutes: %s\n" % value)),
                    [],
                )
        self.assertEqual(
            self.lines(one_job(timeout="    timeout-minutes: 60  # cap\n")),
            [],
        )

    def test_timeout_zero_and_negative_fail(self):
        for value in ("0", "-1", "-60"):
            with self.subTest(value=value):
                self.assert_finding(one_job(timeout="    timeout-minutes: %s\n" % value))

    def test_string_and_non_integer_values_fail(self):
        values = (
            '"30"',
            "'60'",
            "thirty",
            "${{ inputs.minutes }}",
            "30.5",
            "true",
            "60s",
            "",
        )
        for value in values:
            with self.subTest(value=value):
                self.assert_finding(
                    one_job(timeout="    timeout-minutes: %s\n" % value)
                )

    # ------------------------------------------------------------------ #
    # Skipped jobs
    # ------------------------------------------------------------------ #

    def test_reusable_workflow_job_is_skipped(self):
        text = HEADER + (
            "  call:\n"
            "    uses: ./.github/workflows/reuse.yml\n"
            "  other:\n"
            "    uses: KingVacua/demo/.github/workflows/reuse.yml@main\n"
            "    timeout-minutes: 90\n"
        )
        self.assertEqual(self.lines(text), [])

    def test_if_false_job_is_skipped(self):
        for guard in (
            "false",
            "False",
            "'false'",
            "${{ false }}",
            "0",
        ):
            with self.subTest(guard=guard):
                text = one_job(timeout="", job_extra="    if: %s\n" % guard)
                self.assertEqual(
                    wt.check(self._fresh_repo(guard, text), REPO), []
                )

    def test_other_if_guards_do_not_skip_the_timeout_check(self):
        for guard in ("true", "github.event_name == 'push'", "${{ github.ref == 'refs/heads/main' }}"):
            with self.subTest(guard=guard):
                text = one_job(timeout="", job_extra="    if: %s\n" % guard)
                self.assert_finding(text)

    def _fresh_repo(self, label, text):
        root = os.path.join(self.root, label)
        self.write(self.rel, text, root=root)
        return root

    def test_workflow_with_no_jobs_passes(self):
        cases = (
            "",
            "name: demo\non: [push]\n",
            "name: demo\non: [push]\njobs: null\n",
            "name: demo\non: [push]\njobs: {}\n",
            "name: demo\non: [push]\njobs: []\n",
        )
        for index, text in enumerate(cases):
            with self.subTest(case=index):
                root = os.path.join(self.root, "nojobs-%d" % index)
                self.write(self.rel, text, root=root)
                self.assertEqual(wt.check(root, REPO), [])

    # ------------------------------------------------------------------ #
    # Line numbers, multiple jobs and files
    # ------------------------------------------------------------------ #

    def test_multiple_jobs_report_only_faults_in_file_order(self):
        text = (
            "name: demo\n"
            "on: [push]\n"
            "permissions: {contents: read}\n"
            "jobs:\n"
            "  first:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 10\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  second:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  third:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 61\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  call:\n"
            "    uses: ./.github/workflows/reuse.yml\n"
        )
        lines = self.lines(text)
        self.assertEqual(
            lines,
            [
                '%s/%s:10: P83 job "second" has no timeout-minutes (or is above 60)'
                % (REPO, self.rel),
                '%s/%s:14: P83 job "third" has no timeout-minutes (or is above 60)'
                % (REPO, self.rel),
            ],
        )

    def test_yaml_extension_and_crlf_report_exact_line(self):
        text = one_job(timeout="").replace("\n", "\r\n")
        rel = ".github/workflows/ci.yaml"
        self.assert_finding(text, rel=rel)
        self.assertEqual(len(wt.check(self.root, REPO)), 1)

    def test_malformed_yaml_is_left_to_p43_without_traceback(self):
        text = (
            "on: [push]\n"
            "jobs:\n"
            "  demo:\n"
            "    steps:\n"
            "      - run: 'unclosed\n"
        )
        self.assertEqual(self.lines(text), [])

    # ------------------------------------------------------------------ #
    # Checker integration and CLI
    # ------------------------------------------------------------------ #

    def test_cli_prints_zero_on_clean_and_one_on_fault(self):
        script = os.path.join(SCRIPTS, "check_workflow_timeouts.py")
        clean_root = os.path.join(self.root, "clean")
        self.write(self.rel, one_job(), root=clean_root)
        ok = subprocess.run(
            [sys.executable, script, clean_root, "--repo-name", REPO],
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(ok.stdout.splitlines()[-1], "0 findings")
        self.assertNotIn("Traceback", ok.stdout + ok.stderr)

        fault_root = os.path.join(self.root, "fault")
        self.write(self.rel, one_job(timeout=""), root=fault_root)
        bad = subprocess.run(
            [sys.executable, script, fault_root, "--repo-name", REPO],
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertEqual(
            bad.stdout.splitlines(),
            [
                '%s/%s:6: P83 job "demo" has no timeout-minutes (or is above 60)'
                % (REPO, self.rel),
                "1 findings",
            ],
        )
        self.assertNotIn("Traceback", bad.stdout + bad.stderr)

    def test_clones_sweep_groups_and_sorts_two_repos(self):
        script = os.path.join(SCRIPTS, "check_workflow_timeouts.py")
        root_repo = "KingVacua/pre-push-audit"
        self.write(self.rel, one_job(), root=self.root)
        clones = os.path.join(self.root, "clones")
        self.write(self.rel, one_job(timeout=""), root=os.path.join(clones, "demo"))
        self.write(self.rel, one_job(), root=os.path.join(clones, "other"))
        contract = os.path.join(self.root, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump(
                {"repos": {root_repo: {}, "KingVacua/demo": {}, "KingVacua/other": {}}},
                handle,
            )
        result = subprocess.run(
            [
                sys.executable,
                script,
                self.root,
                "--repo-name",
                root_repo,
                "--clones",
                clones,
                "--contract",
                contract,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                'KingVacua/demo/%s:6: P83 job "demo" has no timeout-minutes (or is above 60)'
                % self.rel,
                "1 findings",
            ],
        )
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_check_all_reports_p83_finding(self):
        self.write(self.rel, one_job(timeout=""))
        found = [item for item in check_all.check_repo(self.root, REPO) if item[2] == "P83"]
        self.assertEqual(
            found,
            [
                (
                    REPO + "/" + self.rel,
                    6,
                    "P83",
                    'job "demo" has no timeout-minutes (or is above 60)',
                )
            ],
        )

    def test_broken_root_gives_plain_checker_finding_no_traceback(self):
        script = os.path.join(SCRIPTS, "check_workflow_timeouts.py")
        missing = os.path.join(self.root, "does-not-exist")
        result = subprocess.run(
            [sys.executable, script, missing, "--repo-name", REPO],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("checker:1: P83 the check itself failed"), lines[0])
        self.assertIn("K-95", lines[0])
        self.assertEqual(lines[1], "1 findings")
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_unknown_flag_gives_plain_error_line(self):
        script = os.path.join(SCRIPTS, "check_workflow_timeouts.py")
        self.write(self.rel, one_job())
        result = subprocess.run(
            [sys.executable, script, self.root, "--repo-name", REPO, "--bogus"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        lines = result.stderr.splitlines()
        self.assertEqual(len(lines), 1, result.stderr)
        self.assertTrue(lines[0].startswith("Error: "), lines[0])
        self.assertNotIn("Traceback", result.stderr)

    def test_shipped_workflows_pass_p83_and_checker_is_wired(self):
        self.assertEqual(wt.check(ROOT, "KingVacua/pre-push-audit"), [])
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_workflow_timeouts.py", workflow)


if __name__ == "__main__":
    unittest.main()
