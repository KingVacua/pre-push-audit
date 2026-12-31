"""Tests for scripts/pr_preflight.py with recorded GitHub API fixtures."""

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures", "pr_preflight")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ecosystem_report as eco  # noqa: E402
import pr_preflight  # noqa: E402

NOW = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
NEXT_DAY = dt.datetime(2026, 12, 21, 12, 0, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Fixture"
ISSUE_REPO = "KingVacua/pre-push-audit"


class FixtureClient:
    """Read recorded PR fixtures and keep issue state in memory."""

    def __init__(self, case, fail_open_pulls=False):
        self.case = case
        with open(os.path.join(FIXTURES, case, "recorded.json"), encoding="utf-8") as handle:
            self.data = json.load(handle)
        self.open_pulls = [dict(item) for item in self.data.get("open_pulls") or []]
        self.fail_open_pulls = fail_open_pulls
        self.issues = []
        self.issue_calls = []
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        parsed = urllib.parse.urlsplit(path)
        error = self.data.get("error")
        if error and parsed.path == error.get("path"):
            raise eco.ApiError(error.get("message") or "HTTP 500 on GET %s" % parsed.path)
        parts = [part for part in parsed.path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        if repo == ISSUE_REPO and rest == "issues":
            return [dict(item) for item in self.issues if item.get("repo") == repo]
        if repo != REPO:
            raise AssertionError("unexpected API repo: %s" % path)
        if rest == "pulls":
            if self.fail_open_pulls:
                raise eco.ApiError("HTTP 500 on GET %s" % path)
            return [dict(item) for item in self.open_pulls]
        if rest.startswith("pulls/") and rest.endswith("/files"):
            return [dict(item) for item in self.data.get("files") or []]
        if rest.startswith("pulls/") and rest.count("/") == 1:
            recorded = self.data.get("pr")
            if recorded and int(rest.split("/")[1]) == int(recorded.get("number", 0)):
                return dict(recorded)
            raise eco.NotFound("HTTP 404 on GET %s" % path)
        raise AssertionError("unexpected API path: %s" % path)

    def post(self, path, payload):
        self.issue_calls.append(("POST", path, payload))
        parts = [part for part in path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        number = max([int(item.get("number", 0)) for item in self.issues] + [0]) + 1
        item = {
            "number": number,
            "state": "open",
            "title": payload.get("title"),
            "body": payload.get("body"),
            "assignees": payload.get("assignees") or [],
            "repo": repo,
        }
        self.issues.append(item)
        return dict(item)

    def patch(self, path, payload):
        self.issue_calls.append(("PATCH", path, payload))
        parts = [part for part in path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        number = int(parts[-1])
        for item in self.issues:
            if item.get("repo") == repo and int(item.get("number", 0)) == number:
                item.update(payload)
                return dict(item)
        raise AssertionError("no issue %s in %s" % (number, repo))


class PrPreflightTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = self.temp.name

    def make_clone_root(self, case):
        """Build a local git fixture clone of main for the case."""
        root = os.path.join(self.tmp, "clones-%s" % case)
        target = os.path.join(root, "KingVacua__Fixture")
        os.makedirs(root, exist_ok=True)
        common = os.path.join(FIXTURES, "common_repo")
        own = os.path.join(FIXTURES, case, "repo")
        if case == "required_setting_missing_manifest":
            shutil.copytree(own, target)
        else:
            shutil.copytree(common, target)
            if os.path.isdir(own):
                shutil.copytree(own, target, dirs_exist_ok=True)
        subprocess.run(["git", "init", "-q", target], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", target, "add", "-A"], check=True, capture_output=True
        )
        subprocess.run(
            [
                "git",
                "-C",
                target,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "-q",
                "-m",
                "fixture main",
            ],
            check=True,
            capture_output=True,
        )
        return root

    def contract_path(self):
        path = os.path.join(self.tmp, "contract.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"repos": {REPO: {"role": "app", "needs": []}}}, handle)
        return path

    def run_main(self, args, case, client=None, now=NOW, clone_root=None):
        client = client or FixtureClient(case)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pr_preflight.main(
                list(args),
                read_client=client,
                issue_client=client,
                now=now,
                clone_root=clone_root,
            )
        return code, out.getvalue(), err.getvalue(), client

    def test_pr_adds_clashing_schedule_reports_p17_live_watch_and_audit_poll(self):
        clone_root = self.make_clone_root("clashing_schedule")
        code, out, err, _client = self.run_main(
            [REPO, "17"], "clashing_schedule", clone_root=clone_root
        )
        self.assertEqual(code, 1, out + err)
        lines = [line for line in out.splitlines() if line.strip()]
        p17 = [line for line in lines if ": P17 " in line]
        p60 = [line for line in lines if ": P60 " in line]
        self.assertEqual(len(p17), 1, out)
        self.assertEqual(len(p60), 96, out)
        self.assertEqual(len(lines), 97, out)
        line = p17[0]
        self.assertIn(
            "KingVacua/Fixture/.github/workflows/live-watch.yml:7: P17 ",
            line,
        )
        self.assertIn("audit-poll.yml", line)
        self.assertIn("*/15 * * * *", line)
        self.assertIn("starts at the same minute", line)
        self.assertTrue(
            any(
                line.startswith("KingVacua/Fixture#17: P60 ")
                and ".github/workflows/audit-poll.yml" in line
                and ".github/workflows/live-watch.yml" in line
                and "07:30 UTC" in line
                and "(cron: */15 * * * *) and" in line
                and line.count("*/15 * * * *") == 2
                for line in p60
            ),
            out,
        )

    def test_pr_adds_one_schedule_clash_reports_repo_pr_files_minute_and_both_crons(self):
        clone_root = self.make_clone_root("adds_schedule_clash")
        code, out, err, _client = self.run_main(
            [REPO, "22"], "adds_schedule_clash", clone_root=clone_root
        )
        self.assertEqual(code, 1, out + err)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        line = lines[0]
        self.assertTrue(line.startswith("KingVacua/Fixture#22: P60 "), line)
        self.assertIn(".github/workflows/live-watch.yml", line)
        self.assertIn(".github/workflows/poll-report.yml", line)
        self.assertIn("06:17 UTC", line)
        self.assertIn("cron: 17 6 1 * *", line)
        self.assertIn("cron: 17 6 15 * *", line)
        self.assertIn("clash", line)
        self.assertNotIn("Traceback", out + err)

    def test_pr_fixes_schedule_clash_is_not_finding(self):
        clone_root = self.make_clone_root("fixes_schedule_clash")
        code, out, err, _client = self.run_main(
            [REPO, "23"], "fixes_schedule_clash", clone_root=clone_root
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("no pull request finding", out)
        self.assertNotIn("P60", out)
        self.assertNotIn("clash", out)

    def test_pr_moves_cron_to_free_minute_is_not_finding(self):
        clone_root = self.make_clone_root("moves_cron_free")
        code, out, err, _client = self.run_main(
            [REPO, "24"], "moves_cron_free", clone_root=clone_root
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("no pull request finding", out)
        self.assertNotIn("P60", out)
        self.assertNotIn("clash", out)

    def test_pr_touches_workflow_without_cron_is_unchanged(self):
        clone_root = self.make_clone_root("touches_workflow_no_cron")
        code, out, err, _client = self.run_main(
            [REPO, "25"], "touches_workflow_no_cron", clone_root=clone_root
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("no pull request finding", out)
        self.assertNotIn("P60", out)
        self.assertNotIn("clash", out)

    def test_pr_unparsable_cron_is_plain_line_without_crash(self):
        clone_root = self.make_clone_root("unparsable_cron")
        code, out, err, _client = self.run_main(
            [REPO, "26"], "unparsable_cron", clone_root=clone_root
        )
        self.assertEqual(code, 1, out + err)
        lines = [line for line in out.splitlines() if line.strip()]
        p60 = [line for line in lines if ": P60 " in line]
        p118 = [line for line in lines if ": P118 " in line]
        self.assertEqual(len(p60), 1, out)
        self.assertEqual(len(p118), 1, out)
        line = p60[0]
        self.assertTrue(line.startswith("KingVacua/Fixture#26: P60 "), line)
        self.assertIn(".github/workflows/live-watch.yml", line)
        self.assertIn("cannot parse workflow schedule", line)
        self.assertIn("bad step '0' in minute field", line)
        self.assertIn("can never fire", p118[0])
        self.assertNotIn("Traceback", out + err)

    def test_clean_pr_exits_zero_and_reports_no_finding(self):
        clone_root = self.make_clone_root("clean_pr")
        code, out, err, _client = self.run_main(
            [REPO, "18"], "clean_pr", clone_root=clone_root
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("no pull request finding", out)
        self.assertNotIn(": P", out)

    def test_pr_adds_required_setting_with_no_blueprint_manifest_reports_p51(self):
        clone_root = self.make_clone_root("required_setting_missing_manifest")
        code, out, err, _client = self.run_main(
            [REPO, "19"],
            "required_setting_missing_manifest",
            clone_root=clone_root,
        )
        self.assertEqual(code, 1, out + err)
        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, out)
        line = lines[0]
        self.assertIn(
            "KingVacua/Fixture/.github/dependabot.yml:3: P51 ",
            line,
        )
        self.assertIn("github-actions", line)
        self.assertIn("no `.github/workflows", line)
        self.assertIn("K-60", line)

    def test_repo_moved_schedule_after_pr_preserves_main_move_and_is_clean(self):
        clone_root = self.make_clone_root("moved_schedule")
        code, out, err, _client = self.run_main(
            [REPO, "20"], "moved_schedule", clone_root=clone_root
        )
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("P17", out)
        self.assertIn("no pull request finding", out)
        # Apply the same recorded PR files directly to fresh main to prove the
        # moved cron in main survives the three-way patch application.
        workspace = tempfile.mkdtemp(dir=self.tmp)
        clone = os.path.join(workspace, "clone")
        pr_preflight.clone_repository(REPO, clone, clone_root=clone_root)
        with open(os.path.join(FIXTURES, "moved_schedule", "recorded.json"), encoding="utf-8") as handle:
            recorded = json.load(handle)
        pr_preflight.apply_pr_changes(clone, recorded["files"], repo=REPO, number=20)
        with open(os.path.join(clone, ".github", "workflows", "audit-poll.yml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('cron: "7,22,37,52 * * * *"', text)
        self.assertNotIn('cron: "*/15 * * * *"', text)
        self.assertIn("timeout-minutes: 12", text)

    def test_pr_with_no_workflow_change_exits_zero_without_clone(self):
        missing_clone_root = os.path.join(self.tmp, "no-such-clone-root")
        code, out, err, _client = self.run_main(
            [REPO, "21"],
            "no_workflow_change",
            clone_root=missing_clone_root,
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("no workflow or config change", out)
        self.assertIn("no pull request finding", out)
        self.assertNotIn(": P", out)

    def test_closed_pr_drops_out_and_issue_is_updated_in_place(self):
        clone_root = self.make_clone_root("ledger_drop_out")
        contract = self.contract_path()
        args = ["--all-repos", "--contract", contract, "--issue-repo", ISSUE_REPO]
        code, out, err, client = self.run_main(
            args, "ledger_drop_out", now=NOW, clone_root=clone_root
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(client.issues), 1)
        issue = client.issues[0]
        self.assertEqual(issue["title"], "Open pull request preflight findings")
        self.assertIn(
            "[#42 Add audit poll workflow](https://github.com/KingVacua/Fixture/pull/42)",
            issue["body"],
        )
        self.assertIn("2026-12-20", issue["body"])
        self.assertIn(
            "KingVacua/Fixture/.github/workflows/live-watch.yml:7: P17 ",
            issue["body"],
        )
        self.assertEqual([call[0] for call in client.issue_calls], ["POST"])
        number = issue["number"]

        client.open_pulls = []
        code, out, err, client = self.run_main(
            args, "ledger_drop_out", client=client, now=NEXT_DAY, clone_root=clone_root
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(client.issues), 1)
        issue = client.issues[0]
        self.assertEqual(issue["number"], number)
        self.assertNotIn("pull/42", issue["body"])
        self.assertNotIn("P17", issue["body"])
        self.assertIn("No open pull request finding.", issue["body"])
        self.assertIn("2026-12-21", issue["body"])
        self.assertEqual([call[0] for call in client.issue_calls], ["POST", "PATCH"])

    def test_api_failure_is_plain_and_never_marks_clean(self):
        client = FixtureClient("api_failure")
        code, out, err, _client = self.run_main(
            [REPO, "9"], "api_failure", client=client
        )
        self.assertNotEqual(code, 0, out + err)
        combined = out + err
        self.assertIn("api error", combined)
        self.assertIn("HTTP 500", combined)
        self.assertNotIn("no pull request finding", combined)
        self.assertNotIn("no open pull request finding", combined)
        self.assertNotIn("no findings", combined)

    def test_all_repos_api_failure_keeps_previous_row_and_says_not_clean(self):
        clone_root = self.make_clone_root("ledger_drop_out")
        contract = self.contract_path()
        args = ["--all-repos", "--contract", contract, "--issue-repo", ISSUE_REPO]
        code, out, err, client = self.run_main(
            args, "ledger_drop_out", now=NOW, clone_root=clone_root
        )
        self.assertEqual(code, 1, out + err)
        client.fail_open_pulls = True
        code, out, err, client = self.run_main(
            args, "ledger_drop_out", client=client, now=NEXT_DAY, clone_root=clone_root
        )
        self.assertEqual(code, 2, out + err)
        combined = out + err
        self.assertIn("Scan error:", combined)
        self.assertIn("api error", combined)
        self.assertIn("not marked clean", combined)
        self.assertNotIn("no open pull request finding", combined)
        self.assertEqual(len(client.issues), 1)
        issue = client.issues[0]
        self.assertIn("pull/42", issue["body"])
        self.assertIn("Scan errors", issue["body"])
        self.assertIn("2026-12-20", issue["body"])
        self.assertEqual([call[0] for call in client.issue_calls], ["POST", "PATCH"])

    def test_all_repos_patch_conflict_is_a_finding_not_a_scan_error(self):
        clone_root = self.make_clone_root("ledger_drop_out")
        target = os.path.join(clone_root, "KingVacua__Fixture")
        conflict = os.path.join(target, ".github", "workflows", "audit-poll.yml")
        os.makedirs(os.path.dirname(conflict), exist_ok=True)
        with open(conflict, "w", encoding="utf-8") as handle:
            handle.write("name: Existing\n")
        subprocess.run(
            ["git", "-C", target, "add", "-A"], check=True, capture_output=True
        )
        subprocess.run(
            [
                "git",
                "-C",
                target,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "-q",
                "-m",
                "existing workflow",
            ],
            check=True,
            capture_output=True,
        )
        contract = self.contract_path()
        args = ["--all-repos", "--contract", contract, "--issue-repo", ISSUE_REPO]
        code, out, err, client = self.run_main(
            args, "ledger_drop_out", now=NOW, clone_root=clone_root
        )
        self.assertEqual(code, 1, out + err)
        combined = out + err
        self.assertIn(
            "KingVacua/Fixture#42: conflict: changed file `.github/workflows/audit-poll.yml` does not apply cleanly to current main",
            combined,
        )
        self.assertNotIn("Scan error:", combined)
        self.assertIn("would add a finding", combined)
        self.assertNotIn("no open pull request finding", combined)
        self.assertNotIn("not marked clean", combined)
        self.assertEqual(len(client.issues), 1)
        body = client.issues[0]["body"]
        self.assertIn("pull/42", body)
        self.assertIn("does not apply cleanly to current main", body)

    def test_added_file_already_identical_on_main_is_skipped(self):
        content = b"version: 2\nupdates: []\n"
        sha = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
        with tempfile.TemporaryDirectory() as scratch:
            target = os.path.join(scratch, ".github", "dependabot.yml")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as handle:
                handle.write(content)
            item = {
                "filename": ".github/dependabot.yml",
                "status": "added",
                "sha": sha,
                "patch": "@@ -0,0 +1,2 @@\n+version: 2\n+updates: []",
            }
            applied = pr_preflight.apply_pr_changes(
                scratch, [item], repo="KingVacua/apollyon-core", number=1
            )
            self.assertEqual(applied, [])
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), content)


if __name__ == "__main__":
    unittest.main()
