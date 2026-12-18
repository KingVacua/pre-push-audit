#!/usr/bin/env python3
"""Tests for scripts/add_customer_from_request.py and scripts/first_report.py."""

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

import add_customer_from_request as onboarding  # noqa: E402
import customer_scan  # noqa: E402
import first_report  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
REPO = "acme/widgets"

CLEAN = """# Purpose: Run the checks.
# State: live
name: ci
on:
  push:
  workflow_dispatch:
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

THREE_FINDINGS = """# State: live
name: ci
on:
  push:
  schedule:
    - cron: '9-54/15 * * * *'
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v4
      - run: echo ok
"""


class FakeClient:
    """A fake trial client that returns canned workflow files or raises."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        value = self.responses.get(repository, ([], []))
        if isinstance(value, BaseException):
            raise value
        return value


class CustomerOnboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.customers = os.path.join(self.tmp.name, "customers")
        os.makedirs(self.customers)

    def write_request(self, data):
        path = os.path.join(self.tmp.name, "request.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return path

    def run_add(self, *args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = onboarding.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def run_first_report(self, folder, client):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = first_report.main([folder, "--date", "2026-12-16"], client=client)
        return code, out.getvalue(), err.getvalue()

    def customer_folders(self):
        return sorted(
            name
            for name in os.listdir(self.customers)
            if os.path.isdir(os.path.join(self.customers, name))
        )

    def test_clean_repo_gives_a_report_with_zero_findings(self):
        request = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "https://github.com/acme/clean",
                "note": "Please check this.",
            }
        )
        code, out, err = self.run_add("--request", request, "--customers-dir", self.customers, "--date", "2026-12-16")
        self.assertEqual(code, 0, err)
        self.assertIn("State: waiting for a first report", out)
        folder = os.path.join(self.customers, "acme-clean")
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "waiting for a first report")
        with open(os.path.join(folder, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("- Repository: https://github.com/acme/clean", readme)
        self.assertIn("- Price: $19.77 per month", readme)

        client = FakeClient({"acme/clean": ([{"path": ".github/workflows/ci.yml", "text": CLEAN}], [])})
        code, out, err = self.run_first_report(folder, client)
        self.assertEqual(code, 0, err)
        report_path = os.path.join(folder, "FIRST-REPORT.md")
        with open(report_path, encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("## What was checked", report)
        self.assertIn("- High: 0", report)
        self.assertIn("- Medium: 0", report)
        self.assertIn("- Low: 0", report)
        self.assertIn("- Total: 0", report)
        self.assertIn("No findings were found.", report)
        self.assertIn("Each month you get a new workflow report", report)
        self.assertIn("$19.77 per month", report)
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "ready to send")
        self.assertEqual(client.calls, ["acme/clean"])

    def test_three_findings_lists_the_worst_three(self):
        path = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "https://github.com/acme/three",
                "note": "Please check this.",
            }
        )
        code, _out, err = self.run_add("--request", path, "--customers-dir", self.customers, "--date", "2026-12-16")
        self.assertEqual(code, 0, err)
        folder = os.path.join(self.customers, "acme-three")
        client = FakeClient({"acme/three": ([{"path": ".github/workflows/ci.yml", "text": THREE_FINDINGS}], [])})
        code, _out, err = self.run_first_report(folder, client)
        self.assertEqual(code, 0, err)
        with open(os.path.join(folder, "FIRST-REPORT.md"), encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("- High: 1", report)
        self.assertIn("- Medium: 1", report)
        self.assertIn("- Low: 1", report)
        self.assertIn("- High: Action is not pinned to a full commit ID — `.github/workflows/ci.yml`, line 15.", report)
        self.assertIn("- Medium: Schedule uses a range with a step — `.github/workflows/ci.yml`, line 6.", report)
        self.assertIn("- Low: Missing Purpose line — `.github/workflows/ci.yml`, line 1.", report)
        self.assertIn("Fix first: the High finding", report)
        self.assertIn("Why:", report)
        with open(os.path.join(folder, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("- Day 1 findings: 3 findings (1 High, 1 Medium, 1 Low)", readme)

    def test_unreadable_repo_needs_access_and_no_counts(self):
        path = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "acme/private",
                "note": "Please check this.",
            }
        )
        code, _out, err = self.run_add("--request", path, "--customers-dir", self.customers, "--date", "2026-12-16")
        self.assertEqual(code, 0, err)
        folder = os.path.join(self.customers, "acme-private")
        client = FakeClient({"acme/private": customer_scan.ScanError("GitHub returned HTTP 404")})
        code, out, err = self.run_first_report(folder, client)
        self.assertEqual(code, 0, err)
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "needs access")
        with open(os.path.join(folder, "FIRST-REPORT.md"), encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("Could not read acme/private: GitHub returned HTTP 404. State: needs access.", report)
        self.assertNotIn("## Counts by severity", report)
        self.assertNotIn("High:", report)
        self.assertNotIn("Medium:", report)
        self.assertNotIn("Low:", report)
        self.assertNotIn("## What was checked", report)
        self.assertIn("needs access", out)

    def test_duplicated_request_makes_one_folder(self):
        path = self.write_request(
            {
                "name": "Sam",
                "email": "sam@example.com",
                "repository": "https://github.com/acme/dup",
                "note": "Please check this.",
            }
        )
        for _ in range(2):
            code, _out, err = self.run_add("--request", path, "--customers-dir", self.customers, "--date", "2026-12-16")
            self.assertEqual(code, 0, err)
        self.assertEqual(self.customer_folders(), ["acme-dup"])
        folder = os.path.join(self.customers, "acme-dup")
        client = FakeClient({"acme/dup": ([{"path": ".github/workflows/ci.yml", "text": CLEAN}], [])})
        code, _out, err = self.run_first_report(folder, client)
        self.assertEqual(code, 0, err)
        code, _out, err = self.run_add("--request", path, "--customers-dir", self.customers, "--date", "2026-12-17")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.customer_folders(), ["acme-dup"])
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "ready to send")

    def test_trailing_slash_and_git_clean_the_same_way(self):
        values = [
            "https://github.com/acme/widgets/",
            "https://github.com/acme/widgets.git",
            "acme/widgets/",
            "acme/widgets.git",
            "github.com/acme/widgets.git",
            "http://www.github.com/acme/widgets/",
        ]
        for value in values:
            self.assertEqual(onboarding.clean_repository_address(value), "acme/widgets", value)

        first = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "https://github.com/acme/widgets/",
                "note": "Please check this.",
            }
        )
        second = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "https://github.com/acme/widgets.git",
                "note": "Please check this.",
            }
        )
        for path in (first, second):
            code, _out, err = self.run_add("--request", path, "--customers-dir", self.customers, "--date", "2026-12-16")
            self.assertEqual(code, 0, err)
        self.assertEqual(self.customer_folders(), ["acme-widgets"])
        with open(os.path.join(self.customers, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(len(index["customers"]), 1)
        self.assertEqual(index["customers"][0]["repository"], "acme/widgets")
        self.assertEqual(index["customers"][0]["state"], "waiting for a first report")

    def test_corrupt_index_of_wrong_type_is_rebuilt(self):
        with open(os.path.join(self.customers, "index.json"), "w", encoding="utf-8") as handle:
            handle.write("[]\n")
        path = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "acme/widgets",
                "note": "Please check this.",
            }
        )
        code, out, err = self.run_add(
            "--request", path, "--customers-dir", self.customers, "--date", "2026-12-16"
        )
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.customers, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(
            [item["folder"] for item in index["customers"]], ["acme-widgets"]
        )

    def test_compact_date_is_written_in_full(self):
        path = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "acme/widgets",
                "note": "Please check this.",
            }
        )
        code, out, err = self.run_add(
            "--request", path, "--customers-dir", self.customers, "--date", "20261201"
        )
        self.assertEqual(code, 0, err)
        with open(
            os.path.join(self.customers, "acme-widgets", "README.md"), encoding="utf-8"
        ) as handle:
            readme = handle.read()
        self.assertIn("- Start date: 2026-12-01", readme)

    def test_bad_request_refuses_without_creating_a_folder(self):
        path = self.write_request(
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "https://gitlab.com/acme/widgets",
                "note": "Please check this.",
            }
        )
        code, out, err = self.run_add("--request", path, "--customers-dir", self.customers)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("github.com", err)
        self.assertEqual(self.customer_folders(), [])


if __name__ == "__main__":
    unittest.main()
