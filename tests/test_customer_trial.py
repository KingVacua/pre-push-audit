#!/usr/bin/env python3
"""Tests for scripts/customer_trial.py with a fake GitHub client."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_scan  # noqa: E402
import customer_trial  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"

CLEAN = """# Purpose: Test workflow.
# State: live
name: ci
on: [push]
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@%s  # v4.2.2
      - run: echo ok
""" % SHA

HIGH = CLEAN.replace("actions/checkout@%s  # v4.2.2" % SHA, "actions/checkout@v4")

MEDIUM = """# Purpose: Test workflow.
# State: live
name: ci
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@%s  # v4.2.2
      - run: echo ok
""" % SHA

LOW = CLEAN.replace("permissions: {}", "permissions:\n  contents: read")


class FakeClient:
    """A fake client that returns canned files or raises a canned error."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, repo):
        self.calls.append(repo)
        value = self.responses.get(repo, ([], []))
        if isinstance(value, BaseException):
            raise value
        return value


def entry(repo, findings=0, high=0, medium=0, low=0):
    return {
        "repository": repo,
        "findings": findings,
        "levels": {"high": high, "medium": medium, "low": low},
    }


class CustomerTrialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config_path = os.path.join(self.tmp.name, "customer-trial.json")

    def write_config(self, entries):
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump(
                {"schema_version": 1, "updated": "2026-12-16", "repositories": entries},
                handle,
                indent=2,
            )

    def run_main(self, client, *extra):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = customer_trial.main(
                ["--config", self.config_path, "--date", "2026-12-16"] + list(extra),
                client=client,
            )
        return code, out.getvalue(), err.getvalue()

    def files(self, text):
        return ([{"path": ".github/workflows/ci.yml", "text": text}], [])

    def test_no_change_passes(self):
        self.write_config([entry("acme/clean")])
        client = FakeClient({"acme/clean": self.files(CLEAN)})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn(
            "acme/clean: now 0 (high 0, medium 0, low 0); "
            "accepted 0 (high 0, medium 0, low 0); "
            "difference 0 (high 0, medium 0, low 0)",
            out,
        )
        self.assertIn("Low advice findings may move freely and do not fail the trial.", out)
        self.assertIn("Trial passed: no repository got worse.", out)

    def test_new_high_fails(self):
        self.write_config([entry("acme/clean")])
        client = FakeClient({"acme/clean": self.files(HIGH)})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn(
            "acme/clean: now 1 (high 1, medium 0, low 0); "
            "accepted 0 (high 0, medium 0, low 0); "
            "difference 1 (high 1, medium 0, low 0)",
            out,
        )
        self.assertIn("Trial failed: 1 repositories got worse.", out)

    def test_new_medium_fails(self):
        self.write_config([entry("acme/clean")])
        client = FakeClient({"acme/clean": self.files(MEDIUM)})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertIn(
            "acme/clean: now 1 (high 0, medium 1, low 0); "
            "accepted 0 (high 0, medium 0, low 0); "
            "difference 1 (high 0, medium 1, low 0)",
            out,
        )
        self.assertIn("Trial failed: 1 repositories got worse.", out)

    def test_new_low_advice_passes(self):
        self.write_config([entry("acme/clean")])
        client = FakeClient({"acme/clean": self.files(LOW)})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn(
            "acme/clean: now 1 (high 0, medium 0, low 1); "
            "accepted 0 (high 0, medium 0, low 0); "
            "difference 1 (high 0, medium 0, low 1)",
            out,
        )
        self.assertIn("Low advice findings may move freely and do not fail the trial.", out)
        self.assertIn("Trial passed: no repository got worse.", out)

    def test_unreadable_repository_is_skipped_with_one_line(self):
        self.write_config([entry("acme/broken")])
        client = FakeClient({"acme/broken": customer_scan.ScanError("GitHub returned HTTP 404")})
        code, out, err = self.run_main(client)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if line.startswith("acme/broken:")]
        self.assertEqual(len(lines), 1)
        self.assertIn("skipped", lines[0])
        self.assertIn("GitHub returned HTTP 404", lines[0])
        self.assertIn("Trial passed: no repository got worse.", out)

    def test_own_repo_config_accepts_no_high_or_medium_findings(self):
        path = os.path.join(ROOT, "config", "customer-trial-own.json")
        entries = customer_trial.load_config(path)
        self.assertEqual(len(entries), 18)
        for entry in entries:
            self.assertEqual(entry["levels"]["high"], 0, entry["repository"])
            self.assertEqual(entry["levels"]["medium"], 0, entry["repository"])

    def test_update_rewrites_baseline_and_reports_changed_count(self):
        self.write_config([entry("acme/clean")])
        client = FakeClient({"acme/clean": self.files(HIGH)})
        code, out, err = self.run_main(client, "--update")
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("Updated baseline: 1 repositories changed.", out)
        with open(self.config_path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["updated"], "2026-12-16")
        self.assertEqual(
            data["repositories"],
            [
                {
                    "repository": "acme/clean",
                    "findings": 1,
                    "levels": {"high": 1, "medium": 0, "low": 0},
                }
            ],
        )
        code, out, err = self.run_main(client, "--update")
        self.assertEqual(code, 0)
        self.assertIn("Updated baseline: 0 repositories changed.", out)


if __name__ == "__main__":
    unittest.main()
