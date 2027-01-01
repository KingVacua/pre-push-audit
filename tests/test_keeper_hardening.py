#!/usr/bin/env python3
"""Adversarial input and determinism tests for the 24/7 keeper scripts."""

import base64
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_schedule_freshness as freshness  # noqa: E402
import check_self_check_drift as drift  # noqa: E402
import check_self_check_guard as guard  # noqa: E402
import find_live_breaks as live  # noqa: E402
import heal_missed_schedules as heal  # noqa: E402
import schedule_reliability as reliability  # noqa: E402
import self_check  # noqa: E402
import uptime  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.timezone.utc)
REPO = "KingVacua/Orca"


def workflow_text(name="heartbeat", cron="9,24,39,54 * * * *"):
    return textwrap.dedent("""\
        name: %s
        on:
          schedule:
            - cron: '%s'
          workflow_dispatch:
        jobs:
          a:
            runs-on: ubuntu-latest
            steps:
              - run: echo ok
        """ % (name, cron))


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, ".github", "workflows"))

    def write(self, path, text, binary=False):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        mode = "wb" if binary else "w"
        kwargs = {} if binary else {"encoding": "utf-8"}
        with open(path, mode, **kwargs) as handle:
            handle.write(text)
        return path

    def workflow(self, name="heartbeat.yml", text=None, repo=None):
        folder = os.path.join(repo or self.root, ".github", "workflows")
        os.makedirs(folder, exist_ok=True)
        return self.write(os.path.join(folder, name), text if text is not None else workflow_text())

    def call_main(self, func, argv, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = func(argv, **kwargs)
        return code, out.getvalue(), err.getvalue()


class BadArgumentsTest(unittest.TestCase):
    def test_every_keeper_gives_one_plain_error_and_exit_one_for_bad_flags(self):
        cases = [
            ("self_check", self_check.main, ["run", "--repo", "x/y", "--bogus"]),
            ("self_check", self_check.main, ["run", "--repo"]),
            ("heal", heal.main, ["--bogus"]),
            ("heal", heal.main, ["--repo"]),
            ("schedule_reliability", reliability.main, ["--bogus"]),
            ("schedule_reliability", reliability.main, ["--days"]),
            ("find_live_breaks", live.main, ["--bogus"]),
            ("find_live_breaks", live.main, ["--repos"]),
            ("uptime", uptime.main, ["report", "--bogus"]),
            ("uptime", uptime.main, ["report", "--contract"]),
            ("freshness", freshness.main, ["--bogus"]),
            ("freshness", freshness.main, ["repo", "--repo-name"]),
            ("guard", guard.main, ["--bogus"]),
            ("guard", guard.main, ["--repo-name"]),
            ("drift", drift.main, ["--bogus"]),
            ("drift", drift.main, ["root", "--canonical"]),
        ]
        for name, func, argv in cases:
            with self.subTest(name=name, argv=argv):
                kwargs = {}
                if name == "schedule_reliability":
                    kwargs["client"] = object()
                if name == "find_live_breaks":
                    kwargs["client"] = object()
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = func(argv, **kwargs)
                self.assertEqual(code, 1, (out.getvalue(), err.getvalue()))
                self.assertTrue(err.getvalue().startswith("Error:"), err.getvalue())
                self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())


class SelfCheckHardeningTest(TempCase):
    def run_main(self, args, env_token="t"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"GH_TOKEN": env_token}, clear=False):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = self_check.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_bad_state_gives_one_error_and_writes_nothing(self):
        self.workflow()
        state = os.path.join(self.root, "status", "heal.json")
        status = os.path.join(self.root, "status", "health.json")
        for label, content in (
            ("empty", ""),
            ("corrupt", "{not json"),
            ("wrong type", "[]"),
            ("future", json.dumps({"reruns": {}, "dispatches": {"k": "2099-01-01T00:00:00Z"}})),
            ("epoch", json.dumps({"reruns": {}, "dispatches": {"k": "1970-01-01T00:00:00Z"}})),
        ):
            with self.subTest(label=label):
                self.write(state, content)
                code, out, err = self.run_main([
                    "run", "--repo", REPO, "--root", self.root,
                    "--status", status, "--state", state,
                ])
                self.assertEqual(code, 1)
                self.assertIn("Error:", err)
                self.assertIn(state, err)
                self.assertNotIn("Traceback", err)
                self.assertFalse(os.path.exists(status))
                with open(state, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), content)

    def test_symlinked_state_and_workflow_outside_root_are_refused(self):
        outside_state = self.write(os.path.join(self.tmp, "outside.json"), '{"reruns": {}, "dispatches": {}}')
        state = os.path.join(self.root, "status", "heal.json")
        os.makedirs(os.path.dirname(state))
        os.symlink(outside_state, state)
        self.workflow()
        code, out, err = self.run_main([
            "run", "--repo", REPO, "--root", self.root,
            "--status", os.path.join(self.root, "status", "health.json"), "--state", state,
        ])
        self.assertEqual(code, 1)
        self.assertIn("outside", err)
        self.assertIn(state, err)
        with open(outside_state, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"reruns": {}, "dispatches": {}}')

        os.unlink(state)
        outside_wf = self.write(os.path.join(self.tmp, "outside.yml"), workflow_text())
        bad = os.path.join(self.root, ".github", "workflows", "bad.yml")
        os.symlink(outside_wf, bad)
        code, out, err = self.run_main([
            "run", "--repo", REPO, "--root", self.root,
            "--status", os.path.join(self.root, "status", "health.json"), "--state", state,
        ])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)
        self.assertIn("bad.yml", err)

    def test_corrupt_binary_and_oversized_workflows_are_refused(self):
        self.workflow()
        for name, data in (
            ("binary.yml", b"\xff\xfe\x00bad"),
            ("huge.yml", b"name: x\n" + b"#" * (self_check.MAX_INPUT_BYTES + 10)),
            ("tabs.yml", b"name: x\non:\n\tschedule:\n\t\t- cron: '0 0 * * *'\n"),
            ("nocron.yml", b"name: x\non:\n  schedule: []\n"),
        ):
            with self.subTest(name=name):
                path = os.path.join(self.root, ".github", "workflows", name)
                self.write(path, data, binary=True)
                code, out, err = self.run_main([
                    "run", "--repo", REPO, "--root", self.root,
                    "--status", os.path.join(self.root, "status", "health.json"),
                    "--state", os.path.join(self.root, "status", "heal.json"),
                ])
                self.assertEqual(code, 1)
                self.assertIn("Error:", err)
                self.assertIn(name, err)
                os.remove(path)

    def test_render_refuses_unsafe_repo_name_and_bad_json(self):
        contract = self.write(os.path.join(self.tmp, "contract.json"), json.dumps({"repos": {"KingVacua/..": {}}}))
        table = self.write(os.path.join(self.tmp, "table.json"), json.dumps({"repos": [{
            "repo": "KingVacua/..",
            "self_check": {"cron": "9,24,39,54 * * * *", "keepalive_cron": "7 4 1 * *"},
        }]}))
        args = self_check.argparse.Namespace(contract=contract, table=table, out=os.path.join(self.tmp, "out"))
        with self.assertRaises(SystemExit) as caught:
            self_check.render(args, now=NOW)
        self.assertIn("safe folder name", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out")))

        bad = self.write(os.path.join(self.tmp, "bad.json"), "{not json")
        with self.assertRaises(SystemExit) as caught:
            self_check.render(self_check.argparse.Namespace(contract=bad, table=table, out=os.path.join(self.tmp, "out")), now=NOW)
        self.assertIn("not valid JSON", str(caught.exception))

    def test_assess_skips_hostile_duplicate_and_out_of_range_runs(self):
        runs = [
            None,
            {"id": 1, "path": ".github/workflows/heartbeat.yml", "conclusion": "failure", "created_at": "2099-01-01T00:00:00Z"},
            {"id": 2, "path": ".github/workflows/heartbeat.yml", "conclusion": "failure", "created_at": "1970-01-01T00:00:00Z"},
            {"id": 3, "path": ".github/workflows/heartbeat.yml", "conclusion": "failure", "created_at": "2026-12-16T11:50:00Z"},
            {"id": 3, "path": ".github/workflows/heartbeat.yml", "conclusion": "failure", "created_at": "2026-12-16T11:50:00Z"},
            {"id": 4, "path": ".github/workflows/heartbeat.yml", "conclusion": 42, "created_at": "2026-12-16T11:50:00Z"},
        ]
        report = self_check.assess(REPO, [{"name": "heartbeat", "file": "heartbeat.yml",
                                           "path": ".github/workflows/heartbeat.yml", "period_minutes": 15}], runs, NOW)
        self.assertEqual(len(report["failed"]), 1)
        self.assertEqual(report["failed"][0]["run_id"], 3)
        self.assertGreaterEqual(len(report["skipped"]), 4)

    def test_keepalive_refuses_outside_symlink_and_keeps_inside_write(self):
        outside = self.write(os.path.join(self.tmp, "outside.md"), "keep\n")
        os.makedirs(os.path.join(self.root, ".github"), exist_ok=True)
        link = os.path.join(self.root, ".github", "keepalive.md")
        os.symlink(outside, link)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        code, out, err = self.call_main(self_check.main, ["keepalive", "--path", ".github/keepalive.md"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)
        with open(outside, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep\n")
        os.unlink(link)
        code, out, err = self.call_main(self_check.main, ["keepalive", "--path", ".github/keepalive.md"])
        self.assertEqual(code, 0, err)
        with open(link, encoding="utf-8") as handle:
            self.assertIn(dt.datetime.now(dt.timezone.utc).strftime("%Y-"), handle.read())


class HealHardeningTest(TempCase):
    class Client:
        def __init__(self, runs):
            self.runs = runs
            self.dispatches = []
            self.calls = []

        def get(self, path):
            self.calls.append(("GET", path))
            return {"workflow_runs": self.runs}

        def post(self, path, data=None):
            self.calls.append(("POST", path))
            self.dispatches.append((path, data))
            return {}

    def args(self, state=None):
        return heal.argparse.Namespace(
            repo=REPO, root=self.root, state=state or os.path.join(self.root, "status", "heal.json"),
            event="schedule", self_workflow=".github/workflows/self-check.yml",
            self_name="", cooldown_minutes=60,
        )

    def run_heal(self, client, **kwargs):
        args = kwargs.pop("args", None) or self.args(**kwargs)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = heal.run(args, now=NOW, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_duplicate_cron_lines_in_one_workflow_are_refused(self):
        self.workflow("heartbeat.yml", workflow_text().replace(
            "  workflow_dispatch:", "    - cron: '9,24,39,54 * * * *'\n  workflow_dispatch:"
        ))
        stamp = (NOW - dt.timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        client = self.Client([{"id": 7, "status": "completed", "conclusion": "success",
                               "created_at": stamp, "updated_at": stamp}])
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.calls, [])
        self.assertIn("duplicate cron line", err)

    def test_bad_future_and_epoch_run_timestamps_are_skipped_with_one_error(self):
        self.workflow()
        for stamp in ("2099-01-01T00:00:00Z", "1970-01-01T00:00:00Z", "not-a-date"):
            with self.subTest(stamp=stamp):
                client = self.Client([{"id": 7, "status": "completed", "created_at": stamp}])
                code, out, err = self.run_heal(client)
                self.assertEqual(code, 0)
                self.assertEqual(client.dispatches, [])
                self.assertIn("Error:", err)
                self.assertIn("heartbeat.yml", err)

    def test_duplicate_run_entries_are_deduped(self):
        self.workflow()
        stamp = (NOW - dt.timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        item = {"id": 7, "status": "completed", "conclusion": "success", "created_at": stamp, "updated_at": stamp}
        client = self.Client([item, dict(item)])
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 0)
        self.assertEqual(len(client.dispatches), 1)
        self.assertIn("duplicate", err)

    def test_corrupt_state_and_outside_symlink_do_not_dispatch_or_write(self):
        self.workflow()
        state = self.args().state
        outside = self.write(os.path.join(self.tmp, "outside.json"), '{"reruns": {}, "dispatches": {}}')
        os.makedirs(os.path.dirname(state), exist_ok=True)
        os.symlink(outside, state)
        client = self.Client([{"id": 7, "status": "completed",
                               "created_at": (NOW - dt.timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ")}])
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 1)
        self.assertEqual(client.calls, [])
        self.assertEqual(client.dispatches, [])
        self.assertIn("Error:", err)
        with open(outside, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"reruns": {}, "dispatches": {}}')
        os.unlink(state)
        self.write(state, "{not json")
        code, out, err = self.run_heal(client)
        self.assertEqual(code, 1)
        self.assertEqual(client.calls, [])
        self.assertIn("Error:", err)

    def test_unknown_state_field_is_refused_and_state_is_preserved(self):
        self.workflow()
        original = json.dumps({
            "reruns": {}, "dispatches": {}, "extra": {"keep": "me"},
        })
        state = self.write(os.path.join(self.root, "status", "heal.json"), original)
        stamp = (NOW - dt.timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        client = self.Client([{"id": 7, "status": "completed", "conclusion": "success",
                               "created_at": stamp, "updated_at": stamp}])
        code, out, err = self.run_heal(client, args=self.args(state=state))
        self.assertEqual(code, 1)
        self.assertEqual(client.dispatches, [])
        self.assertEqual(client.calls, [])
        self.assertIn("unknown field", err)
        with open(state, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)


class FreshnessHardeningTest(TempCase):
    class Client:
        def __init__(self, payload):
            self.payload = payload
            self.calls = []

        def newest_completed(self, repo_name, workflow_file):
            self.calls.append((repo_name, workflow_file))
            return self.payload

    def test_bad_workflow_files_are_findings_naming_the_file(self):
        good = self.write(os.path.join(self.root, ".github", "workflows", "heartbeat.yml"), workflow_text())
        bad_binary = os.path.join(self.root, ".github", "workflows", "binary.yml")
        self.write(bad_binary, b"\xff\xfe", binary=True)
        bad_huge = os.path.join(self.root, ".github", "workflows", "huge.yml")
        self.write(bad_huge, b"a" * (freshness.MAX_INPUT_BYTES + 5), binary=True)
        bad_tabs = os.path.join(self.root, ".github", "workflows", "tabs.yml")
        self.write(bad_tabs, b"name: x\non:\n\tschedule:\n\t\t- cron: '0 0 * * *'\n", binary=True)
        outside = self.write(os.path.join(self.tmp, "outside.yml"), workflow_text())
        bad_link = os.path.join(self.root, ".github", "workflows", "link.yml")
        os.symlink(outside, bad_link)
        lines = freshness.check(self.root, REPO, now=NOW, token="", client=self.Client({}))
        joined = "\n".join(lines)
        for name in ("binary.yml", "huge.yml", "tabs.yml", "link.yml"):
            self.assertIn(name, joined)
            self.assertTrue(any(name in line and ": P26 " in line for line in lines), joined)
        self.assertTrue(good)

    def test_bad_future_and_epoch_run_dates_are_never_fresh(self):
        self.workflow()
        for stamp in ("not-a-date", "2099-01-01T00:00:00Z", "1970-01-01T00:00:00Z"):
            with self.subTest(stamp=stamp):
                client = self.Client({"workflow_runs": [{"id": 1, "created_at": stamp}]})
                records = freshness.evaluate(self.root, REPO, now=NOW, token="t", client=client)
                self.assertEqual(records[0]["status"], "unknown")
                self.assertIn("timestamp", records[0]["reason"])
                self.assertNotEqual(records[0]["status"], "fresh")

    def test_output_is_sorted_and_stable_under_two_hash_seeds(self):
        self.write(os.path.join(self.root, ".github", "workflows", "b.yml"), "name: b\non:\n  schedule:\n\t- cron: '0 0 * * *'\n")
        self.write(os.path.join(self.root, ".github", "workflows", "a.yml"), "name: a\non:\n  schedule: []\n")
        env = dict(os.environ, GH_TOKEN="", PYTHONHASHSEED="1")
        script = os.path.join(ROOT, "scripts", "check_schedule_freshness.py")
        first = subprocess.run([sys.executable, script, self.root, "--repo-name", REPO],
                               capture_output=True, text=True, env=env)
        env["PYTHONHASHSEED"] = "2"
        second = subprocess.run([sys.executable, script, self.root, "--repo-name", REPO],
                                capture_output=True, text=True, env=env)
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, second.stdout)


class GuardAndDriftHardeningTest(TempCase):
    def test_guard_refuses_outside_symlink_and_oversize_and_still_checks_others(self):
        self.workflow("self-check.yml", "name: self-check\non: [workflow_dispatch]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python3 .github/self-check/self_check.py run\n      - run: python3 .github/self-check/huge.py\n")
        outside = self.write(os.path.join(self.tmp, "outside.py"), "def run():\n    target = item['file']\n    '/actions/workflows/%s/dispatches'\n")
        link = os.path.join(self.root, ".github", "self-check", "self_check.py")
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(outside, link)
        huge = os.path.join(self.root, ".github", "self-check", "huge.py")
        self.write(huge, b"x" * (guard.MAX_INPUT_BYTES + 5), binary=True)
        code, out, err = self.call_main(guard.main, [self.root, "--repo-name", REPO])
        self.assertEqual(code, 1)
        self.assertIn("self_check.py", out)
        self.assertIn("huge.py", out)
        self.assertIn("resolves outside", out)
        self.assertIn("larger than", out)

    def test_drift_refuses_template_symlink_before_exec_and_flags_bad_contract(self):
        marker = os.path.join(self.tmp, "executed.txt")
        outside = self.write(
            os.path.join(self.tmp, "evil_template.py"),
            "open(%r, 'w').write('ran')\n\ndef workflow_text(cron, keepalive_cron):\n    return 'x'\n" % marker,
        )
        canonical = self.write(os.path.join(self.tmp, "canonical.py"), "def workflow_text(cron, k):\n    return 'x'\n")
        heal_c = self.write(os.path.join(self.tmp, "heal_missed_schedules.py"), "print('heal')\n")
        self.workflow("self-check.yml", "name: self-check\non:\n  schedule:\n    - cron: '0 0 * * *'\n    - cron: '1 0 1 * *'\n")
        template = os.path.join(self.root, ".github", "self-check", "self_check.py")
        os.makedirs(os.path.dirname(template), exist_ok=True)
        os.symlink(outside, template)
        result = self.call_main(drift.main, [self.root, "--canonical", canonical, "--repo-name", REPO])
        self.assertEqual(result[0], 1)
        self.assertFalse(os.path.exists(marker))
        self.assertIn("self_check.py", result[1])
        self.assertIn("resolves outside", result[1])
        self.assertTrue(heal_c)

        contract = self.write(os.path.join(self.tmp, "contract.json"), json.dumps({
            "repos": {REPO: {"needs": "self-check"}},
        }))
        found = drift.check(self.root, canonical, REPO, contract)
        self.assertTrue(any("needs" in line and "P22" in line for line in found), found)

    def test_guard_and_drift_outputs_are_stable_under_two_hash_seeds(self):
        self.workflow("self-check.yml", "name: self-check\non: [workflow_dispatch]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python3 .github/self-check/self_check.py run\n")
        link = os.path.join(self.root, ".github", "self-check", "self_check.py")
        os.makedirs(os.path.dirname(link), exist_ok=True)
        self.write(link, "pass\n")
        canonical = self.write(os.path.join(self.tmp, "canonical.py"), "def workflow_text(c,k):\n    return 'x'\n")
        self.write(os.path.join(self.tmp, "heal_missed_schedules.py"), "print('heal')\n")
        cmds = [
            [sys.executable, os.path.join(ROOT, "scripts", "check_self_check_guard.py"), self.root, "--repo-name", REPO],
            [sys.executable, os.path.join(ROOT, "scripts", "check_self_check_drift.py"), self.root,
             "--canonical", canonical, "--repo-name", REPO],
        ]
        for cmd in cmds:
            with self.subTest(cmd=os.path.basename(cmd[1])):
                env = dict(os.environ, PYTHONHASHSEED="1")
                first = subprocess.run(cmd, capture_output=True, text=True, env=env)
                env["PYTHONHASHSEED"] = "2"
                second = subprocess.run(cmd, capture_output=True, text=True, env=env)
                self.assertEqual(first.returncode, 1)
                self.assertEqual(first.stdout, second.stdout)


class ScheduleReliabilityHardeningTest(TempCase):
    class Client:
        def __init__(self, listing, content):
            self.listing = listing
            self.content = content
            self.paths = []

        def get(self, path):
            self.paths.append(path)
            if "contents/.github/workflows?" in path or path.endswith("contents/.github/workflows?ref=main"):
                return self.listing
            if "/contents/.github/workflows/" in path:
                name = path.split("/contents/.github/workflows/", 1)[1].split("?", 1)[0]
                return {"content": base64.b64encode(self.content[name].encode()).decode(), "encoding": "base64"}
            if "/actions/workflows/" in path and path.split("?", 1)[0].endswith("/runs"):
                return {"total_count": 0, "workflow_runs": []}
            return {}

    def test_contract_and_now_and_days_fail_plain_before_network(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = reliability.main(["--contract", os.path.join(self.tmp, "missing.json")], client=object())
        self.assertEqual(code, 1)
        self.assertTrue(err.getvalue().startswith("Error:"), err.getvalue())
        self.assertIn("missing.json", err.getvalue())

        for label, content in (
            ("empty", ""),
            ("corrupt", "{not json"),
            ("wrong type", "[]"),
            ("bad repos", '{"repos": []}'),
        ):
            with self.subTest(label=label):
                path = self.write(os.path.join(self.tmp, "contract.json"), content)
                code, out, err = self.call_main(reliability.main, ["--contract", path], client=object())
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("Error:"), err)

        path = self.write(os.path.join(self.tmp, "ok.json"), json.dumps({"repos": {REPO: {}}}))
        for argv in (["--contract", path, "--days", "0"], ["--contract", path, "--days", "999"],
                     ["--contract", path, "--now", "1970-01-01T00:00:00Z"],
                     ["--contract", path, "--now", "not-a-date"]):
            with self.subTest(argv=argv):
                code, out, err = self.call_main(reliability.main, argv, client=object())
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("Error:"), err)

    def test_bad_workflow_parse_and_duplicate_listing_become_missing_rows(self):
        contract = {"repos": {REPO: {}}}
        client = self.Client(
            [{"name": "bad.yml", "path": ".github/workflows/bad.yml", "type": "file"}],
            {"bad.yml": "name: bad\non:\n\tschedule:\n\t\t- cron: '0 0 * * *'\n"},
        )
        payload = reliability.measure_contract(contract, client, NOW, days=30)
        self.assertEqual(payload["workflows"], [])
        self.assertEqual(payload["missing"][0]["file"], "bad.yml")
        self.assertIn("tab", payload["missing"][0]["reason"])

        dup = self.Client(
            [
                {"name": "a.yml", "path": ".github/workflows/a.yml", "type": "file"},
                {"name": "a.yml", "path": ".github/workflows/a.yml", "type": "file"},
            ],
            {},
        )
        payload = reliability.measure_contract(contract, dup, NOW, days=30)
        self.assertEqual(payload["workflows"], [])
        self.assertIn("duplicate", payload["missing"][0]["reason"])

    def test_duplicate_and_bad_run_entries_are_warned_and_not_counted(self):
        contract = {"repos": {REPO: {}}}
        good = {"id": "1", "event": "schedule", "created_at": (NOW - dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        runs = [good, dict(good), {"id": "2", "event": "schedule", "created_at": "2099-01-01T00:00:00Z"},
                {"id": "3", "event": "schedule", "created_at": "1970-01-01T00:00:00Z"}, "bad"]
        client = self.Client(
            [{"name": "daily.yml", "path": ".github/workflows/daily.yml", "type": "file"}],
            {"daily.yml": workflow_text("daily", "0 0 * * *")},
        )
        original_get = client.get

        def get(path):
            if "/actions/workflows/" in path and path.split("?", 1)[0].endswith("/runs"):
                return {"total_count": 5, "workflow_runs": runs}
            return original_get(path)

        client.get = get
        payload = reliability.measure_contract(contract, client, NOW, days=30)
        self.assertEqual(payload["workflows"][0]["actual"], 1)
        reasons = " ".join(item["reason"] for item in payload["warnings"])
        self.assertIn("duplicate", reasons)
        self.assertIn("timestamp", reasons)
        self.assertIn("not an object", reasons)
        self.assertIn("Warning:", reliability.render_markdown(payload))

    def test_bad_base64_contract_and_workflow_are_plain_errors(self):
        with self.assertRaises(reliability.ApiError):
            reliability.decode_content({"content": "not base64!!!", "encoding": "base64"}, "x")
        path = self.write(os.path.join(self.tmp, "big.json"), "x" * (reliability.MAX_INPUT_BYTES + 5))
        with self.assertRaises(ValueError):
            reliability.load_contract(path)


class LiveBreaksHardeningTest(TempCase):
    class Client:
        def __init__(self, runs, heads=None):
            self.runs = runs
            self.heads = heads or {REPO: "a" * 40}
            self.posts = []
            self.patches = []
            self.calls = []

        def get(self, path):
            self.calls.append(path)
            if "/commits/" in path:
                return {"sha": self.heads[REPO]}
            if "/actions/runs?" in path:
                return {"workflow_runs": self.runs}
            if path.startswith("/repos/%s/issues?" % "KingVacua/pre-push-audit"):
                return []
            return {}

        def post(self, path, payload):
            self.posts.append((path, payload))
            return {"number": 1}

        def patch(self, path, payload):
            self.patches.append((path, payload))
            return {}

    def test_marker_requires_exact_repo_boundary(self):
        issue = {"number": 1, "state": "open", "body": "<!-- live-break:KingVacua/Orca2 -->"}
        self.assertEqual(live.find_marker_issue([issue], "KingVacua/Orca"), (None, None))
        issue2 = {"number": 2, "state": "open", "body": "<!-- live-break:KingVacua/Orca -->"}
        self.assertEqual(live.find_marker_issue([issue2], "KingVacua/Orca")[0], issue2)

    def test_no_run_on_head_is_not_green(self):
        client = self.Client([])
        code, out, err = self.call_main(live.main, ["--repos", self.repos_file([REPO]), "--repo", "KingVacua/pre-push-audit"], client=client)
        self.assertEqual(code, 0, err)
        self.assertIn("no live break", out)
        self.assertIn("not green", out)
        self.assertEqual(client.posts, [])

    def repos_file(self, repos):
        return self.write(os.path.join(self.tmp, "repos.txt"), "\n".join(repos) + "\n")

    def test_bad_repo_list_files_give_one_error_naming_the_file(self):
        cases = {
            "missing": None,
            "empty": "",
            "utf8": b"\xff\xfe",
            "huge": b"a" * (live.MAX_INPUT_BYTES + 5),
            "badline": "not-a-repo\n",
            "longline": "a" * 500 + "/b\n",
        }
        for label, content in cases.items():
            with self.subTest(label=label):
                path = os.path.join(self.tmp, "%s.txt" % label)
                if content is None:
                    pass
                elif isinstance(content, bytes):
                    self.write(path, content, binary=True)
                else:
                    self.write(path, content)
                client = self.Client([])
                code, out, err = self.call_main(live.main, ["--repos", path, "--repo", "KingVacua/pre-push-audit"], client=client)
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("Error:"), err)
                self.assertIn(path, err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(client.calls, [])

    def test_closed_issue_without_a_run_id_is_not_reopened(self):
        head = "a" * 40
        state = {
            "repo": REPO, "head_sha": head, "quota_run": None, "quota_line": "",
            "green_run": None, "failed_jobs": [], "head_has_run": True,
            "live_run": {"id": 200, "name": "CI", "head_sha": head, "head_branch": "main",
                         "status": "completed", "conclusion": "failure"},
            "open_issue": None,
            "closed_issue": {"number": 8, "state": "closed", "body": "<!-- live-break:%s -->" % REPO},
        }
        client = self.Client([])
        lines, action = live.process_state(client, "KingVacua/pre-push-audit", state)
        self.assertEqual(action, "closed-unknown")
        self.assertEqual(client.patches, [])
        self.assertIn("no recorded run id", lines[0])


class UptimeHardeningTest(TempCase):
    def test_contract_errors_give_plain_error_and_no_report(self):
        out_path = os.path.join(self.tmp, "report.json")
        for label, content in (
            ("missing", None),
            ("empty", ""),
            ("corrupt", "{not json"),
            ("wrong", "[]"),
            ("norepos", '{"repos": {}}'),
            ("huge", "x" * (uptime.MAX_INPUT_BYTES + 5)),
        ):
            with self.subTest(label=label):
                path = os.path.join(self.tmp, label + ".json")
                if content is not None:
                    self.write(path, content)
                code, out, err = self.call_main(uptime.main, [
                    "report", "--contract", path, "--out", out_path,
                ])
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("Error:"), err)
                self.assertIn(path, err)
                self.assertFalse(os.path.exists(out_path))

    def test_bad_status_json_never_looks_ok(self):
        def opener(body, status=200):
            def call(request, timeout=30):
                if status != 200:
                    import urllib.error
                    raise urllib.error.HTTPError(request.full_url, status, "no", {}, None)
                return contextlib.closing(io.BytesIO(body))
            return call

        base = {
            "schema_version": 1, "repo": REPO,
            "repos": [{
                "repo": REPO, "checked_at": "2026-12-14T11:45:00Z", "maintenance": False,
                "newest": None, "failed": [], "late": [], "healed": [], "skipped": [],
            }],
        }
        cases = [
            ("empty", b""),
            ("notjson", b"not json"),
            ("wrong type", b"[]"),
            ("future", json.dumps(dict(base, repos=[dict(base["repos"][0], checked_at="2099-01-01T00:00:00Z")])).encode()),
            ("epoch", json.dumps(dict(base, repos=[dict(base["repos"][0], checked_at="1970-01-01T00:00:00Z")])).encode()),
            ("missing fields", json.dumps(dict(base, repos=[{"repo": REPO, "checked_at": "2026-12-14T11:45:00Z"}])).encode()),
            ("wrong repo", json.dumps(dict(base, repo="Other/x", repos=[dict(base["repos"][0], repo="Other/x")])).encode()),
            ("null failed", json.dumps(dict(base, repos=[dict(base["repos"][0], failed=None)])).encode()),
            ("bad entry", json.dumps(dict(base, repos=[dict(base["repos"][0], failed=[1])])).encode()),
        ]
        for label, body in cases:
            with self.subTest(label=label):
                row = uptime.fetch_status(REPO, opener=opener(body))
                self.assertEqual(row["state"], "unreadable", (label, row))
        row = uptime.fetch_status(REPO, opener=opener(json.dumps(base).encode()))
        self.assertEqual(row["state"], "ok")

    def test_table_bad_inputs_write_nothing_and_existing_corrupt_out_is_refused(self):
        out = os.path.join(self.tmp, "table.json")
        self.write(out, "{not json")
        repo_dir = os.path.join(self.tmp, "clones", "Orca")
        self.write(os.path.join(repo_dir, ".github", "workflows", "heartbeat.yml"), workflow_text())
        code, stdout, err = self.call_main(uptime.main, ["table", "--source-root", os.path.join(self.tmp, "clones"), "--out", out])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("Error:"), err)
        with open(out, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{not json")

        os.remove(out)
        bad_root = os.path.join(self.tmp, "badclones")
        bad_repo = os.path.join(bad_root, "Orca")
        bad_wf = os.path.join(bad_repo, ".github", "workflows", "bad.yml")
        self.write(bad_wf, b"\xff\xfe", binary=True)
        code, stdout, err = self.call_main(uptime.main, ["table", "--source-root", bad_root, "--out", out])
        self.assertEqual(code, 1)
        self.assertIn("bad.yml", err)
        self.assertFalse(os.path.exists(out))

        empty_root = os.path.join(self.tmp, "empty")
        os.makedirs(empty_root)
        code, stdout, err = self.call_main(uptime.main, ["table", "--source-root", empty_root, "--out", out])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("Error:"), err)
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
