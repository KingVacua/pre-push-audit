"""Tests for rule P60: workflow schedule minute map across repositories."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(HERE, "fixtures", "schedule_map")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import pr_preflight  # noqa: E402
import schedule_map  # noqa: E402


def fixture_dir(name):
    return os.path.join(FIXTURES, name)


def fixture_tarball(name):
    """Pack one fixture checkout into a GitHub-style gzip tarball."""
    root = fixture_dir(name)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for filename in sorted(filenames):
                path = os.path.join(dirpath, filename)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                archive.add(path, arcname="KingVacua-Fixture-abc123/" + rel)
    return buffer.getvalue()


class FakeApiClient:
    """Return recorded tarballs and count one call per repository."""

    def __init__(self, tarballs=None, failure=None):
        self.tarballs = dict(tarballs or {})
        self.failure = failure
        self.calls = []

    def get_tarball(self, repo):
        self.calls.append(repo)
        if self.failure:
            path, message = self.failure
            if path == "/repos/%s/tarball" % repo:
                raise schedule_map.ApiError(message)
        return self.tarballs[repo]


class ScheduleMapTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = self.temp.name

    def run_cli(self, args):
        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "schedule_map.py")] + list(args),
            capture_output=True,
            text=True,
            timeout=60,
        )

    def contract(self, repos):
        path = os.path.join(self.tmp, "contract.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(
                {"repos": {repo: {"role": "app", "needs": []} for repo in repos}},
                handle,
            )
        return path

    def run_main(self, args, client):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = schedule_map.main(list(args), client=client)
        return code, out.getvalue(), err.getvalue()

    def test_star_and_step_and_list_expand_to_utc_pairs(self):
        pairs = schedule_map.parse_cron("* * * * *")
        self.assertEqual(len(pairs), 24 * 60)
        self.assertIn((0, 0), pairs)
        self.assertIn((23, 59), pairs)
        self.assertEqual(
            schedule_map.expand_field("*/15", 0, 59, "minute"),
            {0, 15, 30, 45},
        )
        self.assertEqual(
            schedule_map.expand_field("1,5,10-12", 0, 59, "minute"),
            {1, 5, 10, 11, 12},
        )
        self.assertEqual(
            schedule_map.expand_field("0-30/10", 0, 59, "minute"),
            {0, 10, 20, 30},
        )

    def test_invalid_cron_fields_fail_loudly(self):
        for cron in ("* * * *", "*/0 * * * *", "61 * * * *", "* 24 * * *"):
            with self.assertRaises(schedule_map.CronError):
                schedule_map.parse_cron(cron)

    def test_step_fixture_expands_to_fifteen_minute_pairs(self):
        result = schedule_map.scan_local_repo(fixture_dir("step"), "KingVacua/Fixture")
        self.assertEqual(result["parse_errors"], [])
        self.assertEqual(len(result["minutes"]), 24 * 4)
        minutes = {item["minute"] for item in result["minutes"]}
        self.assertEqual(minutes, {"%02d:%02d" % (h, m) for h in range(24) for m in (0, 15, 30, 45)})
        self.assertEqual(result["clashes"], [])
        self.assertEqual(result["busiest"]["minute"], "00:00")
        self.assertEqual(result["busiest"]["workflows"], 1)

    def test_range_fixture_expands_to_range_pairs(self):
        result = schedule_map.scan_local_repo(fixture_dir("range"), "KingVacua/Fixture")
        self.assertEqual(result["parse_errors"], [])
        minutes = {item["minute"] for item in result["minutes"]}
        self.assertEqual(minutes, {"04:10", "04:11", "04:12"})
        self.assertEqual(result["clashes"], [])

    def test_clash_fixture_fails_p60_with_repo_files_minute_and_cron(self):
        result = schedule_map.scan_local_repo(fixture_dir("clash"), "KingVacua/Fixture")
        self.assertEqual(len(result["clashes"]), 1, result)
        clash = result["clashes"][0]
        self.assertEqual(clash["minute"], "04:05")
        self.assertEqual(
            clash["workflows"],
            [".github/workflows/a.yml", ".github/workflows/b.yml"],
        )
        self.assertTrue(clash["shared_cron"])
        self.assertEqual(clash["cron_text"], "5 4 * * *")
        self.assertEqual(result["busiest"]["minute"], "04:05")
        self.assertEqual(result["busiest"]["workflows"], 2)
        run = self.run_cli([fixture_dir("clash"), "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn(
            "KingVacua/Fixture: .github/workflows/a.yml and .github/workflows/b.yml "
            "clash at 04:05 UTC (shared cron: 5 4 * * *)",
            run.stdout,
        )
        self.assertIn("Busiest minute by repository:", run.stdout)
        self.assertIn("| KingVacua/Fixture | 04:05 | 2 |", run.stdout)
        self.assertIn("1 clashes, 0 parse errors, 0 API errors", run.stdout)
        json_run = self.run_cli(
            [fixture_dir("clash"), "--repo-name", "KingVacua/Fixture", "--json"]
        )
        self.assertEqual(json_run.returncode, 1, json_run.stdout + json_run.stderr)
        payload = json.loads(json_run.stdout)
        self.assertEqual(payload["summary"]["clashes"], 1)
        self.assertEqual(payload["repos"][0]["clashes"][0]["minute"], "04:05")

    def test_clean_fixture_passes_p60(self):
        result = schedule_map.scan_local_repo(fixture_dir("clean"), "KingVacua/Fixture")
        self.assertEqual(result["clashes"], [])
        self.assertEqual(result["parse_errors"], [])
        run = self.run_cli([fixture_dir("clean"), "--repo-name", "KingVacua/Fixture"])
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("0 clashes, 0 parse errors, 0 API errors", run.stdout)
        self.assertIn("Busiest minute by repository:", run.stdout)

    def test_unparsable_file_is_printed_and_not_clean(self):
        result = schedule_map.scan_local_repo(
            fixture_dir("unparsable"), "KingVacua/Fixture"
        )
        self.assertEqual(len(result["parse_errors"]), 1)
        self.assertEqual(result["parse_errors"][0]["file"], ".github/workflows/bad.yml")
        run = self.run_cli(
            [fixture_dir("unparsable"), "--repo-name", "KingVacua/Fixture"]
        )
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn(".github/workflows/bad.yml", run.stdout)
        self.assertIn("cannot parse workflow", run.stdout)
        self.assertNotIn("Traceback", run.stdout + run.stderr)
        payload = schedule_map.build_report([result])
        self.assertEqual(payload["summary"]["parse_errors"], 1)
        json_run = self.run_cli(
            [fixture_dir("unparsable"), "--repo-name", "KingVacua/Fixture", "--json"]
        )
        self.assertEqual(json_run.returncode, 1, json_run.stdout + json_run.stderr)
        self.assertEqual(
            json.loads(json_run.stdout)["repos"][0]["parse_errors"][0]["file"],
            ".github/workflows/bad.yml",
        )

    def test_api_failure_is_plain_and_never_clean(self):
        with open(
            os.path.join(fixture_dir("api_failure"), "recorded.json"), encoding="utf-8"
        ) as handle:
            recorded = json.load(handle)["error"]
        contract = self.contract(["KingVacua/Fixture"])
        client = FakeApiClient(
            failure=(recorded["path"], recorded["message"])
        )
        code, out, err = self.run_main(
            ["--contract", contract, "--json"], client
        )
        self.assertEqual(code, 1, out + err)
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["api_errors"], 1)
        self.assertEqual(payload["repos"][0]["error"], recorded["message"])
        client = FakeApiClient(
            failure=(recorded["path"], recorded["message"])
        )
        code, out, err = self.run_main(["--contract", contract], client)
        self.assertEqual(code, 1, out + err)
        self.assertIn("KingVacua/Fixture: P60 API error:", out)
        self.assertIn("HTTP 500", out)
        self.assertIn("1 API errors", out)
        self.assertNotIn("0 clashes, 0 parse errors, 0 API errors", out)

    def test_all_repos_uses_one_bounded_tarball_call_per_repo(self):
        contract = self.contract(
            ["KingVacua/Clash", "KingVacua/Clean"]
        )
        client = FakeApiClient(
            {
                "KingVacua/Clash": fixture_tarball("clash"),
                "KingVacua/Clean": fixture_tarball("clean"),
            }
        )
        code, out, err = self.run_main(["--contract", contract], client)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(client.calls, ["KingVacua/Clash", "KingVacua/Clean"])
        self.assertIn(
            "KingVacua/Clash: .github/workflows/a.yml and .github/workflows/b.yml "
            "clash at 04:05 UTC (shared cron: 5 4 * * *)",
            out,
        )
        self.assertIn("| KingVacua/Clean | 03:07 | 1 |", out)
        self.assertIn("1 clashes, 0 parse errors, 0 API errors across 2 repositories.", out)

    def test_repo_option_scans_one_repo_and_json_has_ledger_fields(self):
        contract = self.contract(["KingVacua/Clash", "KingVacua/Clean"])
        client = FakeApiClient(
            {
                "KingVacua/Clash": fixture_tarball("clash"),
                "KingVacua/Clean": fixture_tarball("clean"),
            }
        )
        code, out, err = self.run_main(
            ["--contract", contract, "--repo", "KingVacua/Clean", "--json"], client
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(client.calls, ["KingVacua/Clean"])
        payload = json.loads(out)
        self.assertEqual(payload["rule"], "P60")
        self.assertEqual(payload["cause"], "K-79")
        self.assertEqual(payload["summary"]["repos"], 1)
        self.assertEqual(payload["summary"]["clashes"], 0)
        self.assertEqual(payload["repos"][0]["repo"], "KingVacua/Clean")
        self.assertEqual(payload["repos"][0]["busiest"]["minute"], "03:07")

    def test_preflight_uses_shared_schedule_scan_function(self):
        self.assertIs(pr_preflight.schedule_map, schedule_map)
        self.assertIn("scan_local_repo", pr_preflight.__doc__ or "")
        self.assertIn("scan_local_repo", schedule_map.scan_repo.__doc__ or "")

    def test_check_all_wires_p60(self):
        self.assertIn(("P60", "schedule_map.py"), check_all.RULE_SCRIPTS)
        findings = schedule_map.check_repo(fixture_dir("clash"), "KingVacua/Fixture")
        self.assertEqual(len(findings), 1)
        label, line, rule, message = findings[0]
        self.assertEqual(rule, "P60")
        self.assertEqual(label, "KingVacua/Fixture/.github/workflows/b.yml")
        self.assertGreaterEqual(line, 1)
        self.assertIn(".github/workflows/a.yml", message)
        self.assertIn("04:05 UTC", message)
        self.assertIn("shared cron: 5 4 * * *", message)
        wired = check_all.check_repo(
            fixture_dir("clash"),
            "KingVacua/Fixture",
            include_state=False,
            include_freshness=False,
        )
        self.assertTrue(any(item[2] == "P60" for item in wired), wired)


if __name__ == "__main__":
    unittest.main()
