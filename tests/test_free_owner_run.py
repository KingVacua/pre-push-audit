#!/usr/bin/env python3
"""Tests for the free owner audit path in scripts/free_owner_run.py."""

import builtins
import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import free_owner_run as free_run  # noqa: E402
import free_run_summary as free_summary  # noqa: E402
import product_protections as protections  # noqa: E402

REPO = "acme/widgets"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
NOW = "2026-12-31T15:00:00Z"


def make_config(
    folder,
    daily_cap=10,
    account_daily_cap=2,
    family_weekly_cap=15,
    account_weekly_cap=6,
    **overrides
):
    path = os.path.join(folder, "free-owner-run.json")
    payload = {
        "schema_version": 1,
        "daily_cap": daily_cap,
        "account_daily_cap": account_daily_cap,
        "family_weekly_cap": family_weekly_cap,
        "account_weekly_cap": account_weekly_cap,
        "max_repo_kb": 102400,
        "max_file_bytes": 1048576,
        "max_total_bytes": 20971520,
        "max_files": 5000,
        "max_tree_depth": 32,
        "wall_seconds": 120,
        "step_seconds": 60,
    }
    payload.update(overrides)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    return path


def write_allowed_stream(store, entries):
    """Write valid allowed records for rolling-window tests."""
    os.makedirs(os.path.dirname(store), exist_ok=True)
    prev_hash = free_run.GENESIS_HASH
    with open(store, "w", encoding="utf-8") as handle:
        for index, entry in enumerate(entries, 1):
            repository = entry["repository"]
            record = {}
            record.update(protections.minneapolis_time(entry["when"]))
            record.update(
                {
                    "repo_id": entry["repo_id"],
                    "repository": repository,
                    "family_id": entry.get("family_id", entry["repo_id"]),
                    "family_repository": entry.get("family_repository", repository),
                    "account": entry.get("account", repository.split("/", 1)[0]),
                    "commit": COMMIT,
                    "date": free_run._local_date(free_run._now_utc(entry["when"])),
                    "result": "pass",
                    "counter": index,
                    "day_count": 1,
                    "prev_hash": prev_hash,
                }
            )
            record["hash"] = free_run._record_hash(record)
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            prev_hash = record["hash"]


def make_finding(index):
    return {
        "source": "workflow_audit",
        "class": "errors",
        "title": "Workflow issue %d" % index,
        "where": ".github/workflows/ci.yml:%d" % index,
        "why_cost": "Cause number %d in plain words." % index,
        "detail": "Private detail that must not render.",
        "first_step": "Smallest fix number %d." % index,
        "weight": 90 - index,
    }


class PassingReportTests(unittest.TestCase):
    def test_passing_repo_gets_a_pass_and_no_fault_upsell(self):
        result = {
            "repository": REPO,
            "commit": COMMIT,
            "date": "2026-12-31",
            "findings": [],
        }
        text = free_run.render_free_report(result, NOW, run_id="run-pass")
        marker = protections.verify_customer_watermark(text)
        self.assertEqual(marker["run_id"], "run-pass")
        body = text.split("\n\n---\nCustomer:", 1)[0]
        self.assertIn("Result: PASS", body)
        self.assertNotIn("FAIL", body)
        self.assertNotIn("fail", body.lower())
        self.assertNotIn("What failed", body)
        self.assertIn(free_run.WATCH_PASS_LINE, body)
        self.assertEqual(protections.find_trade_secret_leaks(body), [])


class FailingReportTests(unittest.TestCase):
    def test_failing_repo_gets_every_cause_and_smallest_fix(self):
        findings = [make_finding(index) for index in range(1, 6)]
        hostile = {
            "source": "defusion",
            "class": "malicious data",
            "title": "Hostile finding: injected script",
            "where": "config/app.json:1",
            "why_cost": "A hostile item can change the result if it runs.",
            "first_step": "Contain it first.",
            "weight": 900,
            "hostile": True,
            "level": "high",
        }
        result = {
            "repository": REPO,
            "commit": COMMIT,
            "date": "2026-12-31",
            "findings": findings + [hostile],
        }
        text = free_run.render_free_report(result, NOW, run_id="run-fail")
        marker = protections.verify_customer_watermark(text)
        self.assertEqual(marker["run_id"], "run-fail")
        body = text.split("\n\n---\nCustomer:", 1)[0]
        self.assertIn("Result: FAIL", body)
        for index in range(1, 6):
            self.assertIn("Workflow issue %d" % index, body)
            self.assertIn("Cause number %d in plain words." % index, body)
            self.assertIn("Smallest fix number %d." % index, body)
        self.assertEqual(body.count("- What failed:"), 6)
        self.assertIn("Hostile problem found at level high", body)
        self.assertNotIn("Private detail that must not render.", body)
        self.assertIn(free_run.WATCH_FAIL_LINE, body)
        self.assertIn("keeps these causes from coming back", body)
        self.assertNotIn("prevented", body.lower())
        self.assertEqual(protections.find_trade_secret_leaks(body), [])


class GateTests(unittest.TestCase):
    def test_private_repo_is_refused_with_the_public_only_reason(self):
        def private_lookup(repo):
            return {"full_name": repo, "id": 99, "private": True, "default_branch": "main"}

        with self.assertRaises(free_run.FreeRunRefused) as caught:
            free_run.check_public_repository("KingVacua/kalshi-trading-bot", private_lookup)
        message = str(caught.exception)
        self.assertIn("Refused:", message)
        self.assertIn("private", message)
        self.assertIn("public repositories only", message)

    def test_private_repo_never_creates_a_report_or_a_record(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_config(folder)
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            out_dir = os.path.join(folder, "free-report")
            calls = []

            def private_lookup(repo):
                return {"full_name": repo, "id": 99, "private": True, "default_branch": "main"}

            def no_clone(*args, **kwargs):
                calls.append("clone")
                raise AssertionError("clone must not run for a private repository")

            with self.assertRaises(free_run.FreeRunRefused) as caught:
                free_run.run_free_audit(
                    "KingVacua/kalshi-trading-bot",
                    store_path=store,
                    out_dir=out_dir,
                    config_path=config,
                    now=NOW,
                    metadata_lookup=private_lookup,
                    clone_func=no_clone,
                )
            self.assertIn("public repositories only", str(caught.exception))
            self.assertEqual(calls, [])
            self.assertFalse(os.path.exists(os.path.join(out_dir, "free-report.md")))
            self.assertFalse(os.path.exists(store))

    def test_second_request_in_24_hours_is_refused_for_the_right_reason(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            gate = free_run.FreeRunGate(store, daily_cap=10, now=NOW)
            with gate.slot(4242, REPO, now=NOW) as slot:
                first = slot.finish(COMMIT, "pass")
            self.assertEqual(first["counter"], 1)
            later = "2026-12-31T18:00:00Z"
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                with gate.slot(4242, REPO, now=later):
                    pass
            message = str(caught.exception)
            self.assertIn("Refused:", message)
            self.assertIn("24 hours", message)
            self.assertIn(REPO, message)
            records = free_run.verify_free_run_store(store)
            self.assertEqual(len(records), 1)
            # The same numeric repo id is refused even after a rename.
            with self.assertRaises(free_run.FreeRunRefused) as renamed:
                with gate.slot(4242, "acme/renamed-widgets", now=later):
                    pass
            self.assertIn("24 hours", str(renamed.exception))
            allowed = "2027-01-01T15:00:00Z"
            with gate.slot(4242, REPO, now=allowed) as slot:
                second = slot.finish(COMMIT, "pass")
            self.assertEqual(second["counter"], 2)
            self.assertEqual(second["prev_hash"], first["hash"])

    def test_daily_cap_holds_when_requests_arrive_together(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            cap = 2
            count = 8
            barrier = threading.Barrier(count)
            outcomes = []
            lock = threading.Lock()

            def request(index):
                gate = free_run.FreeRunGate(store, daily_cap=cap, now=NOW)
                barrier.wait()
                try:
                    with gate.slot(1000 + index, "acme/repo-%d" % index, now=NOW) as slot:
                        record = slot.finish(COMMIT, "pass")
                    with lock:
                        outcomes.append(("ok", record["counter"]))
                except free_run.FreeRunRefused as error:
                    with lock:
                        outcomes.append(("refused", str(error)))

            threads = [
                threading.Thread(target=request, args=(index,)) for index in range(count)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            ok = [item for item in outcomes if item[0] == "ok"]
            refused = [item for item in outcomes if item[0] == "refused"]
            self.assertEqual(len(ok), cap)
            self.assertEqual(len(refused), count - cap)
            self.assertEqual(sorted(item[1] for item in ok), [1, 2])
            for _kind, message in refused:
                self.assertIn("Refused:", message)
                self.assertIn("daily limit", message)
            records = free_run.verify_free_run_store(store)
            self.assertEqual(len(records), cap)


class FamilyAndAccountLimitTests(unittest.TestCase):
    ROOT_REPO = "upstream/original"
    MIDDLE_REPO = "middle/renamed-fork"
    FORK_REPO = "attacker/unrelated-name"

    def _family_metadata(self):
        return {
            self.ROOT_REPO: {
                "full_name": self.ROOT_REPO,
                "id": 100,
                "private": False,
                "default_branch": "main",
                "size": 10,
                "fork": False,
            },
            self.MIDDLE_REPO: {
                "full_name": self.MIDDLE_REPO,
                "id": 200,
                "private": False,
                "default_branch": "main",
                "size": 10,
                "fork": True,
                "parent": {"id": 100, "full_name": self.ROOT_REPO},
            },
            self.FORK_REPO: {
                "full_name": self.FORK_REPO,
                "id": 300,
                "private": False,
                "default_branch": "main",
                "size": 10,
                "fork": True,
                "parent": {"id": 200, "full_name": self.MIDDLE_REPO},
            },
        }

    def _run(self, folder, repo, metadata, out_name, config, now=NOW):
        store = os.path.join(folder, "free-runs", "audit.jsonl")
        out_dir = os.path.join(folder, out_name)
        checkout = os.path.join(folder, "checkout")
        os.makedirs(checkout, exist_ok=True)

        def metadata_lookup(name):
            return dict(metadata[name])

        def head_lookup(name, branch):
            return COMMIT

        def clone_func(name, commit, room, clock, step_seconds):
            return checkout

        def analyze_func(name, commit, path, **kwargs):
            return {
                "repository": name,
                "commit": commit,
                "date": kwargs.get("date"),
                "findings": [],
            }

        return free_run.run_free_audit(
            repo,
            store_path=store,
            out_dir=out_dir,
            config_path=config,
            now=now,
            run_id="run-family",
            metadata_lookup=metadata_lookup,
            head_lookup=head_lookup,
            clone_func=clone_func,
            analyze_func=analyze_func,
        )

    def test_fork_after_upstream_run_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_config(folder, account_daily_cap=10)
            metadata = self._family_metadata()
            _result, _report_path, _record = self._run(
                folder, self.ROOT_REPO, metadata, "out-upstream", config
            )
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                self._run(folder, self.FORK_REPO, metadata, "out-fork", config)
            message = str(caught.exception)
            self.assertIn("Refused:", message)
            self.assertIn("24 hours", message)
            self.assertIn("repository family", message)
            self.assertIn(self.ROOT_REPO, message)
            self.assertFalse(os.path.exists(os.path.join(folder, "out-fork", "free-report.md")))
            self.assertEqual(len(free_run.verify_free_run_store(store)), 1)

    def test_fork_first_then_upstream_is_refused_and_fork_report_names_upstream(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_config(folder, account_daily_cap=10)
            metadata = self._family_metadata()
            result, report_path, record = self._run(
                folder, self.FORK_REPO, metadata, "out-fork", config
            )
            with open(report_path, encoding="utf-8") as handle:
                report = handle.read()
            self.assertIn(
                "counted against the upstream repository %s" % self.ROOT_REPO,
                report,
            )
            self.assertEqual(record["family_id"], 100)
            self.assertEqual(record["family_repository"], self.ROOT_REPO)
            self.assertEqual(record["account"], "attacker")
            self.assertEqual(record["commit"], COMMIT)
            self.assertEqual(result["note"],
                "This repository is a fork. This run counted against the upstream repository %s."
                % self.ROOT_REPO,
            )
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                self._run(folder, self.ROOT_REPO, metadata, "out-upstream", config)
            message = str(caught.exception)
            self.assertIn("Refused:", message)
            self.assertIn("24 hours", message)
            self.assertIn(self.ROOT_REPO, message)
            self.assertFalse(os.path.exists(os.path.join(folder, "out-upstream", "free-report.md")))
            self.assertEqual(len(free_run.verify_free_run_store(store)), 1)

    def test_per_account_cap_refuses_one_over_and_writes_no_report(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_config(folder, daily_cap=10, account_daily_cap=2)
            metadata = {
                "acme/one": {"full_name": "acme/one", "id": 501, "private": False, "default_branch": "main", "size": 10},
                "acme/two": {"full_name": "acme/two", "id": 502, "private": False, "default_branch": "main", "size": 10},
                "acme/three": {"full_name": "acme/three", "id": 503, "private": False, "default_branch": "main", "size": 10},
                "beta/one": {"full_name": "beta/one", "id": 601, "private": False, "default_branch": "main", "size": 10},
            }
            self._run(folder, "acme/one", metadata, "out-one", config)
            self._run(folder, "acme/two", metadata, "out-two", config)
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                self._run(folder, "acme/three", metadata, "out-three", config)
            message = str(caught.exception)
            self.assertIn("Refused:", message)
            self.assertIn("per-account daily limit of 2 runs", message)
            self.assertIn("account acme", message)
            self.assertFalse(os.path.exists(os.path.join(folder, "out-three", "free-report.md")))
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            self.assertEqual(len(free_run.verify_free_run_store(store)), 2)
            _result, _report_path, record = self._run(
                folder, "beta/one", metadata, "out-beta", config
            )
            self.assertEqual(record["account"], "beta")
            self.assertEqual(len(free_run.verify_free_run_store(store)), 3)

    def test_refusal_adds_refused_marker_and_no_report(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_config(folder, daily_cap=10, account_daily_cap=2)
            metadata = {
                "acme/one": {"full_name": "acme/one", "id": 501, "private": False, "default_branch": "main", "size": 10},
                "acme/two": {"full_name": "acme/two", "id": 502, "private": False, "default_branch": "main", "size": 10},
                "acme/three": {"full_name": "acme/three", "id": 503, "private": False, "default_branch": "main", "size": 10},
            }
            self._run(folder, "acme/one", metadata, "out-one", config)
            self._run(folder, "acme/two", metadata, "out-two", config)
            with self.assertRaises(free_run.FreeRunRefused):
                self._run(folder, "acme/three", metadata, "out-three", config)
            self.assertFalse(
                os.path.exists(os.path.join(folder, "out-three", "free-report.md"))
            )
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            self.assertEqual(len(free_run.verify_free_run_store(store)), 2)
            stream = free_run.verify_free_run_stream(store)
            self.assertEqual(len(stream), 3)
            refused = stream[-1]
            self.assertIs(refused["refused"], True)
            self.assertEqual(refused["result"], "refused")
            self.assertEqual(refused["reason_code"], "account_daily_cap")
            self.assertEqual(refused["commit"], free_run.NO_RUN_MARKER)
            self.assertEqual(refused["account"], "acme")


class RollingWindowTests(unittest.TestCase):
    def _gate(self, store, **overrides):
        settings = {
            "daily_cap": 10,
            "account_daily_cap": 2,
            "family_weekly_cap": 15,
            "account_weekly_cap": 6,
        }
        settings.update(overrides)
        return free_run.FreeRunGate(store, **settings)

    def test_midnight_reset_is_blocked_by_account_weekly_cap(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            seed = self._gate(
                store, account_daily_cap=10, now="2026-12-29T15:00:00Z"
            )
            times = [
                "2026-12-29T15:00:00Z",
                "2026-12-29T16:00:00Z",
                "2026-12-30T15:00:00Z",
                "2026-12-30T16:00:00Z",
                "2026-12-31T15:00:00Z",
                "2026-12-31T16:00:00Z",
            ]
            for index, when in enumerate(times):
                with seed.slot(
                    100 + index,
                    "acme/repo-%d" % index,
                    now=when,
                    family_id=100 + index,
                    account="acme",
                ) as slot:
                    slot.finish(COMMIT, "pass")
            attempt_time = "2027-01-01T06:01:00Z"
            gate = self._gate(store, now=attempt_time)
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                with gate.slot(
                    999,
                    "acme/fresh",
                    now=attempt_time,
                    family_id=999,
                    account="acme",
                ):
                    pass
            message = str(caught.exception)
            self.assertIn("Refused:", message)
            self.assertIn("per-account weekly limit of 6 runs", message)
            self.assertIn("account acme", message)
            self.assertIn("drops out at", message)
            self.assertIn("2027-01-05T15:00:00Z", message)
            self.assertIn("Minneapolis", message)
            stream = free_run.verify_free_run_stream(store)
            self.assertEqual(len(stream), 7)
            self.assertEqual(len(free_run.verify_free_run_store(store)), 6)
            self.assertIs(stream[-1]["refused"], True)
            self.assertEqual(stream[-1]["reason_code"], "account_weekly_cap")
            self.assertEqual(stream[-1]["result"], "refused")

    def test_family_weekly_cap_refuses_after_midnight_and_names_dropout(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            base = dt.datetime(2026, 12, 25, 15, 0, tzinfo=dt.timezone.utc)
            entries = []
            for index in range(15):
                when = base + dt.timedelta(hours=7 * index)
                entries.append(
                    {
                        "when": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "repo_id": 100,
                        "repository": "upstream/original",
                        "family_id": 100,
                        "family_repository": "upstream/original",
                        "account": "upstream",
                    }
                )
            write_allowed_stream(store, entries)
            attempt_time = "2027-01-01T06:01:00Z"
            gate = self._gate(store, now=attempt_time)
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                with gate.slot(
                    100,
                    "upstream/original",
                    now=attempt_time,
                    family_id=100,
                    family_repository="upstream/original",
                    account="upstream",
                ):
                    pass
            message = str(caught.exception)
            self.assertIn("Refused:", message)
            self.assertIn("family weekly limit of 15 runs", message)
            self.assertIn("repository family upstream/original", message)
            self.assertIn("drops out at", message)
            self.assertIn("2027-01-01T15:00:00Z", message)
            self.assertIn("Minneapolis", message)
            stream = free_run.verify_free_run_stream(store)
            self.assertEqual(len(stream), 16)
            self.assertEqual(len(free_run.verify_free_run_store(store)), 15)
            self.assertIs(stream[-1]["refused"], True)
            self.assertEqual(stream[-1]["reason_code"], "family_weekly_cap")

    def test_run_seven_days_and_one_minute_old_does_not_count(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            entries = [
                {
                    "when": "2027-01-03T14:59:00Z",
                    "repo_id": 10,
                    "repository": "acme/old",
                    "family_id": 10,
                    "account": "acme",
                }
            ]
            for index, day in enumerate(range(5, 10)):
                when = "2027-01-%02dT10:00:00Z" % day
                entries.append(
                    {
                        "when": when,
                        "repo_id": 20 + index,
                        "repository": "acme/recent-%d" % index,
                        "family_id": 20 + index,
                        "account": "acme",
                    }
                )
            write_allowed_stream(store, entries)
            attempt_time = "2027-01-10T15:00:00Z"
            gate = self._gate(store, now=attempt_time)
            with gate.slot(
                99,
                "acme/new",
                now=attempt_time,
                family_id=99,
                account="acme",
            ) as slot:
                record = slot.finish(COMMIT, "pass")
            self.assertEqual(record["result"], "pass")
            self.assertEqual(len(free_run.verify_free_run_store(store)), 7)
            self.assertEqual(len(free_run.verify_free_run_stream(store)), 7)

    def test_summary_counts_match_record_file(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            day1 = "2026-12-31T15:00:00Z"
            day2 = "2027-01-01T15:00:00Z"
            for index in range(2):
                with self._gate(store, now=day1).slot(
                    1 + index,
                    "acme/one" if index == 0 else "acme/two",
                    now=day1,
                    family_id=1 + index,
                    account="acme",
                ) as slot:
                    slot.finish(COMMIT, "pass")
            for index in range(4):
                try:
                    with self._gate(store, now=day1).slot(
                        3 + index,
                        "acme/three-%d" % index,
                        now=day1,
                        family_id=3 + index,
                        account="acme",
                    ):
                        pass
                except free_run.FreeRunRefused:
                    pass
            try:
                with self._gate(store, now=day1).slot(
                    1, "acme/one", now=day1, family_id=1, account="acme"
                ):
                    pass
            except free_run.FreeRunRefused:
                pass
            for index in range(2):
                with self._gate(store, now=day2).slot(
                    7 + index,
                    "beta/one" if index == 0 else "beta/two",
                    now=day2,
                    family_id=7 + index,
                    account="beta",
                ) as slot:
                    slot.finish(COMMIT, "pass")
            try:
                with self._gate(store, now=day2).slot(
                    9, "beta/three", now=day2, family_id=9, account="beta"
                ):
                    pass
            except free_run.FreeRunRefused:
                pass
            stream = free_run.verify_free_run_stream(store)
            self.assertEqual(len(stream), 10)
            self.assertEqual(len(free_run.verify_free_run_store(store)), 4)
            expected = [
                "2026-12-31: allowed=2; refused_by_reason=5 (account_daily_cap=4, family_24h=1); accounts_over_3=1 (acme=5)",
                "2027-01-01: allowed=2; refused_by_reason=1 (account_daily_cap=1); accounts_over_3=0 (none)",
            ]
            self.assertEqual(free_summary.format_summary(stream), expected)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = free_summary.main(["--store", store])
            self.assertEqual(code, 0)
            self.assertEqual(output.getvalue().strip().splitlines(), expected)


class RecordAndRunTests(unittest.TestCase):
    def test_record_is_appended_in_minneapolis_time_with_utc_and_counter(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            gate = free_run.FreeRunGate(store, daily_cap=10, now=NOW)
            with gate.slot(7, REPO, now=NOW) as slot:
                record = slot.finish(COMMIT, "fail")
            times = protections.minneapolis_time(NOW)
            self.assertEqual(record["time_minneapolis"], times["time_minneapolis"])
            self.assertEqual(record["time_utc"], "2026-12-31T15:00:00Z")
            self.assertEqual(record["repository"], REPO)
            self.assertEqual(record["repo_id"], 7)
            self.assertEqual(record["commit"], COMMIT)
            self.assertEqual(record["date"], "2026-12-31")
            self.assertEqual(record["result"], "fail")
            self.assertEqual(record["counter"], 1)
            self.assertEqual(record["day_count"], 1)
            self.assertEqual(record["prev_hash"], free_run.GENESIS_HASH)
            self.assertEqual(free_run.verify_free_run_store(store), [record])
            with open(store, encoding="utf-8") as handle:
                lines = handle.readlines()
            self.assertEqual(lines, [json.dumps(record, ensure_ascii=False) + "\n"])

    def test_tampered_record_is_refused_not_silently_appended(self):
        with tempfile.TemporaryDirectory() as folder:
            store = os.path.join(folder, "audit.jsonl")
            gate = free_run.FreeRunGate(store, daily_cap=10, now=NOW)
            with gate.slot(7, REPO, now=NOW) as slot:
                first = slot.finish(COMMIT, "pass")
            with open(store, "w", encoding="utf-8") as handle:
                changed = dict(first)
                changed["result"] = "fail"
                handle.write(json.dumps(changed, ensure_ascii=False) + "\n")
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                with gate.slot(8, "acme/other", now=NOW):
                    pass
            self.assertIn("record store could not be verified", str(caught.exception))

    def test_free_run_uses_default_branch_head_and_keeps_only_report_and_record(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_config(folder)
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            out_dir = os.path.join(folder, "free-report")
            checkout = os.path.join(folder, "checkout")
            os.makedirs(checkout)
            with open(os.path.join(checkout, "owned_code.py"), "w", encoding="utf-8") as handle:
                handle.write("SECRET_REPOSITORY_CODE = 'never store this'\n")
            seen = {}

            def metadata_lookup(repo):
                return {"full_name": repo, "id": 321, "private": False, "default_branch": "trunk"}

            def head_lookup(repo, branch):
                seen["head"] = (repo, branch)
                return COMMIT

            def clone_func(repo, commit, room, clock, step_seconds):
                seen["clone"] = (repo, commit)
                return checkout

            def analyze_func(repo, commit, path, **kwargs):
                seen["analyze"] = (repo, commit, path)
                return {
                    "repository": repo,
                    "commit": commit,
                    "date": kwargs.get("date"),
                    "findings": [make_finding(1), make_finding(2), make_finding(3)],
                }

            result, report_path, record = free_run.run_free_audit(
                REPO,
                store_path=store,
                out_dir=out_dir,
                config_path=config,
                now=NOW,
                run_id="run-free-1",
                metadata_lookup=metadata_lookup,
                head_lookup=head_lookup,
                clone_func=clone_func,
                analyze_func=analyze_func,
            )
            self.assertEqual(seen["head"], (REPO, "trunk"))
            self.assertEqual(seen["clone"], (REPO, COMMIT))
            self.assertEqual(seen["analyze"][:2], (REPO, COMMIT))
            self.assertEqual(len(result["findings"]), 3)
            self.assertEqual(record["result"], "fail")
            self.assertEqual(record["commit"], COMMIT)
            self.assertEqual(record["counter"], 1)
            self.assertEqual(record["day_count"], 1)
            self.assertEqual(sorted(os.listdir(out_dir)), ["free-report.md"])
            self.assertEqual(sorted(os.listdir(os.path.dirname(store))), ["audit.jsonl"])
            with open(report_path, encoding="utf-8") as handle:
                report = handle.read()
            with open(store, encoding="utf-8") as handle:
                store_text = handle.read()
            self.assertIn("Result: FAIL", report)
            self.assertIn("Workflow issue 1", report)
            self.assertIn("Workflow issue 2", report)
            self.assertIn("Workflow issue 3", report)
            self.assertNotIn("SECRET_REPOSITORY_CODE", report)
            self.assertNotIn("SECRET_REPOSITORY_CODE", store_text)
            self.assertNotIn("never store this", store_text)
            self.assertEqual(protections.find_trade_secret_leaks(report), [])


class SafetyHardeningTests(unittest.TestCase):
    def _run(self, folder, checkout, metadata=None, head=None, **overrides):
        config = make_config(folder, **overrides)
        store = os.path.join(folder, "free-runs", "audit.jsonl")
        out_dir = os.path.join(folder, "free-report")
        seen = {}

        def metadata_lookup(repo):
            if metadata is not None:
                return dict(metadata, full_name=repo)
            return {"full_name": repo, "id": 808, "private": False, "default_branch": "main", "size": 10}

        def head_lookup(repo, branch):
            if head is not None:
                return head
            return COMMIT

        def clone_func(repo, commit, room, clock, step_seconds):
            seen["clone"] = True
            return checkout

        result, report_path, record = free_run.run_free_audit(
            REPO,
            store_path=store,
            out_dir=out_dir,
            config_path=config,
            now=NOW,
            run_id="run-safe",
            metadata_lookup=metadata_lookup,
            head_lookup=head_lookup,
            clone_func=clone_func,
        )
        with open(report_path, encoding="utf-8") as handle:
            report = handle.read()
        return result, report, record, store, out_dir, seen

    def _checkout(self, folder):
        path = os.path.join(folder, "checkout")
        os.makedirs(path)
        return path

    def test_repository_with_no_workflows_ends_with_result_line(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            with open(os.path.join(checkout, "README.md"), "w", encoding="utf-8") as handle:
                handle.write("hello world\n")
            result, report, record, _store, _out, _seen = self._run(folder, checkout)
            self.assertIn("Result:", report)
            self.assertIn(record["result"].upper(), report)
            self.assertTrue(any(".github/workflows/" in item.get("where", "") for item in result["findings"]))

    def test_empty_repository_ends_with_result_line_and_record_marker(self):
        with tempfile.TemporaryDirectory() as folder:
            self._checkout(folder)
            config = make_config(folder, daily_cap=1, account_daily_cap=2)
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            out_dir = os.path.join(folder, "free-report")

            def metadata_lookup(repo):
                return {"full_name": repo, "id": 809, "private": False, "default_branch": "main", "size": 0}

            def empty_head(repo, branch):
                raise free_run.FreeRunEmptyRepository("empty repository")

            result, report_path, record = free_run.run_free_audit(
                REPO,
                store_path=store,
                out_dir=out_dir,
                config_path=config,
                now=NOW,
                run_id="run-empty",
                metadata_lookup=metadata_lookup,
                head_lookup=empty_head,
            )
            with open(report_path, encoding="utf-8") as handle:
                report = handle.read()
            self.assertIn("Result: PASS", report)
            self.assertIn("no commits on its default branch", report)
            self.assertIsNotNone(record)
            self.assertEqual(record["commit"], free_run.NO_COMMIT_MARKER)
            self.assertEqual(record["result"], "pass")
            self.assertEqual(record["counter"], 1)
            self.assertEqual(record["day_count"], 1)
            self.assertEqual(record["account"], "acme")
            self.assertEqual(len(free_run.verify_free_run_store(store)), 1)
            self.assertEqual(result["mode"], "free-owner-empty")
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                free_run.run_free_audit(
                    "acme/other",
                    store_path=store,
                    out_dir=os.path.join(folder, "free-report-2"),
                    config_path=config,
                    now=NOW,
                    metadata_lookup=lambda repo: {"full_name": repo, "id": 999, "private": False, "default_branch": "main", "size": 0},
                    head_lookup=empty_head,
                )
            self.assertIn("daily limit of 1 runs", str(caught.exception))
            self.assertFalse(
                os.path.exists(os.path.join(folder, "free-report-2", "free-report.md"))
            )
            self.assertEqual(len(free_run.verify_free_run_store(store)), 1)

    def test_archived_repository_ends_with_result_line(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            with open(os.path.join(checkout, "README.md"), "w", encoding="utf-8") as handle:
                handle.write("archived but readable\n")
            result, report, record, _store, _out, _seen = self._run(
                folder,
                checkout,
                metadata={"id": 810, "private": False, "default_branch": "main", "size": 1, "archived": True},
            )
            self.assertIn("Result:", report)
            self.assertIn(record["result"].upper(), report)
            self.assertIn("archived", report)
            self.assertEqual(result["note"], "This repository is archived. The run checked the default branch head as it is.")

    def test_huge_repository_is_refused_before_clone(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            config = make_config(folder, max_repo_kb=10)
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            out_dir = os.path.join(folder, "free-report")
            called = []

            def metadata_lookup(repo):
                return {"full_name": repo, "id": 811, "private": False, "default_branch": "main", "size": 11}

            def no_clone(*args, **kwargs):
                called.append(True)
                raise AssertionError("clone must not run for a huge repository")

            with self.assertRaises(free_run.FreeRunRefused) as caught:
                free_run.run_free_audit(
                    REPO,
                    store_path=store,
                    out_dir=out_dir,
                    config_path=config,
                    now=NOW,
                    metadata_lookup=metadata_lookup,
                    head_lookup=lambda repo, branch: COMMIT,
                    clone_func=no_clone,
                )
            self.assertIn("Refused:", str(caught.exception))
            self.assertIn("size limit", str(caught.exception))
            self.assertEqual(called, [])
            self.assertFalse(os.path.exists(os.path.join(out_dir, "free-report.md")))

    def test_very_large_single_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            with open(os.path.join(checkout, "big.txt"), "w", encoding="utf-8") as handle:
                handle.write("x" * 64)
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                self._run(folder, checkout, max_file_bytes=16)
            self.assertIn("Refused:", str(caught.exception))
            self.assertIn("file size limit", str(caught.exception))
            self.assertFalse(os.path.exists(os.path.join(folder, "free-report", "free-report.md")))

    def test_deep_directory_tree_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            nested = os.path.join(checkout, "a", "b", "c", "d")
            os.makedirs(nested)
            with open(os.path.join(nested, "deep.txt"), "w", encoding="utf-8") as handle:
                handle.write("deep\n")
            with self.assertRaises(free_run.FreeRunRefused) as caught:
                self._run(folder, checkout, max_tree_depth=2)
            self.assertIn("Refused:", str(caught.exception))
            self.assertIn("deeper than the free run limit", str(caught.exception))

    def test_symlink_outside_checkout_is_never_read(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            sentinel = os.path.join(folder, "outside-secret.txt")
            with open(sentinel, "w", encoding="utf-8") as handle:
                handle.write("TOP_SECRET_OUTSIDE_VALUE\n")
            os.symlink(sentinel, os.path.join(checkout, "leak.txt"))
            opened = []
            real_open = builtins.open

            def guarded_open(file, *args, **kwargs):
                opened.append(os.path.realpath(os.fspath(file)))
                return real_open(file, *args, **kwargs)

            with mock.patch("builtins.open", side_effect=guarded_open):
                result, report, record, _store, _out, _seen = self._run(folder, checkout)
            self.assertNotIn(os.path.realpath(sentinel), opened)
            self.assertNotIn("TOP_SECRET_OUTSIDE_VALUE", report)
            self.assertIn("Result: FAIL", report)
            self.assertEqual(record["result"], "fail")
            self.assertTrue(
                any(
                    item.get("hostile") and "Symbolic link points outside the checkout" == item.get("title")
                    for item in result["findings"]
                )
            )

    def test_path_with_parent_reference_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            sentinel = os.path.join(folder, "outside.txt")
            with open(sentinel, "w", encoding="utf-8") as handle:
                handle.write("DO_NOT_READ\n")
            self.assertIsNone(free_run._safe_child_path(checkout, "../outside.txt"))
            self.assertIsNone(free_run._safe_child_path(checkout, "a/../../outside.txt"))
            self.assertIsNone(free_run._safe_child_path(checkout, "/etc/passwd"))
            os.symlink("../outside.txt", os.path.join(checkout, "escape.txt"))
            result, report, _record, _store, _out, _seen = self._run(folder, checkout)
            self.assertNotIn("DO_NOT_READ", report)
            self.assertTrue(
                any(
                    item.get("hostile") and "Symbolic link points outside the checkout" == item.get("title")
                    for item in result["findings"]
                )
            )

    def test_broken_workflow_symlink_ends_with_result_line(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            workflows = os.path.join(checkout, ".github", "workflows")
            os.makedirs(workflows)
            os.symlink(os.path.join(folder, "missing.yml"), os.path.join(workflows, "ci.yml"))
            result, report, record, _store, _out, _seen = self._run(folder, checkout)
            self.assertIn("Result: FAIL", report)
            self.assertIn("Workflow file is a broken symbolic link", report)
            self.assertEqual(record["result"], "fail")

    def test_binary_blob_named_like_workflow_ends_with_result_line(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            workflows = os.path.join(checkout, ".github", "workflows")
            os.makedirs(workflows)
            with open(os.path.join(workflows, "ci.yml"), "wb") as handle:
                handle.write(b"\x89PNG\r\n\x1a\n\x00\xff\xfe binary blob")
            result, report, record, _store, _out, _seen = self._run(folder, checkout)
            self.assertIn("Result: FAIL", report)
            self.assertIn("Workflow audit could not finish", report)
            self.assertEqual(record["result"], "fail")

    def test_hanging_run_stops_at_timeout_and_writes_honest_result(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            config = make_config(folder, wall_seconds=1, step_seconds=1)
            store = os.path.join(folder, "free-runs", "audit.jsonl")
            out_dir = os.path.join(folder, "free-report")
            release = threading.Event()

            def metadata_lookup(repo):
                return {"full_name": repo, "id": 812, "private": False, "default_branch": "main", "size": 1}

            def clone_func(repo, commit, room, clock, step_seconds):
                return checkout

            def hanging_analyze(*args, **kwargs):
                release.wait(10)
                return {"repository": REPO, "commit": COMMIT, "findings": []}

            result, report_path, record = free_run.run_free_audit(
                REPO,
                store_path=store,
                out_dir=out_dir,
                config_path=config,
                now=NOW,
                run_id="run-timeout",
                metadata_lookup=metadata_lookup,
                head_lookup=lambda repo, branch: COMMIT,
                clone_func=clone_func,
                analyze_func=hanging_analyze,
            )
            release.set()
            with open(report_path, encoding="utf-8") as handle:
                report = handle.read()
            self.assertIn("Result: FAIL", report)
            self.assertIn("Run stopped at the time limit", report)
            self.assertEqual(record["result"], "fail")
            self.assertEqual(result["mode"], "free-owner-timeout")

    def test_analysis_only_parses_files_and_never_runs_repo_code(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self._checkout(folder)
            marker = os.path.join(checkout, "EXECUTED_MARKER")
            with open(os.path.join(checkout, "setup.py"), "w", encoding="utf-8") as handle:
                handle.write("open(%r, 'w').write('ran')\n" % marker)
            with open(os.path.join(checkout, "test_evil.py"), "w", encoding="utf-8") as handle:
                handle.write("open(%r, 'w').write('ran')\n" % marker)
            workflows = os.path.join(checkout, ".github", "workflows")
            os.makedirs(workflows)
            with open(os.path.join(workflows, "ci.yml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: test\n"
                    "on: push\n"
                    "permissions: {}\n"
                    "jobs:\n"
                    "  test:\n"
                    "    runs-on: ubuntu-latest\n"
                    "    steps:\n"
                    "      - run: python3 setup.py\n"
                    "      - run: pytest\n"
                )
            failure = AssertionError("the free run must not start a subprocess")
            with mock.patch.object(subprocess, "Popen", side_effect=failure), \
                 mock.patch.object(subprocess, "run", side_effect=failure), \
                 mock.patch.object(subprocess, "call", side_effect=failure), \
                 mock.patch.object(subprocess, "check_call", side_effect=failure), \
                 mock.patch.object(subprocess, "check_output", side_effect=failure), \
                 mock.patch.object(os, "system", side_effect=failure):
                result = free_run.analyze_free_checkout(
                    REPO,
                    COMMIT,
                    checkout,
                    date="2026-12-31",
                    limits=free_run.DEFAULT_LIMITS,
                )
            self.assertFalse(os.path.exists(marker))
            self.assertEqual(result["mode"], "free-owner-static")
            self.assertTrue(all("source" in item for item in result["findings"]))


if __name__ == "__main__":
    unittest.main()
