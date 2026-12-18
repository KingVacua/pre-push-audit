#!/usr/bin/env python3
"""Tests for .github/workflows/customer-intake.yml and the onboarding gate."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_workflows  # noqa: E402
import first_report  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
REPO = "acme/widgets"
CLEAN = """# Purpose: Run the checks.
# State: live
name: ci
on:
  push:
    branches: [main]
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

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "customer-intake.yml")
MANUAL_WORKFLOW = os.path.join(ROOT, ".github", "workflows", "customer-onboard.yml")
MANUAL_WORKFLOW_SHA256 = (
    "628a1afcd745d568a32d321517f3361619ce12f15dddf106ce3479ab63ff5ffc"
)


class FakeClient:
    """Return canned workflow files for first_report."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        return self.responses.get(repository, ([], []))


class CustomerIntakeWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = self.tmp.name
        shutil.copytree(
            os.path.join(ROOT, "scripts"),
            os.path.join(self.workspace, "scripts"),
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        with open(WORKFLOW, encoding="utf-8") as handle:
            self.text = handle.read()
        self.doc = check_workflows.load_yaml(self.text)
        self.outputs = os.path.join(self.workspace, "github-output.txt")

    def step_run(self, name):
        for _job, _index, step, _path in check_workflows.steps_of(self.doc):
            if step.get("name") == name:
                return check_workflows.run_text(step)
        raise AssertionError("workflow step not found: %s" % name)

    def env(self, extra):
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
            "GITHUB_OUTPUT": self.outputs,
            "HOME": os.environ.get("HOME", ""),
        }
        env.update(extra)
        return env

    def run_shell(self, name, extra):
        return subprocess.run(
            ["bash", "-c", self.step_run(name)],
            cwd=self.workspace,
            env=self.env(extra),
            capture_output=True,
            text=True,
        )

    def write_dispatch_request(self, payload):
        return self.run_shell(
            "Write the service request file",
            {
                "EVENT_NAME": "repository_dispatch",
                "CLIENT_PAYLOAD": json.dumps(payload),
                "INPUT_NAME": "",
                "INPUT_EMAIL": "",
                "INPUT_REPOSITORY": "",
                "INPUT_NOTE": "",
                "INPUT_SITE_REFERENCE_ID": "",
            },
        )

    def run_add_step(self):
        return self.run_shell(
            "Add the customer folder",
            {"REQUEST_PATH": "request.json"},
        )

    def customer_folders(self):
        customers = os.path.join(self.workspace, "customers")
        if not os.path.isdir(customers):
            return []
        return sorted(
            name
            for name in os.listdir(customers)
            if os.path.isdir(os.path.join(customers, name))
        )

    def tree_snapshot(self):
        root = os.path.join(self.workspace, "customers")
        snapshot = {}
        for base, dirs, files in os.walk(root):
            dirs.sort()
            for name in sorted(files):
                path = os.path.join(base, name)
                rel = os.path.relpath(path, root)
                with open(path, "rb") as handle:
                    snapshot[rel] = handle.read()
        return snapshot

    def test_workflow_triggers_only_dispatch_events(self):
        events = self.doc.data.get("on")
        self.assertIsInstance(events, dict)
        self.assertEqual(set(events), {"repository_dispatch", "workflow_dispatch"})
        dispatch = events["repository_dispatch"]
        self.assertIsInstance(dispatch, dict)
        types = dispatch.get("types")
        if isinstance(types, str):
            types = [types]
        self.assertEqual(types, ["service-request"])
        inputs = events["workflow_dispatch"].get("inputs")
        self.assertEqual(
            set(inputs),
            {"name", "email", "repository", "note", "site_reference_id"},
        )
        for forbidden in ("push", "pull_request", "schedule"):
            self.assertNotIn(forbidden, events)
        self.assertEqual(self.doc.data.get("permissions"), "{}")
        job = self.doc.data["jobs"]["intake"]
        self.assertEqual(
            job.get("permissions"), {"contents": "write", "issues": "write"}
        )
        for marker in (
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            "persist-credentials: false",
            "scripts/add_customer_from_request.py",
            "--request",
            "--refuse-existing",
            "scripts/first_report.py",
            "scripts/new_customer_issue.py",
            "GITHUB_STEP_SUMMARY",
            "git push --quiet origin HEAD:main",
        ):
            self.assertIn(marker, self.text)
        lowered = self.text.lower()
        for forbidden in ("gh pr create", "sendmail", "smtplib", "stripe", "record_payment"):
            self.assertNotIn(forbidden, lowered)

    def test_workflow_dispatch_uses_the_same_request_fields(self):
        result = self.run_shell(
            "Write the service request file",
            {
                "EVENT_NAME": "workflow_dispatch",
                "CLIENT_PAYLOAD": "{}",
                "INPUT_NAME": "Sam Reader",
                "INPUT_EMAIL": "sam@example.com",
                "INPUT_REPOSITORY": "acme/widgets",
                "INPUT_NOTE": "Please check this.",
                "INPUT_SITE_REFERENCE_ID": "ref-123",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.workspace, "request.json"), encoding="utf-8") as handle:
            request = json.load(handle)
        self.assertEqual(
            request,
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "acme/widgets",
                "note": "Please check this.",
                "site_reference_id": "ref-123",
            },
        )

    def test_workflow_dispatch_and_dispatch_with_empty_optional_fields_pass_gate(self):
        cases = (
            (
                "workflow_dispatch",
                {
                    "EVENT_NAME": "workflow_dispatch",
                    "CLIENT_PAYLOAD": "{}",
                    "INPUT_NAME": "",
                    "INPUT_EMAIL": "sam@example.com",
                    "INPUT_REPOSITORY": "acme/widgets",
                    "INPUT_NOTE": "",
                    "INPUT_SITE_REFERENCE_ID": "",
                },
            ),
            (
                "repository_dispatch",
                {
                    "EVENT_NAME": "repository_dispatch",
                    "CLIENT_PAYLOAD": json.dumps(
                        {
                            "name": "",
                            "email": "sam@example.com",
                            "repository": "acme/widgets",
                            "note": "",
                        }
                    ),
                    "INPUT_NAME": "",
                    "INPUT_EMAIL": "",
                    "INPUT_REPOSITORY": "",
                    "INPUT_NOTE": "",
                    "INPUT_SITE_REFERENCE_ID": "",
                },
            ),
        )
        for label, extra in cases:
            with self.subTest(label=label):
                for name in ("customers", "request.json"):
                    path = os.path.join(self.workspace, name)
                    if os.path.isdir(path):
                        shutil.rmtree(path)
                    elif os.path.exists(path):
                        os.remove(path)
                written = self.run_shell("Write the service request file", extra)
                self.assertEqual(written.returncode, 0, written.stderr)
                with open(
                    os.path.join(self.workspace, "request.json"),
                    encoding="utf-8",
                ) as handle:
                    request = json.load(handle)
                self.assertEqual(request["email"], "sam@example.com")
                self.assertEqual(request["repository"], "acme/widgets")
                self.assertEqual(request.get("name", ""), "")
                self.assertEqual(request.get("note", ""), "")
                added = self.run_add_step()
                self.assertEqual(added.returncode, 0, added.stderr)
                self.assertIn("acme-widgets", added.stdout)
                self.assertEqual(self.customer_folders(), ["acme-widgets"])

    def test_good_dispatch_creates_folder_state_and_first_report(self):
        payload = {
            "name": "Sam Reader",
            "email": "sam@example.com",
            "repository": "acme/widgets",
            "note": "Please check this.",
            "site_reference_id": "ref-123",
        }
        result = self.write_dispatch_request(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.workspace, "request.json"), encoding="utf-8") as handle:
            request = json.load(handle)
        self.assertEqual(
            request,
            {
                "name": "Sam Reader",
                "email": "sam@example.com",
                "repository": "acme/widgets",
                "note": "Please check this.",
                "site_reference_id": "ref-123",
            },
        )
        result = self.run_add_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("acme/widgets", result.stdout)
        self.assertIn("acme-widgets", result.stdout)
        folder = os.path.join(self.workspace, "customers", "acme-widgets")
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "waiting for a first report")
        with open(os.path.join(folder, "README.md"), encoding="utf-8") as handle:
            self.assertIn("- Repository: https://github.com/acme/widgets", handle.read())
        self.assertEqual(self.customer_folders(), ["acme-widgets"])

        client = FakeClient(
            {"acme/widgets": ([{"path": ".github/workflows/ci.yml", "text": CLEAN}], [])}
        )
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = first_report.main([folder, "--date", "2026-12-17"], client=client)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(client.calls, ["acme/widgets"])
        with open(os.path.join(folder, "FIRST-REPORT.md"), encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("## What was checked", report)
        self.assertIn("- Total: 0", report)
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "ready to send")
        with open(os.path.join(self.workspace, "customers", "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(index["customers"][0]["state"], "ready to send")
        mail_bodies = []
        for base, _dirs, files in os.walk(folder):
            for name in files:
                if name.endswith("-mail.txt"):
                    mail_bodies.append(os.path.join(base, name))
        self.assertEqual(mail_bodies, [])

    def test_repeat_request_is_a_plain_noop(self):
        payload = {
            "name": "Sam Reader",
            "email": "sam@example.com",
            "repository": "acme/widgets",
            "note": "Please check this.",
        }
        self.assertEqual(self.write_dispatch_request(payload).returncode, 0)
        first = self.run_add_step()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(self.customer_folders(), ["acme-widgets"])
        before = self.tree_snapshot()
        if os.path.exists(self.outputs):
            os.remove(self.outputs)

        second = self.run_add_step()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Already onboarded:", second.stdout)
        self.assertIn("Nothing to do.", second.stdout)
        self.assertNotIn("Refused:", second.stdout + second.stderr)
        with open(self.outputs, encoding="utf-8") as handle:
            self.assertIn("skip=true", handle.read())
        self.assertEqual(self.tree_snapshot(), before)

    def test_refusals_fail_with_plain_line_and_leave_no_folder(self):
        cases = [
            (
                "bad repo address",
                {
                    "name": "Sam Reader",
                    "email": "sam@example.com",
                    "repository": "https://gitlab.com/acme/widgets",
                    "note": "Please check this.",
                },
                "Refused: repository address must point to github.com.",
            ),
            (
                "EXAMPLE- style folder",
                {
                    "name": "Example",
                    "email": "example@example.com",
                    "repository": "EXAMPLE-owner/EXAMPLE-repo",
                    "note": "Please check this.",
                },
                "Refused: customer folder EXAMPLE-owner-EXAMPLE-repo starts with EXAMPLE- and is reserved for the example customer.",
            ),
            (
                "missing field",
                {"name": "Sam", "email": "sam@example.com", "note": "Please check this."},
                "Refused: service request is missing required key: repository.",
            ),
            (
                "oversized note",
                {
                    "name": "Sam",
                    "email": "sam@example.com",
                    "repository": "acme/widgets",
                    "note": "x" * 2001,
                },
                "Refused: note is longer than 2000 characters.",
            ),
        ]
        for label, payload, expected in cases:
            with self.subTest(label=label):
                for name in ("customers", "request.json"):
                    path = os.path.join(self.workspace, name)
                    if os.path.isdir(path):
                        shutil.rmtree(path)
                    elif os.path.exists(path):
                        os.remove(path)
                written = self.write_dispatch_request(payload)
                if written.returncode != 0:
                    result = written
                else:
                    result = self.run_add_step()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(expected, result.stderr)
                self.assertIn(expected, result.stderr.strip().splitlines())
                self.assertEqual(self.customer_folders(), [])
                self.assertFalse(os.path.exists(os.path.join(self.workspace, "customers", "acme-widgets")))
                self.assertFalse(
                    os.path.exists(
                        os.path.join(
                            self.workspace,
                            "customers",
                            "EXAMPLE-owner-EXAMPLE-repo",
                        )
                    )
                )

    def test_drift_payload_is_refused_with_plain_line_and_no_folder(self):
        base = {
            "name": "Sam Reader",
            "email": "sam@example.com",
            "repository": "acme/widgets",
            "note": "Please check this.",
            "site_reference_id": "ref-123",
        }
        renamed = dict(base)
        renamed.pop("email")
        renamed["email_address"] = base["email"]
        extra = dict(base)
        extra["phone"] = "555-0100"
        missing = dict(base)
        missing.pop("repository")
        cases = (
            ("renamed key", renamed, ("email", "email_address")),
            ("extra key", extra, ("phone",)),
            ("missing key", missing, ("repository",)),
        )
        for label, payload, keys in cases:
            with self.subTest(label=label):
                for name in ("customers", "request.json"):
                    path = os.path.join(self.workspace, name)
                    if os.path.isdir(path):
                        shutil.rmtree(path)
                    elif os.path.exists(path):
                        os.remove(path)
                written = self.write_dispatch_request(payload)
                self.assertNotEqual(written.returncode, 0, written.stdout)
                line = written.stderr.strip()
                self.assertEqual(len(line.splitlines()), 1, line)
                self.assertTrue(line.startswith("Refused: "), line)
                for key in keys:
                    self.assertIn(key, line)
                self.assertEqual(self.customer_folders(), [])
                self.assertFalse(
                    os.path.exists(
                        os.path.join(self.workspace, "customers", "acme-widgets")
                    )
                )

    def test_manual_customer_onboard_workflow_is_unchanged(self):
        with open(MANUAL_WORKFLOW, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(digest, MANUAL_WORKFLOW_SHA256)


if __name__ == "__main__":
    unittest.main()
