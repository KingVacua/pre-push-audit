#!/usr/bin/env python3
"""Tests for scripts/customer_scan.py."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import customer_scan as scan  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
REPO = "acme/widgets"


def clean_workflow(name="ci.yml"):
    return """# Purpose: Run the checks.
# State: live
name: %s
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
        with:
          persist-credentials: false
      - run: echo ok
""" % (name.replace(".yml", ""), SHA)


def workflow_with(**parts):
    body = clean_workflow()
    if "action" in parts:
        body = body.replace("actions/checkout@" + SHA, parts["action"])
    if "permissions" in parts:
        body = body.replace("permissions: {}\n", parts["permissions"] + "\n")
    if "headers" in parts:
        body = body.replace("# Purpose: Run the checks.\n# State: live\n", parts["headers"])
    if "cron" in parts:
        body = body.replace("on:\n  push:\n  workflow_dispatch:\n", "on:\n  schedule:\n    - cron: '%s'\n  push:\n" % parts["cron"])
    return body


def report_for(files, unreadable=None):
    data = []
    if isinstance(files, dict):
        data = [{"path": path, "text": text} for path, text in files.items()]
    else:
        data = list(files)
    return scan.analyze_repository(REPO, data, unreadable, date="2026-12-16")


class CleanRepoTest(unittest.TestCase):
    def test_a_clean_repo_passes(self):
        result = report_for({".github/workflows/ci.yml": clean_workflow()})
        self.assertEqual(result["summary"]["files_read"], 1)
        self.assertEqual(result["summary"]["findings"], 0)
        self.assertEqual(result["summary"]["worst_level"], "none")
        self.assertEqual(result["files"][0]["findings"], [])
        markdown = scan.render_markdown(result)
        self.assertIn("Passed: no problems found.", markdown)
        self.assertIn("Worst level: None.", markdown)
        self.assertIn("acme/widgets", markdown)
        self.assertIn("https://github.com/acme/widgets", markdown)
        self.assertIn("Date: 2026-12-16", markdown)

    def test_a_repo_with_no_workflow_files_passes_with_a_clear_line(self):
        result = report_for([])
        self.assertEqual(result["summary"]["files_read"], 0)
        self.assertEqual(result["summary"]["findings"], 0)
        self.assertIn("Passed: no workflow files were found.", scan.summary_line(result))

    def test_valid_yaml_flow_and_multiline_forms_do_not_create_medium_findings(self):
        text = (
            "# Purpose: Run the checks.\n"
            "# State: live\n"
            "name: ci\n"
            "on: [push]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  test:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    strategy:\n"
            "      matrix:\n"
            "        include:\n"
            "          - {python: '3.15'}\n"
            "        target: [\n"
            "          'main',\n"
            "        ]\n"
            "    steps:\n"
            f"      - uses: actions/checkout@{SHA}  # v4.2.2\n"
            "      - name: Check\n"
            "        if: always() && steps.test.outputs.code != '' &&\n"
            "          steps.test.outputs.code != '0'\n"
            "        run:\n"
            "          echo \"BUILD_DIR=$(realpath ${{ github.workspace }}/../build)\"\n"
            "      - name: Block\n"
            "        run: &runtime |\n"
            "          echo ok\n"
            "      - name: Alias\n"
            "        run: *runtime\n"
        )
        result = report_for({".github/workflows/ci.yml": text})
        self.assertEqual(result["summary"]["findings"], 0)
        self.assertEqual(result["summary"]["worst_level"], "none")


class RuleFindingTest(unittest.TestCase):
    def test_an_unpinned_action_is_a_high_finding_with_its_line(self):
        text = workflow_with(action="actions/checkout@v4")
        result = report_for({".github/workflows/ci.yml": text})
        self.assertEqual(result["summary"]["worst_level"], "high")
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "high")
        self.assertEqual(rows[0]["title"], "Action is not pinned to a full commit ID")
        expected_line = next(
            number for number, line in enumerate(text.splitlines(), 1)
            if "uses: actions/checkout@v4" in line
        )
        self.assertEqual(rows[0]["line"], expected_line)
        self.assertIn("What to do", scan.render_markdown(result))

    def test_a_workflow_level_write_is_a_high_finding(self):
        text = workflow_with(permissions="permissions:\n  contents: write")
        result = report_for({".github/workflows/ci.yml": text})
        self.assertEqual(result["summary"]["worst_level"], "high")
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "high")
        self.assertEqual(rows[0]["title"], "Write permission is granted at the workflow level")
        self.assertIn("contents: write", rows[0]["detail"])
        self.assertEqual(rows[0]["line"], text.splitlines().index("  contents: write") + 1)

    def test_a_workflow_level_write_in_one_line_form_is_a_high_finding(self):
        text = workflow_with(permissions="permissions: {contents: write}")
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "high")
        self.assertEqual(rows[0]["title"], "Write permission is granted at the workflow level")

    def test_a_non_empty_top_permission_block_is_a_low_advice_finding(self):
        text = workflow_with(permissions="permissions: {contents: read}")
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "low")
        self.assertEqual(rows[0]["title"], "Top permission block is not empty (advice)")
        self.assertIn("Advice only", rows[0]["detail"])

    def test_a_missing_header_is_a_low_finding(self):
        text = workflow_with(headers="# State: live\n")
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "low")
        self.assertEqual(rows[0]["title"], "Missing Purpose line")
        self.assertEqual(rows[0]["line"], 1)

    def test_a_range_step_cron_is_a_medium_finding(self):
        text = workflow_with(cron="9-54/15 * * * *")
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "medium")
        self.assertEqual(rows[0]["title"], "Schedule uses a range with a step")
        self.assertIn("9-54/15 * * * *", rows[0]["detail"])
        self.assertEqual(rows[0]["line"], text.splitlines().index("    - cron: '9-54/15 * * * *'") + 1)

    def test_a_range_step_cron_is_not_flagged_when_the_times_are_listed(self):
        text = workflow_with(cron="9,24,39,54 * * * *")
        result = report_for({".github/workflows/ci.yml": text})
        self.assertEqual(result["summary"]["findings"], 0)

    def test_an_unknown_state_is_a_medium_finding(self):
        text = workflow_with(headers="# Purpose: Run the checks.\n# State: dormant\n")
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "medium")
        self.assertEqual(rows[0]["title"], "Workflow state is unknown")
        self.assertIn("dormant", rows[0]["detail"])
        self.assertEqual(rows[0]["line"], text.splitlines().index("# State: dormant") + 1)

    def test_a_missing_state_header_is_a_low_finding(self):
        text = workflow_with(headers="# Purpose: Run the checks.\n")
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "low")
        self.assertEqual(rows[0]["title"], "Missing State line")

    def test_a_parked_workflow_is_a_medium_finding_even_with_a_reason(self):
        text = workflow_with(
            headers="# Purpose: Run the checks.\n# State: parked\n# Bring back: when needed again\n"
        )
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "medium")
        self.assertEqual(rows[0]["title"], "Workflow is parked")

    def test_a_manual_only_live_workflow_is_low_advice(self):
        text = clean_workflow().replace(
            "on:\n  push:\n  workflow_dispatch:\n", "on:\n  workflow_dispatch:\n"
        )
        result = report_for({".github/workflows/ci.yml": text})
        rows = result["files"][0]["findings"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["severity"], "low")
        self.assertEqual(
            rows[0]["title"], "Workflow is marked live but only starts by hand (advice)"
        )
        self.assertIn("Advice only", rows[0]["detail"])


FIXTURE_DIR = os.path.join(HERE, "fixtures", "customer_scan")
FIXTURE_EXPECTED = {
    "self_repository_action.yml": [],
    "self_repository_workflow.yml": [],
    "job_level_permissions.yml": [],
    "indentless_sequence.yml": [("low", "Top permission block is not empty (advice)")],
    "yaml_anchor_block.yml": [("low", "Top permission block is not empty (advice)")],
    "top_read_permissions.yml": [("low", "Top permission block is not empty (advice)")],
    "missing_permissions.yml": [("medium", "Permission block is missing")],
    "reusable_workflow_permissions.yml": [
        ("low", "Reusable workflow has no permission block (advice)")
    ],
    "manual_only_live.yml": [
        ("low", "Workflow is marked live but only starts by hand (advice)")
    ],
}


class TrialFixtureTest(unittest.TestCase):
    def test_fixture_files_match_expected_findings(self):
        for name, expected in FIXTURE_EXPECTED.items():
            with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as handle:
                text = handle.read()
            result = report_for({".github/workflows/" + name: text})
            rows = result["files"][0]["findings"]
            actual = [(row["severity"], row["title"]) for row in rows]
            self.assertEqual(actual, expected, name)


class UnreadableFileTest(unittest.TestCase):
    def test_an_unreadable_file_is_named_and_the_scan_continues(self):
        files = [
            {"path": ".github/workflows/ci.yml", "text": workflow_with(action="actions/checkout@v4")},
        ]
        unreadable = [{"path": ".github/workflows/broken.yml", "reason": "GitHub returned HTTP 500"}]
        result = report_for(files, unreadable)
        self.assertEqual(result["summary"]["files_read"], 1)
        self.assertEqual(result["summary"]["findings"], 1)
        self.assertEqual(result["summary"]["files_unreadable"], 1)
        self.assertEqual(result["unreadable_files"][0]["path"], ".github/workflows/broken.yml")
        markdown = scan.render_markdown(result)
        self.assertIn(".github/workflows/broken.yml", markdown)
        self.assertIn("Could not read 1 file.", scan.summary_line(result))

    def test_fetch_names_a_file_that_cannot_be_read_and_keeps_going(self):
        listing = [
            {
                "type": "file",
                "name": "ci.yml",
                "path": ".github/workflows/ci.yml",
            },
            {
                "type": "file",
                "name": "broken.yml",
                "path": ".github/workflows/broken.yml",
            },
        ]
        good_payload = {
            "encoding": "base64",
            "content": __import__("base64").b64encode(clean_workflow().encode("utf-8")).decode("ascii"),
        }

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return json.dumps(self.payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def opener(request, timeout=30):
            url = request.full_url
            if url.endswith("/contents/.github/workflows"):
                return Response(listing)
            if url.endswith("/contents/.github/workflows/ci.yml"):
                return Response(good_payload)
            if url.endswith("/contents/.github/workflows/broken.yml"):
                raise scan.urllib.error.HTTPError(url, 500, "Server Error", {}, None)
            raise AssertionError("unexpected URL: %s" % url)

        files, unreadable = scan.fetch_workflow_files(REPO, opener=opener)
        self.assertEqual([item["path"] for item in files], [".github/workflows/ci.yml"])
        self.assertEqual([item["path"] for item in unreadable], [".github/workflows/broken.yml"])
        self.assertIn("HTTP 500", unreadable[0]["reason"])

    def test_an_invalid_repository_name_is_rejected(self):
        with self.assertRaises(ValueError):
            scan.parse_repository("not-a-repo")
        with self.assertRaises(ValueError):
            scan.parse_repository("owner/repo/extra")


class ReportShapeTest(unittest.TestCase):
    def test_json_shape_matches_markdown_counts(self):
        files = {
            ".github/workflows/ci.yml": workflow_with(
                action="actions/checkout@v4",
                permissions="permissions:\n  contents: write",
                headers="# Purpose: Run the checks.\n# State: dormant\n",
                cron="9-54/15 * * * *",
            ),
            ".github/workflows/clean.yml": clean_workflow("clean.yml"),
        }
        result = report_for(files)
        markdown = scan.render_markdown(result)
        data = json.loads(scan.render_json(result))
        self.assertEqual(data["repository"], REPO)
        self.assertEqual(data["date"], "2026-12-16")
        self.assertEqual(data["summary"]["files_read"], 2)
        self.assertEqual(data["summary"]["files_unreadable"], 0)
        self.assertEqual(len(data["files"]), 2)
        self.assertEqual(data["summary"]["findings"], sum(len(item["findings"]) for item in data["files"]))
        self.assertEqual(data["summary"]["findings"], 4)
        self.assertEqual(data["summary"]["worst_level"], "high")
        self.assertIn("Read 2 workflow files. Found 4 findings. Worst level: High.", markdown)
        self.assertEqual(
            set(data.keys()),
            {"repository", "repository_url", "date", "summary", "checks", "files", "unreadable_files"},
        )
        for item in data["files"]:
            for row in item["findings"]:
                self.assertEqual(set(row.keys()), {"line", "severity", "title", "detail", "fix"})
                self.assertIn(row["severity"], {"high", "medium", "low"})
                self.assertGreaterEqual(row["line"], 1)
        for word in ("P2", "P11", "P24", "P25", "K-18", "pre-push-audit"):
            self.assertNotIn(word, markdown)
            self.assertNotIn(word, scan.render_json(result))

    def test_write_reports_creates_both_files(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        result = report_for({".github/workflows/ci.yml": clean_workflow()})
        md_path, json_path = scan.write_reports(result, tmp)
        self.assertTrue(os.path.isfile(md_path))
        self.assertTrue(os.path.isfile(json_path))
        self.assertEqual(os.path.basename(md_path), "acme-widgets.md")
        self.assertEqual(os.path.basename(json_path), "acme-widgets.json")
        with open(json_path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), result)
        with open(md_path, encoding="utf-8") as handle:
            self.assertIn("Read 1 workflow file. Found 0 findings.", handle.read())

    def test_main_prints_the_summary_and_exits_zero(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        out, err = io.StringIO(), io.StringIO()
        fake = report_for({".github/workflows/ci.yml": workflow_with(action="actions/checkout@v4")})
        with mock.patch.object(scan, "fetch_workflow_files", return_value=([{"path": ".github/workflows/ci.yml", "text": workflow_with(action="actions/checkout@v4")}], [])):
            with mock.patch.object(scan, "analyze_repository", return_value=fake):
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = scan.main([REPO, "--out-dir", tmp, "--date", "2026-12-16"])
        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        self.assertIn("Found 1 finding. Worst level: High.", out.getvalue())
        self.assertTrue(os.path.isfile(os.path.join(tmp, "acme-widgets.md")))
        self.assertTrue(os.path.isfile(os.path.join(tmp, "acme-widgets.json")))


if __name__ == "__main__":
    unittest.main()
