#!/usr/bin/env python3
"""Tests for the product protections in scripts/product_protections.py."""

import glob
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_sandbox as sandbox  # noqa: E402
import product_protections as protections  # noqa: E402

REPO = "acme/widgets"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


class LicenceTests(unittest.TestCase):
    def test_proprietary_licence_names_owner_and_is_not_open_source(self):
        path = os.path.join(ROOT, "LICENCE")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("Jermont Arthur Powell", text)
        self.assertIn("All rights stay with Jermont Arthur Powell", text)
        self.assertIn("not open source", text.lower())
        self.assertIn("limited", text.lower())
        self.assertIn("report", text.lower())
        self.assertIn("no method", text.lower())
        self.assertIn("copy", text.lower())


class TradeSecretTests(unittest.TestCase):
    def test_register_covers_each_required_area_with_a_privacy_line(self):
        with open(os.path.join(ROOT, "docs", "trade-secrets.md"), encoding="utf-8") as handle:
            docs_text = handle.read()
        entries = protections.load_trade_secrets(ROOT)
        ids = {entry["id"] for entry in entries}
        for required in ("defusion-map", "detection-rules", "check-names", "scoring", "thresholds", "allowlist"):
            self.assertIn(required, ids)
        for entry in entries:
            self.assertTrue(entry.get("terms"))
            self.assertTrue(entry.get("kept_private"))
            self.assertIn(entry["title"], docs_text)
            self.assertIn(entry["id"], docs_text)

    def test_no_registered_string_in_public_docs_or_customer_report(self):
        terms = protections.trade_secret_terms()
        docs = [os.path.join(ROOT, "README.md")]
        docs += sorted(glob.glob(os.path.join(ROOT, "docs", "*.md")))
        docs = [path for path in docs if os.path.abspath(path) != os.path.abspath(os.path.join(ROOT, "docs", "trade-secrets.md"))]
        for path in docs:
            with open(path, encoding="utf-8") as handle:
                leaks = protections.find_trade_secret_leaks(handle.read(), terms)
            self.assertEqual(leaks, [], "%s leaks %s" % (path, leaks))

        finding = sandbox.make_finding(
            "defusion",
            "malicious data",
            "Hostile finding: injected script in a workflow or build file",
            "config/app.json:1",
            "A hostile item can change the result if it runs.",
            "Full chain and evidence stay in the private map.",
            weight=900,
            hostile=True,
            level="high",
        )
        report = {
            "repository": REPO,
            "commit": COMMIT,
            "date": "2026-12-31",
            "findings": [finding],
        }
        with tempfile.TemporaryDirectory() as out_dir:
            customer_path, _ = sandbox.write_reports(
                report, out_dir, run_id="run-1", utc_time="2026-12-31T04:15:00Z"
            )
            with open(customer_path, encoding="utf-8") as handle:
                customer = handle.read()
        self.assertEqual(protections.find_trade_secret_leaks(customer, terms), [])
        self.assertEqual(protections.find_trade_secret_leaks("copy " + terms[0], terms), [terms[0]])

    def test_leak_scanner_catches_term_in_a_public_doc_or_customer_report(self):
        terms = protections.trade_secret_terms()
        self.assertTrue(terms)
        self.assertEqual(
            protections.find_trade_secret_leaks("a customer report mentions HOSTILE_KINDS", terms),
            ["HOSTILE_KINDS"],
        )


class WatermarkTests(unittest.TestCase):
    def test_two_customer_reports_differ_and_include_marker_fields(self):
        body = "# Sandbox report for acme/widgets\n\nNo front item is ready to show yet.\n"
        first = protections.add_customer_watermark(body, "acme-widgets", "run-1", "2026-12-31T04:15:00Z")
        second = protections.add_customer_watermark(body, "acme-widgets", "run-2", "2026-12-31T05:15:00Z")
        self.assertNotEqual(first, second)
        marker_one = protections.verify_customer_watermark(first)
        marker_two = protections.verify_customer_watermark(second)
        self.assertEqual(marker_one["customer_slug"], "acme-widgets")
        self.assertEqual(marker_one["run_id"], "run-1")
        self.assertEqual(marker_one["created_utc"], "2026-12-31T04:15:00Z")
        self.assertEqual(marker_one["issued_to"], "acme-widgets")
        self.assertEqual(marker_one["notice"], "Issued to acme-widgets only.")
        self.assertEqual(marker_one["body_sha256"], protections.short_hash(body.rstrip() + "\n"))
        self.assertNotEqual(marker_one["run_id"], marker_two["run_id"])
        self.assertNotEqual(marker_one["created_utc"], marker_two["created_utc"])
        changed_body = protections.add_customer_watermark(body + "More text.\n", "acme-widgets", "run-1", "2026-12-31T04:15:00Z")
        self.assertNotEqual(protections.verify_customer_watermark(changed_body)["body_sha256"], marker_one["body_sha256"])
        self.assertIn("Issued to acme-widgets only.", first)
        self.assertNotIn("defusion", first.lower())
        self.assertNotIn("HOSTILE_KINDS", first)

    def test_tampered_customer_body_no_longer_matches_its_hash(self):
        body = "# Sandbox report for acme/widgets\n\nOriginal text.\n"
        marked = protections.add_customer_watermark(body, "acme-widgets", "run-1", "2026-12-31T04:15:00Z")
        tampered = marked.replace("Original text.", "Changed text.")
        with self.assertRaises(protections.WatermarkError):
            protections.verify_customer_watermark(tampered)

    def test_private_report_watermark_differs_and_detects_tampering(self):
        report = {"repository": REPO, "commit": COMMIT, "date": "2026-12-31", "findings": []}
        first = protections.add_private_watermark(report, "acme-widgets", "run-1", "2026-12-31T04:15:00Z")
        second = protections.add_private_watermark(report, "acme-widgets", "run-2", "2026-12-31T05:15:00Z")
        self.assertNotEqual(first["watermark"], second["watermark"])
        self.assertEqual(protections.verify_private_watermark(first)["run_id"], "run-1")
        changed = json.loads(json.dumps(first))
        changed["findings"].append({"title": "tampered"})
        with self.assertRaises(protections.WatermarkError):
            protections.verify_private_watermark(changed)


class AuditTrailTests(unittest.TestCase):
    def event(self, actor="KingVacua"):
        return {
            "event": "sandbox_run",
            "actor": actor,
            "repository": REPO,
            "commit": COMMIT,
            "room": {"steps": [{"name": "inventory", "ran": True, "status": "ran"}], "scenarios": 10, "scenarios_ran": 10},
            "findings_by_level": {"high": 1, "medium": 2, "low": 3},
            "sent": [{"path": "customer.md", "bytes": 10, "sha256": "a" * 64}],
            "audit_file": "audit.jsonl",
        }

    def test_append_writes_one_json_line_with_minneapolis_and_utc(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "audit.jsonl")
            moment = protections.as_utc("2026-12-31T04:15:00Z")
            record = protections.append_audit_event(path, self.event(), moment=moment)
            with open(path, encoding="utf-8") as handle:
                lines = handle.readlines()
        self.assertEqual(len(lines), 1)
        parsed = json.loads(lines[0])
        self.assertEqual(parsed["time_minneapolis"], "2026-12-30 22:15:00 CST")
        self.assertEqual(parsed["time_utc"], "2026-12-31T04:15:00Z")
        self.assertEqual(parsed["actor"], "KingVacua")
        self.assertEqual(parsed["findings_by_level"], {"high": 1, "medium": 2, "low": 3})
        self.assertEqual(parsed["hash"], record["hash"])
        self.assertEqual(parsed["prev_hash"], protections.GENESIS_HASH)

    def test_append_is_chained_and_rewriting_a_line_is_noticed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "audit.jsonl")
            first = protections.append_audit_event(
                path, self.event("first"), moment="2026-07-01T12:00:00Z"
            )
            second = protections.append_audit_event(
                path, self.event("second"), moment="2026-07-01T12:05:00Z"
            )
            self.assertEqual(second["prev_hash"], first["hash"])
            self.assertEqual(protections.verify_audit_trail(path), 2)
            with open(path, encoding="utf-8") as handle:
                lines = handle.readlines()
            self.assertEqual(lines[0], json.dumps(first, ensure_ascii=False) + "\n")
            rewritten = json.loads(lines[0])
            rewritten["findings_by_level"]["high"] = 0
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(rewritten, ensure_ascii=False) + "\n")
                handle.write(lines[1])
            with self.assertRaises(protections.AuditTrailError):
                protections.verify_audit_trail(path)
            with self.assertRaises(protections.AuditTrailError):
                protections.append_audit_event(path, self.event("third"), moment="2026-07-01T12:10:00Z")

    def test_full_room_run_writes_watermarks_audit_and_sent_records(self):
        with tempfile.TemporaryDirectory() as checkout:
            with open(os.path.join(checkout, "package.json"), "w", encoding="utf-8") as handle:
                handle.write('{"name": "demo"}\n')
            with tempfile.TemporaryDirectory() as folder:
                allowlist = os.path.join(folder, "allowlist.json")
                with open(allowlist, "w", encoding="utf-8") as handle:
                    json.dump({"repositories": ["acme/widgets"]}, handle)
                out_dir = os.path.join(folder, "reports")
                environment = {
                    "GITHUB_ACTOR": "jermont-test",
                    "GITHUB_RUN_ID": "run-777",
                }
                with mock.patch.dict(os.environ, environment, clear=False):
                    with mock.patch.object(sandbox, "clone_pinned", return_value=checkout):
                        _, customer_path, private_path = sandbox.run_sandbox(
                            REPO,
                            COMMIT,
                            out_dir,
                            wall_seconds=60,
                            step_seconds=10,
                            date="2026-12-31",
                            allowlist_path=allowlist,
                            visibility_lookup=lambda name: "public",
                        )
                with open(customer_path, encoding="utf-8") as handle:
                    customer = handle.read()
                with open(private_path, encoding="utf-8") as handle:
                    private = json.load(handle)
                audit_path = os.path.join(out_dir, "audit.jsonl")
                self.assertEqual(protections.verify_audit_trail(audit_path), 1)
                with open(audit_path, encoding="utf-8") as handle:
                    record = json.loads(handle.read())
                self.assertEqual(protections.verify_customer_watermark(customer)["run_id"], "run-777")
                self.assertEqual(protections.verify_private_watermark(private)["run_id"], "run-777")
                self.assertEqual(record["actor"], "jermont-test")
                self.assertEqual(record["repository"], REPO)
                self.assertEqual(record["commit"], COMMIT)
                self.assertEqual(set(record["findings_by_level"]), {"high", "medium", "low"})
                self.assertEqual([item["path"] for item in record["sent"]], ["customer.md", "private.json"])
                self.assertTrue(all(item["sha256"] for item in record["sent"]))
                self.assertIn("inventory", [step["name"] for step in record["room"]["steps"]])
                self.assertEqual(record["audit_file"], "audit.jsonl")
                self.assertEqual(set(record["findings_by_level"]), {"high", "medium", "low"})
                self.assertNotIn("title", json.dumps(record))
                self.assertNotIn("detail", json.dumps(record))
                self.assertNotIn("evil.example", json.dumps(record))


if __name__ == "__main__":
    unittest.main()
