"""Tests for rule P59: real waits under tight or shared step timeouts."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "time_fragility")
sys.path.insert(0, SCRIPTS)

import check_time_fragility as ctf  # noqa: E402


class TimeFragilityTest(unittest.TestCase):
    def fixture(self, name):
        return os.path.join(FIXTURES, name)

    def run_cli(self, args):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "check_time_fragility.py")] + list(args),
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_short_timeout_with_sleep_fails_p59(self):
        root = self.fixture("short_sleep")
        details = ctf.check_repo_details(root, "KingVacua/Fixture")
        kinds = {item["kind"] for item in details}
        self.assertIn("short_timeout_sleep", kinds, details)
        self.assertIn("shared_timeout_sleep", kinds, details)
        short = next(item for item in details if item["kind"] == "short_timeout_sleep")
        self.assertEqual(short["file"], "tests/timeout_sleep_test.py")
        self.assertEqual(short["line"], 8)
        self.assertEqual(short["sleep"], "time.sleep(2)")
        self.assertEqual(short["timeout"], 0.05)
        self.assertEqual(short["threshold"], 1.0)
        self.assertIn("time.sleep(2)", short["message"])
        self.assertIn("0.05", short["message"])
        self.assertIn("K-77", short["message"])
        result = self.run_cli([root, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "KingVacua/Fixture/tests/timeout_sleep_test.py:8: P59",
            result.stdout,
        )

    def test_short_timeout_with_subprocess_fails_p59(self):
        root = self.fixture("short_subprocess")
        details = ctf.check_repo_details(root, "KingVacua/Fixture")
        self.assertEqual(len(details), 1, details)
        finding = details[0]
        self.assertEqual(finding["kind"], "short_timeout_subprocess")
        self.assertEqual(finding["line"], 7)
        self.assertIn("subprocess.run", finding["subprocess"])
        self.assertEqual(finding["timeout"], 0.2)
        self.assertIn("subprocess.run", finding["message"])
        self.assertIn("0.2", finding["message"])
        result = self.run_cli([root, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "KingVacua/Fixture/tests/timeout_subprocess_test.py:7: P59",
            result.stdout,
        )

    def test_shared_timeout_with_sleep_fails_p59(self):
        root = self.fixture("shared_timeout_sleep")
        details = ctf.check_repo_details(root, "KingVacua/Fixture")
        kinds = [item["kind"] for item in details]
        self.assertEqual(kinds, ["shared_timeout_sleep"], details)
        finding = details[0]
        self.assertEqual(finding["line"], 8)
        self.assertEqual(finding["sleep"], "time.sleep(1)")
        self.assertEqual(finding["timeout"], 5.0)
        self.assertIn("one step timeout 5s applies to all steps", finding["message"])
        self.assertIn("time.sleep(1)", finding["message"])
        result = self.run_cli([root, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_clean_fixture_passes_p59(self):
        root = self.fixture("clean_timeout")
        self.assertEqual(ctf.check_repo_details(root, "KingVacua/Fixture"), [])
        result = self.run_cli([root, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)

    def test_threshold_option_changes_result(self):
        root = self.fixture("short_subprocess")
        default = self.run_cli([root, "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(default.returncode, 1, default.stdout + default.stderr)
        raised = self.run_cli(
            [root, "--repo-name", "KingVacua/Fixture", "--threshold", "0.01"]
        )
        self.assertEqual(raised.returncode, 0, raised.stdout + raised.stderr)
        self.assertIn("0 findings", raised.stdout)

    def test_json_output_is_machine_readable(self):
        root = self.fixture("short_subprocess")
        result = self.run_cli([root, "--repo-name", "KingVacua/Fixture", "--json"])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["rule"], "P59")
        self.assertEqual(payload["cause"], "K-77")
        self.assertEqual(payload["threshold"], 1.0)
        self.assertEqual(payload["summary"]["findings"], 1)
        finding = payload["findings"][0]
        self.assertEqual(finding["file"], "tests/timeout_subprocess_test.py")
        self.assertEqual(finding["line"], 7)
        self.assertEqual(finding["timeout"], 0.2)
        self.assertIn("subprocess.run", finding["subprocess"])

    def test_all_repos_reads_contract_and_scans_clones(self):
        with tempfile.TemporaryDirectory() as temp:
            contract = os.path.join(temp, "contract.json")
            with open(contract, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "repos": {
                            "KingVacua/Clean": {"role": "app", "needs": []},
                            "KingVacua/Bad": {"role": "app", "needs": []},
                        }
                    },
                    handle,
                )
            clones = os.path.join(temp, "clones")
            for repo, body in (
                (
                    "Clean",
                    "from customer_rehearsal import rehearse\n\n"
                    "def test_fast():\n"
                    "    rehearse(step_timeout=10)\n",
                ),
                (
                    "Bad",
                    "import time\nfrom customer_rehearsal import rehearse\n\n"
                    "def test_sleeps():\n"
                    "    time.sleep(2)\n"
                    "    rehearse(step_timeout=0.05)\n",
                ),
            ):
                folder = os.path.join(clones, repo, "tests")
                os.makedirs(folder)
                with open(os.path.join(folder, "test_sample.py"), "w", encoding="utf-8") as handle:
                    handle.write(body)
            result = self.run_cli(
                [
                    "--all-repos",
                    "--contract",
                    contract,
                    "--clones",
                    clones,
                    "--json",
                ]
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            payload = json.loads(result.stdout)
            self.assertTrue(payload["all_repos"])
            self.assertEqual(payload["summary"]["repositories"], 2)
            self.assertEqual(payload["summary"]["repositories_with_findings"], 1)
            repos = {item["repo"]: item for item in payload["repositories"]}
            self.assertEqual(repos["KingVacua/Clean"]["findings"], [])
            self.assertEqual(repos["KingVacua/Bad"]["status"], "ok")
            self.assertTrue(repos["KingVacua/Bad"]["findings"])
            self.assertIn("KingVacua/Bad", result.stdout)

    def test_canonical_repo_passes_p59(self):
        self.assertEqual(ctf.check_repo_details(ROOT, "KingVacua/pre-push-audit"), [])
        result = self.run_cli([ROOT, "--repo-name", "KingVacua/pre-push-audit"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)


if __name__ == "__main__":
    unittest.main()
