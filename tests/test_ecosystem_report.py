"""Tests for scripts/ecosystem_report.py."""

import base64
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ecosystem_report as eco  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, 0, tzinfo=dt.timezone.utc)

GOOD_WORKFLOW = """# Purpose: Run the repository checks.
# State: live
name: ci
on:
  push:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
"""

BAD_WORKFLOW = """name: broken
on:
  push:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
"""

SCHEDULED_WORKFLOW = """# Purpose: Run a scheduled check.
# State: live
name: nightly
on:
  schedule:
    - cron: '0 12 * * *'
  push:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
"""


def run(name="ci", conclusion="success", sha="abcdef1234567890", created="2026-12-16T10:00:00Z", run_id=None):
    data = {
        "name": name,
        "conclusion": conclusion,
        "status": "completed",
        "head_sha": sha,
        "created_at": created,
    }
    if run_id is not None:
        data["id"] = run_id
    return data


def repo_data(workflows=None, newest=None, failed=None, pulls=None, scheduled=None, exemptions=None, jobs=None, logs=None):
    return {
        "workflows": {"ci.yml": GOOD_WORKFLOW} if workflows is None else workflows,
        "newest": [run()] if newest is None else newest,
        "failed": [] if failed is None else failed,
        "pulls": [] if pulls is None else pulls,
        "scheduled": {} if scheduled is None else scheduled,
        "exemptions": exemptions,
        "jobs": {} if jobs is None else jobs,
        "logs": {} if logs is None else logs,
    }


class FakeClient:
    """A small GitHub API fake for the paths the report reads."""

    def __init__(self, repos, errors=None, scheduled_errors=None):
        self.repos = repos
        self.errors = errors or {}
        self.scheduled_errors = scheduled_errors or {}
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 4 or parts[0] != "repos":
            raise AssertionError("unexpected API path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        query = urllib.parse.parse_qs(parsed.query)
        if repo in self.errors:
            raise self.errors[repo]
        data = self.repos[repo]

        if rest == "actions/runs":
            if query.get("status", [""])[0] == "failure":
                failed = data.get("failed", [])
                return {"total_count": len(failed), "workflow_runs": failed}
            newest = data.get("newest", [])
            return {"total_count": len(newest), "workflow_runs": newest}

        if rest.startswith("actions/runs/") and rest.endswith("/jobs"):
            run_id = rest.split("/")[2]
            return {"jobs": data.get("jobs", {}).get(run_id, [])}

        if rest == "pulls":
            page = int(query.get("page", ["1"])[0])
            return data.get("pulls", []) if page == 1 else []

        if rest == "contents/.github/workflows":
            return [
                {"name": name, "path": ".github/workflows/" + name, "type": "file"}
                for name in sorted(data.get("workflows", {}))
            ]

        if rest.startswith("contents/.github/workflows/"):
            name = rest.split("/")[-1]
            files = data.get("workflows", {})
            if name not in files:
                raise eco.NotFound("HTTP 404 on GET %s" % path)
            return {
                "content": base64.b64encode(files[name].encode("utf-8")).decode("ascii"),
                "encoding": "base64",
            }

        if rest == "contents/.github/workflow-state-exemptions.txt":
            exemptions = data.get("exemptions")
            if exemptions is None:
                raise eco.NotFound("HTTP 404 on GET %s" % path)
            return {
                "content": base64.b64encode(exemptions.encode("utf-8")).decode("ascii"),
                "encoding": "base64",
            }

        if rest.startswith("actions/workflows/") and rest.endswith("/runs"):
            if repo in self.scheduled_errors:
                raise self.scheduled_errors[repo]
            filename = rest.split("/")[2]
            runs = data.get("scheduled", {}).get(filename, [])
            return {"total_count": len(runs), "workflow_runs": runs}

        raise AssertionError("unexpected API path: %s" % path)

    def download(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 7 or parts[0] != "repos" or parts[3:5] != ["actions", "jobs"] or parts[6] != "logs":
            raise AssertionError("unexpected download path: %s" % path)
        repo = parts[1] + "/" + parts[2]
        job_id = parts[5]
        logs = self.repos.get(repo, {}).get("logs", {})
        if job_id not in logs:
            raise eco.ApiError("HTTP 404 on GET %s" % path)
        return logs[job_id].encode("utf-8")


class EcosystemReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.contract = os.path.join(self.tmp, "contract.json")
        self.out_md = os.path.join(self.tmp, "status", "ecosystem-report.md")
        self.out_json = os.path.join(self.tmp, "status", "ecosystem-report.json")
        self.customers = os.path.join(self.tmp, "customers")
        os.makedirs(self.customers)
        self.flakes = os.path.join(self.tmp, "flakes.json")

    def write_contract(self, repos):
        with open(self.contract, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 1, "repos": {repo: {} for repo in repos}}, handle)

    def run_main(self, client, out_md=None, out_json=None, customers_dir=None, flakes=None):
        args = [
            "--contract",
            self.contract,
            "--out-md",
            out_md or self.out_md,
            "--out-json",
            out_json or self.out_json,
            "--summary",
            "",
        ]
        args += ["--customers-dir", customers_dir or self.customers]
        args += ["--flakes", flakes or self.flakes]
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = eco.main(args, client=client, now=NOW)
        return code, out.getvalue(), err.getvalue()

    def read_json(self):
        with open(self.out_json, encoding="utf-8") as handle:
            return json.load(handle)

    def read_md(self):
        with open(self.out_md, encoding="utf-8") as handle:
            return handle.read()

    def test_all_repos_green_writes_both_files_newest_first(self):
        self.write_contract(["KingVacua/Alpha", "KingVacua/Beta"])
        client = FakeClient(
            {
                "KingVacua/Alpha": repo_data(
                    newest=[run(sha="1111111000000000", created="2026-12-16T11:00:00Z")]
                ),
                "KingVacua/Beta": repo_data(
                    newest=[run(sha="2222222000000000", created="2026-12-16T08:00:00Z")]
                ),
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        payload = self.read_json()
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["generated_at"], "2026-12-16T12:00:00Z")
        self.assertEqual([row["repo"] for row in payload["repos"]], ["KingVacua/Alpha", "KingVacua/Beta"])
        for row in payload["repos"]:
            self.assertEqual(row["status"], "read")
            self.assertEqual(row["failed_runs_last_7_days"], {"count": 0, "workflows": {}})
            self.assertEqual(row["p24_findings"], 0)
            self.assertEqual(row["p25_findings"], 0)
            self.assertEqual(row["open_dependabot_prs"], 0)
            self.assertEqual(row["late_scheduled_workflows"], [])
        markdown = self.read_md()
        self.assertLess(markdown.index("## KingVacua/Alpha"), markdown.index("## KingVacua/Beta"))
        self.assertIn("Repositories: 2 (read: 2, not read: 0)", markdown)
        self.assertIn("- Newest main run: success; commit 1111111; 2026-12-16 11:00 UTC; workflow ci.", markdown)
        self.assertIn("- Failed runs on main in the last 7 days: 0.", markdown)
        self.assertIn("- P24 findings: 0.", markdown)
        self.assertIn("- P25 findings: 0.", markdown)
        self.assertIn(
            "- Flakes in the last 30 days: 0; repeats: 0; worst test: none.",
            markdown,
        )

    def test_one_red_repo_is_named_and_every_other_repo_continues(self):
        self.write_contract(["KingVacua/Alpha", "KingVacua/Red"])
        client = FakeClient(
            {
                "KingVacua/Alpha": repo_data(
                    newest=[run(sha="1111111000000000", created="2026-12-16T11:00:00Z")]
                ),
                "KingVacua/Red": repo_data(
                    workflows={"broken.yml": BAD_WORKFLOW},
                    newest=[run(name="broken", conclusion="failure", sha="3333333000000000")],
                    failed=[
                        run(name="self-check", conclusion="failure"),
                        run(name="self-check", conclusion="failure"),
                        run(name="pre-push audit", conclusion="failure"),
                    ],
                ),
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        payload = self.read_json()
        rows = {row["repo"]: row for row in payload["repos"]}
        red = rows["KingVacua/Red"]
        self.assertEqual(red["status"], "read")
        self.assertEqual(red["newest_run"]["conclusion"], "failure")
        self.assertEqual(red["failed_runs_last_7_days"]["count"], 3)
        self.assertEqual(
            red["failed_runs_last_7_days"]["workflows"],
            {"pre-push audit": 1, "self-check": 2},
        )
        self.assertEqual(red["p24_findings"], 1)
        self.assertEqual(red["p25_findings"], 2)
        self.assertEqual(rows["KingVacua/Alpha"]["status"], "read")
        self.assertEqual(rows["KingVacua/Alpha"]["newest_run"]["conclusion"], "success")
        markdown = self.read_md()
        self.assertIn(
            "- Failed runs on main in the last 7 days: 3 (pre-push audit (1), self-check (2)).",
            markdown,
        )
        self.assertIn("- P24 findings: 1.", markdown)
        self.assertIn("- P25 findings: 2.", markdown)

    def test_quota_failures_are_counted_separately_from_real_failures(self):
        self.write_contract(["KingVacua/Alpha"])
        client = FakeClient(
            {
                "KingVacua/Alpha": repo_data(
                    failed=[
                        run(run_id=1, name="ci", conclusion="failure"),
                        run(run_id=2, name="ci", conclusion="failure"),
                        run(run_id=3, name="deploy", conclusion="failure"),
                    ],
                    jobs={
                        "1": [{"id": 501, "conclusion": "failure"}],
                        "2": [{"id": 502, "conclusion": "failure"}],
                        "3": [{"id": 503, "conclusion": "failure"}],
                    },
                    logs={
                        "501": "Error: HTTP 403: API rate limit exceeded",
                        "502": "Error: missing config file",
                        "503": "You have exceeded a secondary rate limit.",
                    },
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        row = self.read_json()["repos"][0]
        self.assertEqual(
            row["failed_runs_last_7_days"],
            {"count": 1, "workflows": {"ci": 1}},
        )
        self.assertEqual(
            row["quota_failures_last_7_days"],
            {"count": 2, "workflows": {"ci": 1, "deploy": 1}},
        )
        markdown = self.read_md()
        self.assertIn(
            "- Failed runs on main in the last 7 days: 1 (ci (1)).", markdown
        )
        self.assertIn(
            "- API quota failures skipped on main in the last 7 days: 2 (ci (1), deploy (1)).",
            markdown,
        )

    def test_one_unreadable_repo_says_not_read_and_the_report_is_written(self):
        self.write_contract(["KingVacua/Alpha", "KingVacua/Lost"])
        client = FakeClient(
            {
                "KingVacua/Alpha": repo_data(
                    newest=[run(sha="1111111000000000", created="2026-12-16T11:00:00Z")]
                ),
                "KingVacua/Lost": repo_data(),
            },
            errors={"KingVacua/Lost": eco.ApiError("HTTP 500 on GET /repos/KingVacua/Lost/actions/runs")},
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        payload = self.read_json()
        rows = {row["repo"]: row for row in payload["repos"]}
        self.assertEqual(rows["KingVacua/Lost"]["status"], "not read")
        self.assertIn("HTTP 500", rows["KingVacua/Lost"]["reason"])
        self.assertEqual(rows["KingVacua/Alpha"]["status"], "read")
        markdown = self.read_md()
        self.assertIn("Repositories: 2 (read: 1, not read: 1)", markdown)
        self.assertIn("## KingVacua/Lost\n- Not read: HTTP 500", markdown)
        self.assertIn("## KingVacua/Alpha", markdown)
        self.assertIn("- Newest main run: success", markdown)

    def test_open_dependabot_pull_requests_are_counted(self):
        self.write_contract(["KingVacua/Alpha"])
        pulls = [
            {"user": {"login": "dependabot[bot]"}, "head": {"ref": "dependabot/actions/checkout"}},
            {"user": {"login": "dependabot[bot]"}, "head": {"ref": "dependabot/pip/requests"}},
            {"user": {"login": "someone"}, "head": {"ref": "dependabot/other"}},
            {"user": {"login": "Jermont"}, "head": {"ref": "fix/report"}},
            {"user": {"login": "renovate[bot]"}, "head": {"ref": "renovate/actions"}},
        ]
        client = FakeClient({"KingVacua/Alpha": repo_data(pulls=pulls)})
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        payload = self.read_json()
        self.assertEqual(payload["repos"][0]["open_dependabot_prs"], 3)
        self.assertIn("- Open Dependabot pull requests: 3.", self.read_md())

    def test_scheduled_check_can_say_not_measured(self):
        self.write_contract(["KingVacua/Alpha"])
        client = FakeClient(
            {"KingVacua/Alpha": repo_data(workflows={"nightly.yml": SCHEDULED_WORKFLOW})},
            scheduled_errors={"KingVacua/Alpha": eco.ApiError("HTTP 500 on scheduled runs")},
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        row = self.read_json()["repos"][0]
        self.assertEqual(row["status"], "read")
        self.assertEqual(row["late_scheduled_workflows"], "not measured")
        self.assertIn("- Scheduled workflows running late: not measured.", self.read_md())

    def test_customers_section_lists_overdue_customer(self):
        self.write_contract(["KingVacua/Alpha"])
        customers = os.path.join(self.tmp, "customers")
        folder = os.path.join(customers, "acme-old")
        os.makedirs(folder)
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: acme/old\n\n"
                "- Repository: https://github.com/acme/old\n"
                "- Start date: 2026-12-16\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: 1 finding (1 Low)\n"
                "- Last monthly report: 2026-11-01\n\n"
                "## Fixed\n\n"
                "- 2026-12-01: Pinned one action.\n"
            )
        shutil.copytree(
            os.path.join(ROOT, "customers", "EXAMPLE-owner-repo"),
            os.path.join(customers, "EXAMPLE-owner-repo"),
        )
        client = FakeClient({"KingVacua/Alpha": repo_data()})
        code, _out, err = self.run_main(client, customers_dir=customers)
        self.assertEqual(code, 0, err)
        markdown = self.read_md()
        self.assertIn("## Customers", markdown)
        self.assertNotIn("EXAMPLE-owner-repo", markdown)
        self.assertIn(
            "- acme-old: start 2026-12-16, fixes 1, last report 2026-11-01 (OVERDUE: 45 days)",
            markdown,
        )
        self.assertIn("NO REPORT FOR 2026-12", markdown)
        payload = self.read_json()
        self.assertEqual([row["folder"] for row in payload["customers"]], ["acme-old"])
        self.assertTrue(payload["customers"][0]["overdue"])
        self.assertTrue(payload["customers"][0]["missing_current_month"])
        self.assertEqual(payload["customers"][0]["report_month"], "2026-12")

    def test_weekly_report_notes_a_customer_without_a_current_month_report(self):
        self.write_contract(["KingVacua/Alpha"])
        customers = os.path.join(self.tmp, "customers")
        folder = os.path.join(customers, "acme-missing-month")
        os.makedirs(folder)
        with open(os.path.join(folder, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: acme/missing-month\n\n"
                "- Repository: https://github.com/acme/missing-month\n"
                "- Start date: 2026-12-01\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: 1 finding (1 Low)\n"
                "- Last monthly report: 2026-11-14\n\n"
                "## Fixed\n\n"
            )
        client = FakeClient({"KingVacua/Alpha": repo_data()})
        code, _out, err = self.run_main(client, customers_dir=customers)
        self.assertEqual(code, 0, err)
        markdown = self.read_md()
        self.assertIn("NO REPORT FOR 2026-12", markdown)
        row = self.read_json()["customers"][0]
        self.assertTrue(row["missing_current_month"])
        self.assertTrue(row["overdue"])

        os.makedirs(os.path.join(folder, "reports"))
        with open(os.path.join(folder, "reports", "2026-12.md"), "w", encoding="utf-8") as handle:
            handle.write("# Monthly report\n")
        code, _out, err = self.run_main(client, customers_dir=customers)
        self.assertEqual(code, 0, err)
        self.assertNotIn("NO REPORT FOR 2026-12", self.read_md())
        row = self.read_json()["customers"][0]
        self.assertFalse(row["missing_current_month"])
        self.assertFalse(row["overdue"])

    def test_example_customer_is_not_listed(self):
        self.write_contract(["KingVacua/Alpha"])
        customers = os.path.join(self.tmp, "customers")
        shutil.copytree(
            os.path.join(ROOT, "customers", "EXAMPLE-owner-repo"),
            os.path.join(customers, "EXAMPLE-owner-repo"),
        )
        client = FakeClient({"KingVacua/Alpha": repo_data()})
        code, _out, err = self.run_main(client, customers_dir=customers)
        self.assertEqual(code, 0, err)
        markdown = self.read_md()
        self.assertNotIn("EXAMPLE-owner-repo", markdown)
        folders = [row["folder"] for row in self.read_json()["customers"]]
        self.assertNotIn("EXAMPLE-owner-repo", folders)

    def test_schedules_section_puts_the_worst_workflow_first(self):
        self.write_contract(["KingVacua/Alpha"])
        daily = """# Purpose: Run a daily check.
# State: live
name: %s
on:
  schedule:
    - cron: '0 0 * * *'
  workflow_dispatch:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""
        def runs(count):
            return [
                {
                    "event": "schedule",
                    "created_at": (NOW - dt.timedelta(days=index)).replace(hour=0, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "conclusion": "success",
                }
                for index in range(count)
            ]
        client = FakeClient(
            {
                "KingVacua/Alpha": repo_data(
                    workflows={
                        "good.yml": daily % "good",
                        "bad.yml": daily % "bad",
                    },
                    scheduled={"good.yml": runs(30), "bad.yml": runs(6)},
                )
            }
        )
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        markdown = self.read_md()
        self.assertIn("## Schedules", markdown)
        self.assertIn("| KingVacua/Alpha | bad | 30 | 6 | 20% |", markdown)
        self.assertIn("| KingVacua/Alpha | good | 30 | 30 | 100% |", markdown)
        self.assertLess(markdown.index("| KingVacua/Alpha | bad |"), markdown.index("| KingVacua/Alpha | good |"))
        self.assertEqual(self.read_json()["schedules"]["workflows"][0]["verdict"], "dropped")

    def test_flake_ledger_summary_line_counts_flakes_repeats_and_worst_test(self):
        self.write_contract(["KingVacua/Alpha"])
        ledger = {
            "schema_version": 1,
            "flakes": [
                {
                    "repo": "KingVacua/Alpha",
                    "commit": "1" * 40,
                    "workflow": "ci",
                    "run_ids": [1, 2],
                    "first_failure_time": "2026-12-15T10:00:00Z",
                    "later_success_time": "2026-12-15T10:05:00Z",
                    "minutes_lost": 5.0,
                    "failing_test": "test_slow.SlowTest.test_one",
                    "assertion_text": "AssertionError: 1 != 2",
                    "status": "open",
                },
                {
                    "repo": "KingVacua/Alpha",
                    "commit": "2" * 40,
                    "workflow": "ci",
                    "run_ids": [3, 4],
                    "first_failure_time": "2026-12-16T10:00:00Z",
                    "later_success_time": "2026-12-16T10:05:00Z",
                    "minutes_lost": 5.0,
                    "failing_test": "test_slow.SlowTest.test_one",
                    "assertion_text": "AssertionError: 1 != 2",
                    "status": "open",
                },
                {
                    "repo": "KingVacua/Alpha",
                    "commit": "3" * 40,
                    "workflow": "ci",
                    "run_ids": [5, 6],
                    "first_failure_time": "2026-12-16T11:00:00Z",
                    "later_success_time": "2026-12-16T11:05:00Z",
                    "minutes_lost": 5.0,
                    "failing_test": "test_other.OtherTest.test_two",
                    "assertion_text": "AssertionError: 3 != 4",
                    "status": "open",
                },
            ],
        }
        with open(self.flakes, "w", encoding="utf-8") as handle:
            json.dump(ledger, handle)
        client = FakeClient({"KingVacua/Alpha": repo_data()})
        code, _out, err = self.run_main(client)
        self.assertEqual(code, 0, err)
        markdown = self.read_md()
        self.assertIn(
            "- Flakes in the last 30 days: 3; repeats: 1; worst test: KingVacua/Alpha test_slow.SlowTest.test_one (2).",
            markdown,
        )
        payload = self.read_json()
        self.assertEqual(payload["flakes"]["flakes"], 3)
        self.assertEqual(payload["flakes"]["repeats"], 1)
        self.assertEqual(payload["flakes"]["worst_test"]["count"], 2)

    def test_exit_one_only_when_a_report_file_cannot_be_written(self):
        self.write_contract(["KingVacua/Alpha"])
        client = FakeClient({"KingVacua/Alpha": repo_data()})
        bad_json = os.path.join(self.tmp, "not-a-file")
        os.makedirs(bad_json)
        code, _out, err = self.run_main(client, out_json=bad_json)
        self.assertEqual(code, 1)
        self.assertIn("Report not written", err)


if __name__ == "__main__":
    unittest.main()
