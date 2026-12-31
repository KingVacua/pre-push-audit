#!/usr/bin/env python3
"""Tests for the free owner audit path in scripts/free_owner_run.py."""

import json
import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import free_owner_run as free_run  # noqa: E402
import product_protections as protections  # noqa: E402

REPO = "acme/widgets"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
NOW = "2026-12-31T15:00:00Z"


def make_config(folder, daily_cap=10):
    path = os.path.join(folder, "free-owner-run.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"schema_version": 1, "daily_cap": daily_cap}, handle)
    return path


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


if __name__ == "__main__":
    unittest.main()
