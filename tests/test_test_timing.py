"""Tests for rule P58: tests must not use raw sleeps or wall-clock bounds."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_test_timing as ctt  # noqa: E402
import repeat_tests  # noqa: E402


class TestTimingTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        os.makedirs(os.path.join(self.root, "tests"))

    def tearDown(self):
        self.temp.cleanup()

    def write_test(self, text):
        path = os.path.join(self.root, "tests", "test_sample.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def write_gd_test(self, text):
        folder = os.path.join(self.root, "game", "tests")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "load_check.gd")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def findings(self):
        return ctt.check_repo(self.root, "KingVacua/Fixture")

    def run_cli(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_test_timing.py"),
                self.root,
                "--repo-name",
                "KingVacua/Fixture",
            ],
            capture_output=True,
            text=True,
        )

    def test_raw_sleep_is_a_finding(self):
        self.write_test("import time\n\ndef test_wait():\n    time.sleep(1)\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        label, line, rule, message = findings[0]
        self.assertEqual(label, "KingVacua/Fixture/tests/test_sample.py")
        self.assertEqual(line, 4)
        self.assertEqual(rule, "P58")
        self.assertIn("raw sleep", message)
        self.assertIn("K-75", message)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("KingVacua/Fixture/tests/test_sample.py:4: P58", result.stdout)

    def test_wall_clock_measurement_is_a_finding(self):
        self.write_test(
            "import time as clock\n\ndef test_elapsed():\n"
            "    start = clock.monotonic()\n    return start\n"
        )
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        _label, line, rule, message = findings[0]
        self.assertEqual(line, 4)
        self.assertEqual(rule, "P58")
        self.assertIn("wall-clock", message)
        self.assertIn("K-75", message)

    def test_from_time_import_sleep_is_a_finding(self):
        self.write_test("from time import sleep as pause\n\ndef test_x():\n    pause(1)\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("raw sleep", findings[0][3])

    def test_documented_exception_passes_and_missing_reason_fails(self):
        self.write_test(
            "import time\n\ndef test_x():\n"
            "    time.sleep(0.1)  # P58 allowed: reviewed timestamp check\n"
        )
        self.assertEqual(self.findings(), [])
        self.write_test("import time\n\ndef test_x():\n    time.sleep(0.1)  # P58 allowed:\n")
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("no reason", findings[0][3])

    def test_gdscript_wall_clock_measurement_is_a_finding(self):
        self.write_gd_test(
            "extends SceneTree\n\nfunc _run():\n"
            "\tvar start := Time.get_ticks_msec()\n"
            "\tif Time.get_ticks_msec() - start > 50:\n\t\tquit(1)\n"
        )
        findings = self.findings()
        self.assertEqual(len(findings), 2, findings)
        self.assertTrue(all(item[2] == "P58" for item in findings))
        self.assertTrue(all(item[1] in (4, 5) for item in findings))
        self.assertIn("wall-clock", findings[0][3])
        self.assertIn("K-150", findings[0][3])

    def test_gdscript_sleep_and_reviewed_marker(self):
        self.write_gd_test(
            "extends SceneTree\n\nfunc _run():\n"
            "\tOS.delay_msec(10)  # P58 allowed: reviewed soak step\n"
            "\tTime.get_ticks_usec()  # P58 allowed:\n"
        )
        findings = self.findings()
        self.assertEqual(len(findings), 1, findings)
        self.assertEqual(findings[0][1], 5)
        self.assertIn("no reason", findings[0][3])

    def write_scan_fixture(self, excluded_repo, repo_files):
        import json

        contract = os.path.join(self.temp.name, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump(
                {"repos": {name: {} for name in repo_files}},
                handle,
            )
        config = os.path.join(self.temp.name, "scan.json")
        with open(config, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "exclusions": {
                        excluded_repo: "remove when this repo passes check_test_timing.py"
                    },
                },
                handle,
            )
        clones = os.path.join(self.temp.name, "clones")
        for repo, files in repo_files.items():
            target = os.path.join(clones, repo.split("/", 1)[1])
            os.makedirs(os.path.join(target, "tests"), exist_ok=True)
            for rel, text in files.items():
                path = os.path.join(target, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
        return contract, config, clones

    def test_all_repos_scan_honors_the_named_exclusion(self):
        excluded = "KingVacua/VacuaInterval-RiftWardens"
        contract, config, clones = self.write_scan_fixture(
            excluded,
            {
                "KingVacua/Good": {
                    "tests/test_good.py": "def test_ok():\n    pass\n"
                },
                excluded: {
                    "tests/test_slow.py": (
                        "import time\n\ndef test_wait():\n    time.sleep(1)\n"
                    )
                },
            },
        )
        report = ctt.check_all_repos(contract, clones, config)
        self.assertEqual(report["summary"]["excluded"], 1)
        self.assertEqual(report["summary"]["checked"], 1)
        self.assertEqual(report["summary"]["findings"], 0)
        statuses = {item["repo"]: item["status"] for item in report["repos"]}
        self.assertEqual(statuses[excluded], "excluded")
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_test_timing.py"),
                "--all-repos",
                "--contract",
                contract,
                "--clones",
                clones,
                "--scan-config",
                config,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Skipped " + excluded, result.stdout)
        self.assertIn("0 findings", result.stdout)

    def test_scan_config_requires_a_reason(self):
        import json

        path = os.path.join(self.temp.name, "bad-config.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"exclusions": {"KingVacua/One": ""}}, handle)
        with self.assertRaises(ctt.TimingError):
            ctt.load_scan_config(path)

    def test_canonical_tests_pass_p58(self):
        self.assertEqual(ctt.check_repo(ROOT, "KingVacua/pre-push-audit"), [])
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_test_timing.py"),
                ROOT,
                "--repo-name",
                "KingVacua/pre-push-audit",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 findings", result.stdout)

    def test_repeat_default_is_at_least_twenty(self):
        self.assertGreaterEqual(repeat_tests.DEFAULT_REPEATS, 20)


if __name__ == "__main__":
    unittest.main()
