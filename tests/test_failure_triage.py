"""Break tests for failure triage (P97, K-106)."""

from __future__ import annotations

import base64
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import failure_triage as triage  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "check-workflows.yml")


def capture(func, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = func(*args, **kwargs)
    return result, out.getvalue()


class ClassRuleTest(unittest.TestCase):
    CASES = (
        ("permission", "K-101", "remote: error: GH006: Protected branch update failed for refs/heads/main."),
        ("missing-tool", "K-3", "ModuleNotFoundError: No module named 'pytest'"),
        ("missing-secret", "K-94", "##[error]Input required and not supplied: STRIPE_KEY"),
        ("timeout", "K-86", "The job running on runner GitHub Actions 1 has exceeded the maximum execution time of 30 minutes."),
        ("dependency-drift", "K-46", "ERROR: No matching distribution found for foo==9.9"),
        ("oversized-file", "K-106", "remote: error: File data/big.bin is 123.45 MB; this exceeds GitHub's file size limit of 100.00 MB"),
        ("data-or-db", "K-81", "KingVacua/Orca .github/workflows/heal-schedules.yml state=STALE reason='last run is 4h old'"),
        ("flake-timing", "K-76", "subprocess.TimeoutExpired: Command timed out after 30 seconds"),
        ("real-code", "K-47", "FAIL: test_math (tests.test_math.MathTest.test_math)"),
    )

    def test_each_class_has_one_evidence_line_and_k_entry(self):
        decoy = "private-decoy-line-do-not-print-4242"
        for expected_class, expected_k, line in self.CASES:
            log = "setup line\n%s\n%s\n" % (line, decoy)
            verdict = triage.make_verdict(
                "KingVacua/Orca",
                log,
                workflow="Apollyon heartbeat",
                job="pulse",
                step="Commit refreshed snapshot",
                head_sha="5e1e615a",
                run_url="https://github.com/KingVacua/Orca/actions/runs/51597187449",
                run_id=999,
            )
            output = "\n".join(verdict.lines())
            self.assertEqual(verdict.cause_class, expected_class, output)
            self.assertEqual(verdict.k_entry, expected_k, output)
            self.assertIn(line.strip(), output)
            self.assertNotIn(decoy, output)
            self.assertEqual(sum(1 for item in verdict.lines() if item.startswith("evidence:")), 1)
            self.assertEqual(sum(1 for item in verdict.lines() if item.startswith("plan:")), 1)

    def test_unknown_log_is_not_guessed(self):
        verdict = triage.make_verdict("KingVacua/Orca", "npm notice\nProcess completed with exit code 1\n")
        output = "\n".join(verdict.lines())
        self.assertEqual(verdict.cause_class, "unknown")
        self.assertEqual(verdict.k_entry, "none")
        self.assertIn("still guessing", verdict.plan)
        self.assertIn("fix brief", verdict.plan)

    def test_missing_secret_names_secret_and_never_prints_value(self):
        text = "STRIPE_KEY: sk_live_do_not_print\n##[error]Input required and not supplied: STRIPE_KEY\n"
        verdict = triage.make_verdict("KingVacua/Orca", text)
        output = "\n".join(verdict.lines())
        self.assertEqual(verdict.cause_class, "missing-secret")
        self.assertEqual(verdict.missing_setting, "STRIPE_KEY")
        self.assertIn("secret: STRIPE_KEY (for Jermont; value never read or printed)", output)
        self.assertIn("`STRIPE_KEY`", verdict.plan)
        self.assertNotIn("sk_live_do_not_print", output)

    def test_known_flake_ledger_overrides_stale_data(self):
        line = "state=STALE reason='last run is 4h old'"
        plain = triage.make_verdict("KingVacua/pre-push-audit", line)
        self.assertEqual(plain.cause_class, "data-or-db")
        self.assertEqual(plain.k_entry, "K-81")
        known = triage.make_verdict("KingVacua/pre-push-audit", line, run_id=51461655819)
        self.assertEqual(known.cause_class, "flake-timing")
        self.assertEqual(known.k_entry, "K-76")
        self.assertIsNotNone(known.flake)

    def test_tool_install_steps_are_recorded(self):
        self.assertEqual(triage.install_step_for("pytest")[0], "python3 -m pip install pytest")
        self.assertEqual(triage.install_step_for("yaml")[0], "python3 -m pip install pyyaml")
        self.assertEqual(triage.install_step_for("shellcheck")[0], "sudo apt-get update && sudo apt-get install -y shellcheck")
        verdict = triage.make_verdict("KingVacua/Orca", "ModuleNotFoundError: No module named 'yaml'\n")
        self.assertIn("python3 -m pip install pyyaml", verdict.plan)


class EditTest(unittest.TestCase):
    WORKFLOW_TEXT = (
        "name: demo\n"
        "jobs:\n"
        "  pulse:\n"
        "    name: pulse\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 30\n"
        "    steps:\n"
        "      - uses: actions/checkout@abc\n"
        "      - name: Test\n"
        "        run: pytest\n"
        "  other:\n"
        "    name: other\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 10\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )

    def test_timeout_raises_one_job_only(self):
        new_text, old, new, error = triage.raise_job_timeout(self.WORKFLOW_TEXT, "pulse")
        self.assertEqual(error, "")
        self.assertEqual((old, new), (30, 40))
        self.assertIn("timeout-minutes: 40", new_text)
        self.assertIn("timeout-minutes: 10", new_text)
        self.assertEqual(new_text.count("timeout-minutes: 40"), 1)

    def test_timeout_cap_writes_brief_instead_of_edit(self):
        capped = self.WORKFLOW_TEXT.replace("timeout-minutes: 30", "timeout-minutes: 60")
        new_text, old, new, error = triage.raise_job_timeout(capped, "pulse")
        self.assertIsNone(new_text)
        self.assertIn("maximum 60", error)

    def test_missing_tool_inserts_install_before_failing_step(self):
        new_text, error = triage.add_install_step(
            self.WORKFLOW_TEXT, "pulse", "python3 -m pip install pytest", "pytest", "Test"
        )
        self.assertEqual(error, "")
        self.assertLess(new_text.index("Install pytest"), new_text.index("- name: Test"))
        self.assertIn("run: python3 -m pip install pytest", new_text)
        self.assertEqual(new_text.count("Install pytest"), 1)


class FakeClient:
    def __init__(self, routes=None, log_text="", comments=None):
        self.routes = routes or {}
        self.log_text = log_text
        self.comments = list(comments or [])
        self.calls = []

    def get_json(self, path):
        self.calls.append(("GET", path, None))
        for fragment, value in self.routes.items():
            if fragment in path:
                return value(path) if callable(value) else value
        if "/actions/runs?" in path:
            return {"workflow_runs": self.runs} if hasattr(self, "runs") else {"workflow_runs": []}
        if "/actions/runs/" in path and "/jobs?" in path:
            return {"jobs": self.jobs} if hasattr(self, "jobs") else {"jobs": []}
        if "/actions/runs/" in path:
            return self.run_data if hasattr(self, "run_data") else {}
        if "/issues/" in path and "/comments" in path:
            return self.comments
        raise AssertionError("unexpected GET %s" % path)

    def download(self, path):
        self.calls.append(("DOWNLOAD", path, None))
        return self.log_text

    def post_json(self, path, payload=None):
        self.calls.append(("POST", path, payload))
        if "/pulls" in path:
            return {"html_url": "https://github.com/KingVacua/Orca/pull/99", "number": 99}
        if "/comments" in path:
            self.comments.append({"body": (payload or {}).get("body", ""), "html_url": "https://github.com/x/pull/1#issuecomment-1"})
            return {"html_url": "https://github.com/x/pull/1#issuecomment-1"}
        return {}

    def post(self, path, payload=None):
        return self.post_json(path, payload)

    def put_json(self, path, payload):
        self.calls.append(("PUT", path, payload))
        return {"content": {"sha": "new"}}

    def wrote(self):
        return [call for call in self.calls if call[0] in ("POST", "PUT")]


class HealTest(unittest.TestCase):
    def heal_client(self, workflow_text):
        encoded = base64.b64encode(workflow_text.encode("utf-8")).decode("ascii")
        return FakeClient(
            routes={
                "/contents/": {"sha": "file-sha", "content": encoded},
                "/git/ref/heads/": {"object": {"sha": "base-sha"}},
                "/git/refs": {},
                "/repos/KingVacua/Orca": {"default_branch": "main"},
            }
        )

    def test_flake_timing_reruns_once(self):
        client = FakeClient()
        verdict = triage.make_verdict(
            "KingVacua/Orca",
            "subprocess.TimeoutExpired: timed out\n",
            run_id=4242,
            workflow="Apollyon heartbeat",
            job="pulse",
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertIn("healed: rerun requested once", lines[0])
        self.assertEqual(len(client.wrote()), 1)
        self.assertEqual(
            client.wrote()[0][1],
            "/repos/KingVacua/Orca/actions/runs/4242/rerun-failed-jobs",
        )

    def test_second_attempt_is_not_rerun_again(self):
        client = FakeClient()
        verdict = triage.make_verdict(
            "KingVacua/Orca", "subprocess.TimeoutExpired: timed out\n", run_id=4242, run_attempt=2
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertIn("only one rerun is allowed", lines[0])
        self.assertEqual(client.wrote(), [])

    def test_known_flake_with_later_success_is_not_rerun(self):
        client = FakeClient()
        verdict = triage.make_verdict(
            "KingVacua/pre-push-audit",
            "state=STALE reason='old'\n",
            run_id=51461655819,
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertIn("already records a later success", lines[0])
        self.assertEqual(client.wrote(), [])

    def test_non_healable_class_writes_brief_only(self):
        client = FakeClient()
        verdict = triage.make_verdict(
            "KingVacua/Orca",
            "remote: error: GH006: Protected branch update failed for refs/heads/main.\n",
            run_id=51581851042,
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertEqual(lines[0], "brief:")
        self.assertEqual(client.wrote(), [])

    def test_frozen_repo_never_heals(self):
        client = FakeClient()
        verdict = triage.make_verdict(
            "KingVacua/VacuaInterval", "has exceeded the maximum execution time of 10 minutes\n", run_id=1
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertIn("frozen list", lines[0])
        self.assertEqual(client.wrote(), [])

    def test_timeout_heal_opens_one_job_pr_never_main(self):
        client = self.heal_client(EditTest.WORKFLOW_TEXT)
        verdict = triage.make_verdict(
            "KingVacua/Orca",
            "The job running on runner GitHub Actions 1 has exceeded the maximum execution time of 30 minutes.\n",
            workflow="Apollyon heartbeat",
            job="pulse",
            head_sha="abc123",
            run_id=51597187449,
            workflow_file=".github/workflows/heartbeat.yml",
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertIn("healed: opened pull request", lines[0])
        self.assertIn("30 -> 40", lines[0])
        writes = client.wrote()
        self.assertTrue(any(call[0] == "POST" and call[1].endswith("/git/refs") for call in writes))
        put = [call for call in writes if call[0] == "PUT"][0]
        self.assertIn("contents/.github/workflows/heartbeat.yml", put[1])
        self.assertNotEqual(put[2]["branch"], "main")
        self.assertTrue(put[2]["branch"].startswith("failure-triage/"))
        text = base64.b64decode(put[2]["content"]).decode("utf-8")
        self.assertIn("timeout-minutes: 40", text)
        self.assertIn("timeout-minutes: 10", text)
        self.assertTrue(any(call[0] == "POST" and call[1].endswith("/pulls") for call in writes))

    def test_missing_tool_heal_adds_recorded_install_step_in_pr(self):
        client = self.heal_client(EditTest.WORKFLOW_TEXT)
        verdict = triage.make_verdict(
            "KingVacua/Orca",
            "ModuleNotFoundError: No module named 'pytest'\n",
            workflow="Apollyon heartbeat",
            job="pulse",
            step="Test",
            head_sha="abc123",
            run_id=51597187449,
            workflow_file=".github/workflows/heartbeat.yml",
        )
        lines = triage.heal_verdict(verdict, client)
        self.assertIn("healed: opened pull request", lines[0])
        self.assertIn("installed pytest", lines[0])
        put = [call for call in client.wrote() if call[0] == "PUT"][0]
        text = base64.b64decode(put[2]["content"]).decode("utf-8")
        self.assertIn("Install pytest", text)
        self.assertIn("python3 -m pip install pytest", text)
        self.assertLess(text.index("Install pytest"), text.index("- name: Test"))
        self.assertTrue(any(call[0] == "POST" and call[1].endswith("/pulls") for call in client.wrote()))


class PreflightTest(unittest.TestCase):
    def args(self, **overrides):
        values = dict(
            repo="KingVacua/pre-push-audit",
            branch="p97-failure-triage",
            head_sha="abc123def456",
            current_run_id="",
            comment=True,
            pr_number=257,
            api_base="https://api.github.com",
        )
        values.update(overrides)
        return type("Args", (), values)()

    def client(self, runs=None, log=""):
        client = FakeClient(log_text=log)
        client.runs = runs if runs is not None else [
            {"id": 700, "status": "completed", "conclusion": "failure", "head_sha": "abc123def456"}
        ]
        client.run_data = {
            "id": 700,
            "name": "pre-push audit",
            "path": ".github/workflows/pre-push-audit.yml",
            "head_sha": "abc123def456",
            "html_url": "https://github.com/KingVacua/pre-push-audit/actions/runs/700",
            "run_attempt": 1,
        }
        client.jobs = [
            {"id": 701, "name": "audit", "conclusion": "failure", "steps": [{"name": "Run audit gates", "conclusion": "failure"}]}
        ]
        return client

    def test_comments_verdict_and_plan_once(self):
        client = self.client(log="FAIL: test_x (tests.test_x)\nAssertionError: 1 != 2\n")
        code, output = capture(triage.run_preflight, self.args(), client=client)
        self.assertEqual(code, 0)
        self.assertIn("class: real-code", output)
        self.assertIn("cause: K-47", output)
        self.assertIn("plan:", output)
        comment_posts = [call for call in client.calls if call[0] == "POST" and "/comments" in call[1]]
        self.assertEqual(len(comment_posts), 1)
        self.assertIn(triage.PREFLIGHT_MARKER, comment_posts[0][2]["body"])
        self.assertIn("class: real-code", comment_posts[0][2]["body"])
        # A rerun sees the marker and posts nothing new.
        client.comments = [{"body": triage.PREFLIGHT_MARKER + "\nold", "html_url": "old-comment"}]
        code, output = capture(triage.run_preflight, self.args(), client=client)
        self.assertEqual(code, 0)
        self.assertIn("not duplicated", output)
        self.assertEqual(len([call for call in client.calls if call[0] == "POST" and "/comments" in call[1]]), 1)

    def test_no_failed_run_makes_no_comment(self):
        client = self.client(runs=[])
        code, output = capture(triage.run_preflight, self.args(), client=client)
        self.assertEqual(code, 0)
        self.assertIn("no failed runs", output)
        self.assertEqual(client.wrote(), [])

    def test_run_on_another_commit_is_ignored(self):
        runs = [
            {"id": 700, "status": "completed", "conclusion": "failure", "head_sha": "abc123def456"},
            {"id": 701, "status": "completed", "conclusion": "failure", "head_sha": "older0000000"},
            {"id": 702, "status": "in_progress", "conclusion": None, "head_sha": "abc123def456"},
        ]
        client = self.client(runs=runs, log="FAIL: test_x (tests.test_x)\nAssertionError: 1 != 2\n")
        code, output = capture(triage.run_preflight, self.args(), client=client)
        self.assertEqual(code, 0)
        self.assertEqual(output.count("class:"), 1)
        self.assertNotIn("/actions/runs/701/jobs", " ".join(call[1] for call in client.calls))
        self.assertNotIn("/actions/runs/702/jobs", " ".join(call[1] for call in client.calls))
        queries = [call[1] for call in client.calls if "/actions/runs?" in call[1]]
        self.assertTrue(queries)
        self.assertIn("head_sha=abc123def456", queries[0])


class RuntimeTest(unittest.TestCase):
    def fetch(self, root=(200, "<html>ok</html>"), pricing=(200, "<html>$9.77</html>"), fixlog=(200, "ok")):
        values = {
            "https://vacuainterval.com/": root,
            "https://vacuainterval.com/pricing": pricing,
            "https://vacuainterval.com/fix-log": fixlog,
        }
        errors = {url: value for url, value in values.items() if isinstance(value, Exception)}

        def fake(url):
            if url in errors:
                raise errors[url]
            status, body = values[url]
            return status, body

        return fake

    def test_live_pass_prints_one_line_per_check(self):
        code, results = triage.check_runtime(fetch=self.fetch(), print_lines=False)
        self.assertEqual(code, 0)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(line.startswith("PASS ") for line in results))
        self.assertIn("$9.77", results[1] + " ")

    def test_construction_state_expects_503_on_closed_routes(self):
        closed = (
            503,
            "<title>Under construction | VacuaInterval</title><p>Under construction.</p>",
        )
        code, results = triage.check_runtime(
            fetch=self.fetch(root=closed, pricing=closed, fixlog=closed),
            print_lines=False,
        )
        self.assertEqual(code, 0, results)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(line.startswith("PASS ") for line in results))
        self.assertTrue(all("status 503 under construction" in line for line in results))
        self.assertFalse(any("$9.77" in line for line in results))

    def test_cutover_state_expects_200_routes_and_price(self):
        code, results = triage.check_runtime(
            fetch=self.fetch(), print_lines=False, construction=False
        )
        self.assertEqual(code, 0, results)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(line.startswith("PASS ") for line in results))
        self.assertIn("status 200 with $9.77", results[1])

    def test_construction_state_fails_when_a_closed_route_returns_200(self):
        closed = (503, "Under construction.")
        code, results = triage.check_runtime(
            fetch=self.fetch(
                root=closed,
                pricing=(200, "<html>$9.77</html>"),
                fixlog=closed,
            ),
            print_lines=False,
        )
        self.assertEqual(code, 1)
        text = "\n".join(results)
        self.assertIn("FAIL https://vacuainterval.com/pricing: status 200 (expected 503 under construction)", text)
        self.assertTrue(any(line.startswith("PASS https://vacuainterval.com/fix-log") for line in results))

    def test_missing_pricing_route_is_classified(self):
        code, results = triage.check_runtime(
            fetch=self.fetch(pricing=(404, "not found")), print_lines=False
        )
        self.assertEqual(code, 1)
        text = "\n".join(results)
        self.assertIn("FAIL https://vacuainterval.com/pricing: status 404", text)
        self.assertIn("class: real-code", text)
        self.assertIn("cause: K-47", text)
        self.assertIn("evidence:", text)
        self.assertIn("plan:", text)

    def test_missing_price_data_is_classified_as_data(self):
        code, results = triage.check_runtime(
            fetch=self.fetch(pricing=(200, "<html>new price</html>")), print_lines=False
        )
        self.assertEqual(code, 1)
        text = "\n".join(results)
        self.assertIn("class: data-or-db", text)
        self.assertIn("cause: K-81", text)
        self.assertIn("no $9.77", text)

    def test_timeout_is_classified_as_timeout(self):
        code, results = triage.check_runtime(
            fetch=self.fetch(fixlog=TimeoutError("timed out")), print_lines=False
        )
        self.assertEqual(code, 1)
        text = "\n".join(results)
        self.assertIn("class: timeout", text)
        self.assertIn("cause: K-86", text)

    def test_live_check_prints_fail_line_for_current_site_state(self):
        # No network in tests: the real site is checked on the schedule, not here.
        code, results = triage.check_runtime(
            fetch=self.fetch(root=(200, "ok"), pricing=(404, "not found"), fixlog=(200, "ok")),
            print_lines=False,
        )
        self.assertEqual(code, 1)
        self.assertTrue(any(line.startswith("PASS https://vacuainterval.com/fix-log") for line in results))


class WorkflowShapeTest(unittest.TestCase):
    def setUp(self):
        with open(WORKFLOW, encoding="utf-8") as handle:
            self.text = handle.read()

    def job_block(self, name):
        start = self.text.index("\n  %s:\n" % name)
        rest = self.text[start + 1 :]
        next_job = rest.find("\n  ", len(name) + 4)
        # Find the next top-level job header (two spaces, name, colon).
        import re

        match = re.search(r"\n  [a-z][a-z0-9-]*:\n", rest[len(name) + 4 :])
        end = len(name) + 4 + match.start() if match else len(rest)
        return rest[:end]

    def test_preflight_and_runtime_jobs_exist_with_limits(self):
        preflight = self.job_block("pr-failure-preflight")
        self.assertIn("if: github.event_name == 'pull_request'", preflight)
        self.assertIn("timeout-minutes: 15", preflight)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", preflight)
        self.assertNotIn("secrets.GH_TOKEN", preflight)
        self.assertIn("scripts/failure_triage.py --preflight", preflight)
        self.assertIn("--head-sha", preflight)
        self.assertIn("--comment", preflight)
        runtime = self.job_block("runtime-check")
        self.assertIn("if: github.event_name == 'schedule'", runtime)
        self.assertIn("timeout-minutes: 10", runtime)
        self.assertIn("scripts/failure_triage.py --runtime", runtime)
        self.assertNotIn("github.event_name == 'push'", runtime)

    def test_check_job_stays_last_after_missing_secrets_step(self):
        self.assertIn("Check for missing secrets and variables", self.text)
        self.assertLess(
            self.text.index("pr-failure-preflight:"), self.text.index("Check for missing secrets and variables")
        )
        self.assertLess(self.text.index("runtime-check:"), self.text.index("Check for missing secrets and variables"))


if __name__ == "__main__":
    unittest.main()
