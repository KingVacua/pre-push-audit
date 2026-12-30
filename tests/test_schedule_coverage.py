"""Tests for scripts/schedule_coverage_audit.py (no network)."""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import schedule_coverage_audit as sca  # noqa: E402
import schedule_map  # noqa: E402
import workflow_text  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "schedule_coverage")
NOW = dt.datetime(2026, 12, 30, 18, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Fixture"
RECENT = "2026-12-30T10:00:00Z"


class StubClient:
    """Fake GitHub API that returns recorded newest runs by workflow."""

    def __init__(self, runs_by_repo=None, fail_repos=None):
        self.runs_by_repo = runs_by_repo or {}
        self.fail_repos = set(fail_repos or [])
        self.calls = []

    def newest_run(self, repo, workflow):
        self.calls.append((repo, workflow))
        if repo in self.fail_repos:
            raise sca.ApiError("GitHub API refused the request (HTTP 403)")
        value = self.runs_by_repo.get((repo, workflow))
        if callable(value):
            value = value()
        return value


def run_record(run_id=101, conclusion="success", created_at=RECENT):
    return {"id": run_id, "conclusion": conclusion, "created_at": created_at}


def record_by_file(records):
    return {item["workflow"].rsplit("/", 1)[-1]: item for item in records}


class ScheduleCoverageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_known_crons_from_fixture(self):
        flow = os.path.join(
            FIXTURES, "known_crons", ".github", "workflows", "known_crons.yml"
        )
        with open(flow, encoding="utf-8") as handle:
            text = handle.read()
        doc = workflow_text.load_yaml(text)
        crons = [cron for cron, _line in schedule_map.schedules_from_doc(doc)]
        self.assertEqual(
            crons,
            [
                "0 9 * * *",
                "*/30 * * * *",
                "10,40 7-22 * * *",
                "25 9,12,15,18,21 * * *",
            ],
        )
        expected = {
            "0 9 * * *": ("every day 03:00 CT", "2026-12-31 03:00 CT"),
            "*/30 * * * *": ("every 30 minutes", "2026-12-30 12:30 CT"),
            "10,40 7-22 * * *": (
                "every day at minutes 10 and 40, 01:10 to 16:40 CT",
                "2026-12-30 12:10 CT",
            ),
            "25 9,12,15,18,21 * * *": (
                "every day at 03:25, 06:25, 09:25, 12:25 and 15:25 CT",
                "2026-12-30 12:25 CT",
            ),
            "33 10 * * 3": ("Wednesdays 04:33 CT", "2027-01-06 04:33 CT"),
        }
        for cron, (plain, next_fire) in expected.items():
            got = sca.describe_cron(cron, NOW)
            self.assertEqual(got["plain"], plain, cron)
            self.assertEqual(got["next_fire_ct"], next_fire, cron)

    def test_clean_fixture_has_no_gaps(self):
        root = os.path.join(FIXTURES, "clean")
        workflow = ".github/workflows/clean.yml"
        client = StubClient({(REPO, workflow): run_record(7)})
        records = sca.scan_local(REPO, root, client, NOW)
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["name"], "Clean scheduled workflow")
        self.assertEqual(record["hard_gaps"], [])
        self.assertEqual(record["soft_gaps"], [])
        self.assertTrue(record["workflow_dispatch"])
        self.assertEqual(record["crons"][0]["plain"], "Wednesdays 04:33 CT")
        self.assertEqual(record["jobs"], [{"name": "clean", "timeout_minutes": 10}])
        self.assertEqual(record["newest_run"]["id"], 7)
        self.assertEqual(client.calls, [(REPO, workflow)])

    def test_gap_fixtures_flag_each_gap_kind(self):
        root = os.path.join(FIXTURES, "gaps")
        base = ".github/workflows/"
        runs = {
            (REPO, base + "unparsable.yml"): run_record(1),
            (REPO, base + "no_timeout.yml"): run_record(2),
            (REPO, base + "missing_run.yml"): None,
            (REPO, base + "no_dispatch.yml"): run_record(4),
            (REPO, base + "monthly.yml"): run_record(5),
            (REPO, base + "failed_run.yml"): run_record(6, "failure"),
        }
        records = sca.scan_local(REPO, root, StubClient(runs), NOW)
        by_name = record_by_file(records)
        self.assertEqual(len(records), 6)

        bad = by_name["unparsable.yml"]
        self.assertEqual(len(bad["hard_gaps"]), 1)
        self.assertIn("unparsable cron", bad["hard_gaps"][0])
        self.assertEqual(bad["soft_gaps"], [])

        no_timeout = by_name["no_timeout.yml"]
        self.assertEqual(len(no_timeout["hard_gaps"]), 1)
        self.assertIn("no timeout-minutes", no_timeout["hard_gaps"][0])
        self.assertEqual(no_timeout["jobs"], [{"name": "run", "timeout_minutes": None}])

        missing = by_name["missing_run.yml"]
        self.assertEqual(len(missing["hard_gaps"]), 1)
        self.assertIn("no newest run on main in the last 7 days", missing["hard_gaps"][0])
        self.assertEqual(missing["soft_gaps"], [])

        no_dispatch = by_name["no_dispatch.yml"]
        self.assertEqual(no_dispatch["hard_gaps"], [])
        self.assertEqual(no_dispatch["soft_gaps"], ["no workflow_dispatch trigger"])

        monthly = by_name["monthly.yml"]
        self.assertEqual(monthly["hard_gaps"], [])
        self.assertEqual(len(monthly["soft_gaps"]), 1)
        self.assertIn("less often than weekly", monthly["soft_gaps"][0])

        failed = by_name["failed_run.yml"]
        self.assertEqual(failed["hard_gaps"], [])
        self.assertEqual(len(failed["soft_gaps"]), 1)
        self.assertIn("newest run on main failed", failed["soft_gaps"][0])

        report = sca.build_report(records, NOW)
        self.assertEqual(report["summary"]["hard_gaps"], 3)
        self.assertEqual(report["summary"]["soft_gaps"], 3)
        self.assertEqual(report["summary"]["scheduled_workflows"], 6)

    def _make_contract(self, repo_root):
        clones = os.path.join(self.temp.name, "clones")
        shutil.copytree(repo_root, os.path.join(clones, "Fixture"))
        contract = os.path.join(self.temp.name, "contract.json")
        with open(contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {REPO: {"role": "app"}}}, handle)
        return contract, clones

    def run_main(self, args, client):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sca.main(args, client=client, now=NOW)
        return code, out.getvalue(), err.getvalue()

    def test_report_mode_exits_zero_even_with_hard_gaps(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "gaps"))
        base = ".github/workflows/"
        runs = {
            (REPO, base + "missing_run.yml"): None,
            (REPO, base + "unparsable.yml"): run_record(1),
            (REPO, base + "no_timeout.yml"): run_record(2),
            (REPO, base + "no_dispatch.yml"): run_record(4),
            (REPO, base + "monthly.yml"): run_record(5),
            (REPO, base + "failed_run.yml"): run_record(6, "failure"),
        }
        args = ["--contract", contract, "--clones", clones]
        code, out, err = self.run_main(args, StubClient(runs))
        self.assertEqual(code, 0, out + err)
        summary = out.splitlines()[0]
        self.assertIn("6 scheduled workflows across 1 repos", summary)
        self.assertIn("3 hard gaps, 3 soft gaps", summary)
        self.assertIn("| Repo | Workflow |", out)

        code, out, err = self.run_main(args + ["--check"], StubClient(runs))
        self.assertEqual(code, 1, out + err)

    def test_check_mode_passes_with_only_soft_gaps(self):
        root = os.path.join(self.temp.name, "soft")
        source = os.path.join(FIXTURES, "gaps", ".github", "workflows")
        target = os.path.join(root, ".github", "workflows")
        os.makedirs(target)
        for name in ("no_dispatch.yml", "monthly.yml", "failed_run.yml"):
            shutil.copyfile(os.path.join(source, name), os.path.join(target, name))
        contract, clones = self._make_contract(root)
        base = ".github/workflows/"
        runs = {
            (REPO, base + "no_dispatch.yml"): run_record(4),
            (REPO, base + "monthly.yml"): run_record(5),
            (REPO, base + "failed_run.yml"): run_record(6, "failure"),
        }
        args = ["--contract", contract, "--clones", clones, "--check"]
        code, out, err = self.run_main(args, StubClient(runs))
        self.assertEqual(code, 0, out + err)
        self.assertIn("0 hard gaps, 3 soft gaps", out)

    def test_api_error_is_printed_not_hidden(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "clean"))
        args = ["--contract", contract, "--clones", clones, "--check"]
        client = StubClient(fail_repos=[REPO])
        code, out, err = self.run_main(args, client)
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 API errors", out.splitlines()[0])
        self.assertIn("API error: GitHub API refused the request (HTTP 403)", out)


if __name__ == "__main__":
    unittest.main()
