"""Tests for the nightly contract step in .github/workflows/check-workflows.yml."""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")
BEGIN = "# BEGIN CONTRACT STEP"
END = "# END CONTRACT STEP"

# A stand-in for scripts/contract.py: one exit code per command.
STUB = '''import sys

command = sys.argv[1]
if command == "state":
    sys.exit({state})
sys.exit({message})
'''


def contract_step():
    """Return the shell lines the nightly run uses for the contract.

    A missing block is a failure: the run would lose the guard in silence.
    """
    with open(WORKFLOW, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    for index, line in enumerate(lines):
        if line.strip() != BEGIN:
            continue
        indent = len(line) - len(line.lstrip())
        block = []
        for inner in lines[index + 1:]:
            if inner.strip() == END:
                return "\n".join(step[indent:] for step in block)
            block.append(inner)
        break
    raise AssertionError("%s has no %s block: the nightly run lost the contract guard." % (WORKFLOW, BEGIN))


class ContractStepTest(unittest.TestCase):
    """Run the exact shell lines the nightly workflow uses for the contract."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.work = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.work, "scripts"))
        self.summary = os.path.join(self.work, "summary.md")
        self.write(self.summary, "")
        self.stub(0, 0)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def stub(self, state, message):
        self.write(
            os.path.join(self.work, "scripts", "contract.py"),
            STUB.format(state=state, message=message),
        )

    def run_step(self):
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", contract_step()],
            cwd=self.work,
            env=dict(os.environ, GITHUB_STEP_SUMMARY=self.summary),
            capture_output=True,
            text=True,
        )

    def test_the_block_is_in_the_nightly_run(self):
        step = contract_step()
        self.assertIn("contract.py state", step)
        self.assertIn("contract.py message", step)
        self.assertNotIn("|| true", step)

    def test_a_clean_run_exits_zero(self):
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("exit code: 0", result.stdout)

    def test_an_open_need_is_a_report_not_a_failure(self):
        self.stub(1, 0)
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("exit code: 1 (1 means a need is still open)", result.stdout)

    def test_a_crash_in_state_stops_the_run(self):
        self.stub(2, 0)
        result = self.run_step()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("contract.py state exited 2", result.stderr)
        self.assertIn("this run stops", result.stderr)

    def test_a_crash_in_message_stops_the_run(self):
        self.stub(1, 3)
        result = self.run_step()
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_a_crash_in_message_after_a_clean_state_stops_the_run(self):
        self.stub(0, 4)
        result = self.run_step()
        self.assertEqual(result.returncode, 4, result.stderr)


if __name__ == "__main__":
    unittest.main()
