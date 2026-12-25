"""Tests for the Repository Organizer report auto-merge path (P93)."""

import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import organizer_report_merge as merge  # noqa: E402

REPO = "KingVacua/pre-push-audit"
BRANCH = "organizer-report-2026-12-24"
HEAD_SHA = "a" * 40


def report_pr(**extra):
    data = {
        "number": 301,
        "state": "open",
        "merged": False,
        "merged_at": None,
        "title": "Repository Organizer daily report for 2026-12-24",
        "body": "Daily report. <!-- organizer-report:auto-merge -->",
        "head": {"ref": BRANCH, "sha": HEAD_SHA},
        "base": {"ref": "main"},
    }
    data.update(extra)
    return data


def check(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


class FakeApi:
    def __init__(self, pr=None, checks=None, runs=None):
        self.pr = pr if pr is not None else report_pr()
        self.checks = list(checks or [])
        self.runs = list(runs or [])
        self.calls = []
        self.merges = []
        self.approvals = []

    def __call__(self, method, path, fields=None):
        self.calls.append((method, path, fields))
        if method == "GET" and re.search(r"/pulls/\d+$", path):
            return dict(self.pr)
        if method == "GET" and "/check-runs" in path:
            return {"check_runs": [dict(item) for item in self.checks]}
        if method == "GET" and "/actions/runs?" in path:
            return {"workflow_runs": [dict(item) for item in self.runs]}
        if method == "POST" and path.endswith("/approve"):
            self.approvals.append(path)
            return {}
        if method == "PUT" and path.endswith("/merge"):
            self.merges.append((path, fields))
            self.pr["merged"] = True
            self.pr["merged_at"] = "2026-12-24T12:00:00Z"
            self.pr["state"] = "closed"
            return {"merged": True, "sha": "b" * 40}
        raise AssertionError("unexpected API call: %s %s" % (method, path))


def run_merge(api, branch=BRANCH, timeout=30):
    lines = []
    code = merge.main(
        ["--repo", REPO, "--pr", "301", "--branch", branch, "--timeout", str(timeout)],
        api_call=api,
        sleep=lambda _seconds: None,
        clock=lambda: 0,
        out=lines.append,
    )
    return code, lines


class MergePathTest(unittest.TestCase):
    def test_green_report_pull_request_merges_once(self):
        api = FakeApi(
            checks=[check("audit"), check("Render the template and compare")]
        )
        code1, lines1 = run_merge(api)
        code2, lines2 = run_merge(api)
        self.assertEqual(code1, 0, lines1)
        self.assertEqual(code2, 0, lines2)
        self.assertEqual(len(api.merges), 1)
        self.assertIn(merge.MERGED_LINE, lines1)
        self.assertIn(merge.ALREADY_MERGED_LINE, lines2)
        self.assertEqual(api.merges[0][1]["sha"], HEAD_SHA)

    def test_failing_report_pull_request_stays_open_and_prints_waiting_line(self):
        api = FakeApi(
            checks=[check("audit"), check("Render the template and compare", conclusion="failure")]
        )
        code, lines = run_merge(api)
        self.assertEqual(code, 0, lines)
        self.assertEqual(api.merges, [])
        self.assertEqual(api.pr["state"], "open")
        self.assertEqual(lines, [merge.WAITING_LINE])

    def test_another_workflow_pull_request_is_not_merged(self):
        other = report_pr(
            title="A different bot change",
            body="Not a report.",
            head={"ref": "other-workflow-branch", "sha": HEAD_SHA},
        )
        api = FakeApi(pr=other, checks=[check("audit")])
        code, lines = run_merge(api, branch=None)
        self.assertEqual(code, 0, lines)
        self.assertEqual(api.merges, [])
        self.assertEqual(api.approvals, [])
        self.assertEqual(other["state"], "open")
        self.assertIn("will not merge it", lines[0])

    def test_pending_checks_time_out_to_the_waiting_line(self):
        api = FakeApi(checks=[check("audit", status="in_progress", conclusion=None)])
        code, lines = run_merge(api, timeout=0)
        self.assertEqual(code, 0, lines)
        self.assertEqual(api.merges, [])
        self.assertEqual(lines, [merge.WAITING_LINE])

    def test_report_pull_request_approves_only_its_own_pending_runs(self):
        api = FakeApi(
            checks=[check("audit")],
            runs=[
                {"id": 10, "head_sha": HEAD_SHA, "event": "pull_request",
                 "conclusion": "action_required", "pull_requests": [{"number": 301}]},
                {"id": 11, "head_sha": HEAD_SHA, "event": "pull_request",
                 "conclusion": "action_required", "pull_requests": [{"number": 999}]},
                {"id": 12, "head_sha": HEAD_SHA, "event": "pull_request",
                 "conclusion": "success", "pull_requests": [{"number": 301}]},
            ],
        )
        code, lines = run_merge(api)
        self.assertEqual(code, 0, lines)
        self.assertEqual(
            api.approvals, ["/repos/%s/actions/runs/10/approve" % REPO]
        )


class QuietDayWorkflowTest(unittest.TestCase):
    """Run the workflow shell step with no report changes and a fake gh."""

    WORKFLOW = os.path.join(ROOT, ".github", "workflows", "organizer-report.yml")

    def shell_block(self):
        with open(self.WORKFLOW, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        start = None
        for index, line in enumerate(lines):
            if line.strip() == "- name: Write the daily report and open the pull request":
                start = index
                break
        self.assertIsNotNone(start)
        run_index = None
        for index in range(start + 1, len(lines)):
            if lines[index].strip() == "run: |":
                run_index = index
                break
        self.assertIsNotNone(run_index)
        body = []
        for line in lines[run_index + 1:]:
            if line.strip() and not line.startswith(" " * 10):
                break
            body.append(line[10:] if line.startswith(" " * 10) else "")
        return "\n".join(body) + "\n"

    def test_quiet_day_opens_no_pull_request(self):
        script = self.shell_block()
        with tempfile.TemporaryDirectory() as folder:
            work = os.path.join(folder, "work")
            origin = os.path.join(folder, "origin.git")
            os.makedirs(os.path.join(work, "scripts"))
            os.makedirs(os.path.join(work, "config"))
            os.makedirs(origin)
            for name in ("repo_organizer.py", "organizer_core.py", "organizer_hosts.py"):
                shutil.copy2(os.path.join(SCRIPTS, name), os.path.join(work, "scripts", name))
            with open(
                os.path.join(ROOT, "config", "organizer.json"), encoding="utf-8"
            ) as handle:
                settings = json.load(handle)
            settings["enabled"] = False
            for entry in settings["repositories"]:
                entry["enabled"] = False
            with open(
                os.path.join(work, "config", "organizer.json"), "w", encoding="utf-8"
            ) as handle:
                json.dump(settings, handle)
            env = dict(os.environ)
            env.update(
                {
                    "GITHUB_REPOSITORY": REPO,
                    "GH_TOKEN": "fake",
                    "GITHUB_TOKEN": "fake",
                    "GITHUB_STEP_SUMMARY": os.path.join(folder, "summary.md"),
                    "GIT_AUTHOR_NAME": "organizer-report",
                    "GIT_AUTHOR_EMAIL": "organizer-report@invalid",
                    "GIT_COMMITTER_NAME": "organizer-report",
                    "GIT_COMMITTER_EMAIL": "organizer-report@invalid",
                }
            )
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=work, check=True, env=env)
            subprocess.run(["git", "config", "user.name", "test"], cwd=work, check=True, env=env)
            subprocess.run(["git", "config", "user.email", "test@invalid"], cwd=work, check=True, env=env)
            subprocess.run(["git", "add", "."], cwd=work, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=work, check=True, env=env)
            subprocess.run(["git", "init", "--bare", "-q", origin], check=True, env=env)
            subprocess.run(["git", "remote", "add", "origin", origin], cwd=work, check=True, env=env)
            subprocess.run(["git", "push", "-q", "origin", "main"], cwd=work, check=True, env=env)
            today = subprocess.run(
                ["date", "-u", "+%Y-%m-%d"], capture_output=True, text=True, check=True
            ).stdout.strip()
            branch = "organizer-report-" + today
            result = subprocess.run(
                [sys.executable, "scripts/repo_organizer.py", "--dry-run", "--save"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            subprocess.run(["git", "checkout", "-q", "-b", branch], cwd=work, check=True, env=env)
            subprocess.run(["git", "add", "reports/organizer"], cwd=work, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "report"], cwd=work, check=True, env=env)
            subprocess.run(["git", "push", "-q", "origin", branch], cwd=work, check=True, env=env)
            subprocess.run(["git", "checkout", "-q", "main"], cwd=work, check=True, env=env)
            bindir = os.path.join(folder, "bin")
            os.makedirs(bindir)
            gh = os.path.join(bindir, "gh")
            with open(gh, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\necho \"$@\" >> \"$GH_LOG\"\nexit 1\n")
            os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)
            log = os.path.join(folder, "gh.log")
            env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
            env["GH_LOG"] = log
            result = subprocess.run(
                ["bash", "-c", script],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("No new report files to commit.", result.stdout)
            self.assertFalse(os.path.exists(log), open(log).read() if os.path.exists(log) else "")
            self.assertIn("organizer_report_merge.py", script)
            self.assertLess(
                script.index("No new report files to commit."),
                script.index("organizer_report_merge.py"),
            )


class ReportKindTests(unittest.TestCase):
    """K-103: each report kind has its own strict branch, title and marker."""

    def test_group_report_pr_merges_only_for_its_own_kind(self):
        pr = report_pr(
            title="Monthly customer reports for 2026-12-25",
            body="Report. <!-- customers-watch:auto-merge -->",
            head={"ref": "customers-watch-2026-12-25", "sha": HEAD_SHA},
        )
        self.assertFalse(merge.is_organizer_report_pr(pr))
        self.assertFalse(merge.is_report_pr(pr, kind="flake-ledger"))
        self.assertTrue(
            merge.is_report_pr(pr, "customers-watch-2026-12-25", kind="customers-watch")
        )
        api = FakeApi(pr=pr, checks=[check("audit")])
        lines = []
        code = merge.main(
            [
                "--repo", REPO, "--pr", "301", "--branch", "customers-watch-2026-12-25",
                "--kind", "customers-watch", "--timeout", "30",
            ],
            api_call=api,
            sleep=lambda _seconds: None,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(api.merges), 1)

    def test_other_kind_matrix_row_is_not_merged(self):
        pr = report_pr(
            title="Weekly ecosystem report for 2026-12-25",
            body="Report. <!-- ecosystem-report:auto-merge -->",
            head={"ref": "ecosystem-report-2026-12-25", "sha": HEAD_SHA},
        )
        api = FakeApi(pr=pr)
        lines = []
        code = merge.main(
            [
                "--repo", REPO, "--pr", "301", "--branch", "ecosystem-report-2026-12-25",
                "--kind", "flake-ledger", "--timeout", "30",
            ],
            api_call=api,
            sleep=lambda _seconds: None,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(api.merges, [])
        self.assertTrue(any("not a" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
