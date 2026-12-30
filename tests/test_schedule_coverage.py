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


def run_record(run_id=101, conclusion="success", created_at=RECENT, workflow=None, name=None):
    record = {"id": run_id, "conclusion": conclusion, "created_at": created_at}
    if workflow is not None:
        record["workflow"] = workflow
    if name is not None:
        record["name"] = name
    return record


def record_by_file(records):
    return {item["workflow"].rsplit("/", 1)[-1]: item for item in records}


class ScheduleCoverageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.snapshot = os.path.join(self.temp.name, "schedule-coverage.json")
        self.review = os.path.join(self.temp.name, "docs", "schedule-gaps.md")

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
        baseline = sca.scan_local(REPO, repo_root, StubClient(), NOW)
        sca.write_snapshot_file(self.snapshot, baseline)
        return contract, clones

    def run_main(self, args, client):
        args = list(args)
        if "--snapshot" not in args:
            args += ["--snapshot", self.snapshot]
        if "--review" not in args:
            args += ["--review", self.review]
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
        self.assertIn("snapshot: 0 added, 0 removed", summary)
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

    # --- break tests: break a fixture on purpose and prove the audit catches it ---

    def test_break_dropped_schedule_between_scans_is_hard_gap(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "clean"))
        flow = os.path.join(clones, "Fixture", ".github", "workflows", "clean.yml")
        with open(flow, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace(
            "  schedule:\n    - cron: '33 10 * * 3'\n", ""
        )
        self.assertNotEqual(broken, text)
        self.assertIn("33 10 * * 3", text)  # the first cron was legal
        with open(flow, "w", encoding="utf-8") as handle:
            handle.write(broken)

        args = ["--contract", contract, "--clones", clones, "--check"]
        client = StubClient({(REPO, ".github/workflows/clean.yml"): run_record(7)})
        code, out, err = self.run_main(args, client)
        self.assertEqual(code, 1, out + err)
        self.assertIn("clean.yml", out)
        self.assertIn("removed scheduled workflow", out)
        self.assertIn("1 hard gaps", out)
        entries, found = sca.load_snapshot(self.snapshot)
        self.assertTrue(found)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["workflow"], ".github/workflows/clean.yml")

    def test_break_huge_timeout_is_hard_gap(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "clean"))
        flow = os.path.join(clones, "Fixture", ".github", "workflows", "clean.yml")
        with open(flow, encoding="utf-8") as handle:
            text = handle.read()
        broken = text.replace("timeout-minutes: 10", "timeout-minutes: 999")
        self.assertNotEqual(broken, text)
        with open(flow, "w", encoding="utf-8") as handle:
            handle.write(broken)

        args = ["--contract", contract, "--clones", clones, "--check"]
        client = StubClient({(REPO, ".github/workflows/clean.yml"): run_record(7)})
        code, out, err = self.run_main(args, client)
        self.assertEqual(code, 1, out + err)
        self.assertIn("clean.yml", out)
        self.assertIn("timeout-minutes 999", out)
        self.assertIn("above 60", out)

    def test_break_newest_run_from_other_workflow_same_name_is_hard_gap(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "clean"))
        wrong_run = run_record(
            88,
            "success",
            RECENT,
            workflow=".github/workflows/other.yml",
            name="Clean scheduled workflow",
        )
        args = ["--contract", contract, "--clones", clones, "--check"]
        client = StubClient({(REPO, ".github/workflows/clean.yml"): wrong_run})
        code, out, err = self.run_main(args, client)
        self.assertEqual(code, 1, out + err)
        self.assertIn("clean.yml", out)
        self.assertIn("newest run on main is for another workflow", out)
        self.assertIn(".github/workflows/other.yml", out)
        self.assertIn("1 hard gaps", out)

    # --- snapshot and review file tests ---

    def test_added_workflow_is_printed_and_snapshot_changes_only_with_flag(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "clean"))
        flow = os.path.join(clones, "Fixture", ".github", "workflows", "new.yml")
        with open(flow, "w", encoding="utf-8") as handle:
            handle.write(
                "name: New scheduled workflow\n"
                "on:\n"
                "  schedule:\n"
                "    - cron: '15 8 * * *'\n"
                "  workflow_dispatch:\n"
                "jobs:\n"
                "  run:\n"
                "    runs-on: ubuntu-latest\n"
                "    timeout-minutes: 10\n"
                "    steps:\n"
                "      - run: echo new\n"
            )
        base = ".github/workflows/"
        runs = {
            (REPO, base + "clean.yml"): run_record(7),
            (REPO, base + "new.yml"): run_record(8),
        }
        args = ["--contract", contract, "--clones", clones]
        code, out, err = self.run_main(args, StubClient(runs))
        self.assertEqual(code, 0, out + err)
        self.assertIn("snapshot: 1 added, 0 removed", out)
        self.assertIn("new.yml", out)
        self.assertIn("--write-snapshot", out)
        entries, _found = sca.load_snapshot(self.snapshot)
        self.assertEqual(len(entries), 1)
        with open(self.review, encoding="utf-8") as handle:
            review = handle.read()
        self.assertIn("added scheduled workflow", review)
        self.assertIn("new.yml", review)

        code, out, err = self.run_main(args + ["--write-snapshot"], StubClient(runs))
        self.assertEqual(code, 0, out + err)
        self.assertIn("Snapshot written", out)
        entries, _found = sca.load_snapshot(self.snapshot)
        self.assertEqual(len(entries), 2)

        code, out, err = self.run_main(args + ["--check"], StubClient(runs))
        self.assertEqual(code, 0, out + err)
        self.assertIn("snapshot: 0 added, 0 removed", out)

    def test_review_file_has_one_row_per_soft_gap_and_regenerates(self):
        contract, clones = self._make_contract(os.path.join(FIXTURES, "gaps"))
        base = ".github/workflows/"
        runs = {
            (REPO, base + "unparsable.yml"): run_record(1),
            (REPO, base + "no_timeout.yml"): run_record(2),
            (REPO, base + "missing_run.yml"): None,
            (REPO, base + "no_dispatch.yml"): run_record(4),
            (REPO, base + "monthly.yml"): run_record(5),
            (REPO, base + "failed_run.yml"): run_record(6, "failure"),
        }
        args = ["--contract", contract, "--clones", clones]
        code, out, err = self.run_main(args, StubClient(runs))
        self.assertEqual(code, 0, out + err)
        with open(self.review, encoding="utf-8") as handle:
            review = handle.read()
        self.assertIn("| Repo | Workflow file | Gap kind | What fixing it means |", review)
        self.assertIn(".github/workflows/no_dispatch.yml", review)
        self.assertIn("no workflow_dispatch", review)
        self.assertIn(".github/workflows/monthly.yml", review)
        self.assertIn("less often than weekly", review)
        self.assertIn(".github/workflows/failed_run.yml", review)
        self.assertIn("newest run failed", review)
        self.assertEqual(sum(1 for line in review.splitlines() if line.startswith("| KingVacua/")), 3)

        flow = os.path.join(clones, "Fixture", ".github", "workflows", "no_dispatch.yml")
        with open(flow, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace("  schedule:\n", "  workflow_dispatch:\n  schedule:\n", 1)
        with open(flow, "w", encoding="utf-8") as handle:
            handle.write(text)

        code, out, err = self.run_main(args, StubClient(runs))
        self.assertEqual(code, 0, out + err)
        with open(self.review, encoding="utf-8") as handle:
            review = handle.read()
        self.assertNotIn(".github/workflows/no_dispatch.yml", review)
        self.assertIn(".github/workflows/monthly.yml", review)
        self.assertIn(".github/workflows/failed_run.yml", review)


if __name__ == "__main__":
    unittest.main()
