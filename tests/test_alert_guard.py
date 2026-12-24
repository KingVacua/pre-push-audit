"""Tests for rule P84 (weekly security alert guard, K-99)."""

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import alert_guard as guard  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "alert-guard.yml")
REPO = "KingVacua/pre-push-audit"


def capture(argv, fetch=None, environ=None):
    """Run main() and return (exit code, stdout lines)."""
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = guard.main(argv, fetch=fetch, environ=environ or {})
    return code, buffer.getvalue().splitlines()


class CompareTest(unittest.TestCase):
    def test_zero_counts_pass(self):
        ok, lines = guard.compare(REPO, (), ())
        self.assertTrue(ok)
        self.assertIn("open code scanning alerts: 0", lines)
        self.assertIn("open Dependabot alerts: 0", lines)
        self.assertIn("OK: %s has 0 open code scanning alerts" % REPO, lines[-1])

    def test_code_count_above_zero_fails_with_count_and_numbers(self):
        ok, lines = guard.compare(REPO, (14, 15), ())
        self.assertFalse(ok)
        self.assertTrue(any("open code scanning alerts: 2 (#14, #15)" in line for line in lines))
        self.assertTrue(any("open Dependabot alerts: 0" in line for line in lines))
        error = [line for line in lines if line.startswith("::error")][0]
        self.assertIn("2 open code scanning alert(s) (#14, #15)", error)
        self.assertIn("#14", error)
        self.assertIn("#15", error)

    def test_dependabot_count_above_zero_fails_with_count_and_numbers(self):
        ok, lines = guard.compare(REPO, (), (7,))
        self.assertFalse(ok)
        error = [line for line in lines if line.startswith("::error")][0]
        self.assertIn("1 open Dependabot alert(s) (#7)", error)

    def test_both_counts_above_zero_fail(self):
        ok, lines = guard.compare(REPO, (3,), (9, 10))
        self.assertFalse(ok)
        error = [line for line in lines if line.startswith("::error")][0]
        self.assertIn("1 open code scanning alert(s) (#3)", error)
        self.assertIn("2 open Dependabot alert(s) (#9, #10)", error)


class DryRunTest(unittest.TestCase):
    def test_fake_count_zero_is_clean(self):
        code, lines = capture(
            ["--dry-run", "--code-count", "0", "--dependabot-count", "0", "--repo", REPO]
        )
        self.assertEqual(code, 0)
        self.assertIn("OK: %s has 0 open code scanning alerts" % REPO, lines[-1])

    def test_fake_code_count_fails_and_prints_its_fake_number(self):
        code, lines = capture(
            ["--dry-run", "--code-count", "1", "--dependabot-count", "0", "--repo", REPO]
        )
        self.assertEqual(code, 1)
        self.assertIn("open code scanning alerts: 1 (#1)", lines)
        self.assertTrue(lines[-1].startswith("::error"))
        self.assertIn("#1", lines[-1])

    def test_fake_counts_with_numbers_fail(self):
        code, lines = capture(
            [
                "--dry-run",
                "--code-count",
                "2",
                "--dependabot-count",
                "1",
                "--code-numbers",
                "14,15",
                "--dependabot-numbers",
                "7",
                "--repo",
                REPO,
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("open code scanning alerts: 2 (#14, #15)", lines)
        self.assertIn("open Dependabot alerts: 1 (#7)", lines)
        self.assertIn("#14, #15", lines[-1])
        self.assertIn("#7", lines[-1])

    def test_fake_count_must_match_given_numbers(self):
        code, lines = capture(
            ["--dry-run", "--code-count", "2", "--code-numbers", "14", "--repo", REPO]
        )
        self.assertEqual(code, 2)
        self.assertTrue(lines[-1].startswith("::error title=Alert guard failed::"))

    def test_negative_fake_count_fails_the_check(self):
        code, lines = capture(["--dry-run", "--code-count", "-1", "--repo", REPO])
        self.assertEqual(code, 2)
        self.assertTrue(lines[-1].startswith("::error title=Alert guard failed::"))

    def test_dry_run_makes_no_network_call(self):
        def refuse(url, token, kind):
            raise AssertionError("dry run must not call the API")

        code, _lines = capture(
            ["--dry-run", "--code-count", "0", "--dependabot-count", "0", "--repo", REPO],
            fetch=refuse,
        )
        self.assertEqual(code, 0)


class LivePathTest(unittest.TestCase):
    def test_missing_token_fails_the_check_loud(self):
        code, lines = capture(["--repo", REPO], environ={})
        self.assertEqual(code, 2)
        self.assertIn("No token in GH_TOKEN or GITHUB_TOKEN", lines[-1])

    def test_missing_repo_fails_the_check_loud(self):
        code, lines = capture([], environ={"GH_TOKEN": "fake-token"})
        self.assertEqual(code, 2)
        self.assertIn("No repository", lines[-1])

    def test_lists_are_paged_and_only_read(self):
        calls = []
        next_url = (
            "https://api.github.com/repos/%s/dependabot/alerts"
            "?state=open&per_page=100&after=CURSOR" % REPO
        )

        def fetch(url, token, kind):
            calls.append((url, token, kind))
            if kind == "code":
                return [{"number": 5}], None
            if url == "https://api.github.com/repos/%s/dependabot/alerts?state=open&per_page=100" % REPO:
                return [{"number": number} for number in range(1, 101)], next_url
            return [{"number": 501}], None

        code, lines = capture(
            ["--repo", REPO], fetch=fetch, environ={"GH_TOKEN": "fake-token"}
        )
        self.assertEqual(code, 1)
        self.assertIn("open code scanning alerts: 1 (#5)", lines)
        self.assertIn("open Dependabot alerts: 101 (#1,", lines[1])
        self.assertEqual(len(calls), 3)
        self.assertEqual([call[2] for call in calls], ["code", "dependabot", "dependabot"])
        for url, token, _kind in calls:
            self.assertIn("state=open", url)
            self.assertIn("per_page=100", url)
            self.assertEqual(token, "fake-token")
        self.assertIn("/code-scanning/alerts", calls[0][0])
        self.assertIn("page=1", calls[0][0])
        self.assertEqual(
            calls[1][0],
            "https://api.github.com/repos/%s/dependabot/alerts?state=open&per_page=100" % REPO,
        )
        self.assertNotIn("&page=", calls[1][0])
        self.assertEqual(calls[2][0], next_url)

    def test_next_link_parses_the_rel_next_url(self):
        header = (
            '<https://api.github.com/repos/%s/dependabot/alerts?after=AAA>; rel="next", '
            '<https://api.github.com/repos/%s/dependabot/alerts?after=BBB>; rel="last"'
            % (REPO, REPO)
        )
        self.assertEqual(
            guard._next_link(header),
            "https://api.github.com/repos/%s/dependabot/alerts?after=AAA" % REPO,
        )
        self.assertIsNone(guard._next_link('<>; rel="prev"'))
        self.assertIsNone(guard._next_link(""))

    def test_dependabot_repeated_cursor_fails_the_check(self):
        url = "https://api.github.com/repos/%s/dependabot/alerts?state=open&per_page=100" % REPO
        page = [{"number": number} for number in range(1, 101)]

        def fetch(url_arg, token, kind):
            if kind == "code":
                return [], None
            return page, url

        code, lines = capture(
            ["--repo", REPO], fetch=fetch, environ={"GH_TOKEN": "fake-token"}
        )
        self.assertEqual(code, 2)
        self.assertIn("repeated a page URL", lines[-1])

    def test_clean_live_lists_pass(self):
        calls = []

        def fetch(url, token, kind):
            calls.append((url, kind))
            return []

        code, lines = capture(
            ["--repo", REPO], fetch=fetch, environ={"GH_TOKEN": "fake-token"}
        )
        self.assertEqual(code, 0)
        self.assertIn("OK: %s has 0 open code scanning alerts" % REPO, lines[-1])
        self.assertEqual(len(calls), 2)

    def test_api_error_fails_the_check_not_a_silent_pass(self):
        def fetch(url, token, kind):
            raise guard.GuardError("%s alert list returned HTTP 403." % guard.KINDS[kind][0])

        code, lines = capture(
            ["--repo", REPO], fetch=fetch, environ={"GH_TOKEN": "fake-token"}
        )
        self.assertEqual(code, 2)
        self.assertIn("HTTP 403", lines[-1])

    def test_non_list_response_fails_the_check(self):
        def fetch(url, token, kind):
            return {"message": "Resource not accessible by integration"}

        code, lines = capture(
            ["--repo", REPO], fetch=fetch, environ={"GH_TOKEN": "fake-token"}
        )
        self.assertEqual(code, 2)
        self.assertIn("not a list", lines[-1])

    def test_alert_row_without_number_fails_the_check(self):
        def fetch(url, token, kind):
            return [{"state": "open"}]

        code, lines = capture(
            ["--repo", REPO], fetch=fetch, environ={"GH_TOKEN": "fake-token"}
        )
        self.assertEqual(code, 2)
        self.assertIn("no alert number", lines[-1])


class WorkflowShapeTest(unittest.TestCase):
    def setUp(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            self.text = handle.read()

    def test_weekly_schedule_and_manual_trigger(self):
        self.assertRegex(self.text, r"(?m)^\s*- cron: '29 9 \* \* 1'$")
        self.assertIn("workflow_dispatch:", self.text)
        self.assertIn("# Purpose:", self.text)
        self.assertIn("# State: live", self.text)

    def test_read_only_permissions(self):
        self.assertRegex(self.text, r"(?m)^permissions: \{\}$")
        self.assertNotRegex(self.text, r"(?m):\s*write\b")
        for scope in ("contents: read", "security-events: read", "vulnerability-alerts: read"):
            self.assertRegex(
                self.text,
                r"(?m)^\s+%s\s*(#.*)?$" % re.escape(scope),
            )

    def test_concurrency_group_has_ref_key_and_no_cancel(self):
        self.assertRegex(self.text, r"(?m)^\s+group: alert-guard-\$\{\{ github\.ref \}\}$")
        self.assertRegex(self.text, r"(?m)^\s+cancel-in-progress: false$")

    def test_job_timeout_and_guard_command(self):
        match = re.search(r"(?m)^\s+timeout-minutes:\s*(\d+)\s*$", self.text)
        self.assertIsNotNone(match)
        self.assertLessEqual(int(match.group(1)), 60)
        self.assertIn("scripts/alert_guard.py --repo \"$GITHUB_REPOSITORY\"", self.text)
        self.assertIn("GH_TOKEN: ${{ github.token }}", self.text)


if __name__ == "__main__":
    unittest.main()
