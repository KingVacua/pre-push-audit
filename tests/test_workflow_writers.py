#!/usr/bin/env python3
"""Guard P29: scheduled writers to main or the status branch share one group and retry once."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from check_workflows import load_yaml, run_text, steps_of  # noqa: E402

GROUP = "status-writers-main"


def _events(triggers):
    if isinstance(triggers, dict):
        return set(triggers)
    if isinstance(triggers, list):
        return {item for item in triggers if isinstance(item, str)}
    if isinstance(triggers, str):
        return {triggers}
    return set()


def _group(node):
    if isinstance(node, dict):
        return str(node.get("group") or "").strip()
    return ""


def _targets(command):
    """The branches a push command can update."""
    targets = []
    if "HEAD:main" in command or "origin main" in command:
        targets.append("main")
    if "HEAD:status" in command or "origin status" in command:
        targets.append("status")
    return targets


def main_writer_findings(text, filename="workflow.yml"):
    """Findings for a workflow whose scheduled jobs push to main or status."""
    doc = load_yaml(text)
    if "schedule" not in _events(doc.data.get("on")):
        return []
    jobs = doc.data.get("jobs")
    if not isinstance(jobs, dict):
        return []
    top_group = _group(doc.data.get("concurrency"))
    findings = []
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_group = _group(job.get("concurrency")) or top_group
        steps = job.get("steps") or []
        pushes = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            command = run_text(step)
            if "git push" in command and _targets(command):
                pushes.append(command)
        if not pushes:
            continue
        branches = sorted({branch for command in pushes for branch in _targets(command)})
        label = ", ".join(branches)
        if job_group != GROUP:
            findings.append(
                "%s: job '%s' pushes to %s with concurrency group '%s', not '%s'."
                % (filename, job_name, label, job_group or "missing", GROUP)
            )
        if max(command.count("git push") for command in pushes) < 2:
            findings.append(
                "%s: job '%s' pushes to %s without a second try." % (filename, job_name, label)
            )
    return findings


def shipped_findings():
    folder = os.path.join(ROOT, ".github", "workflows")
    findings = []
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith((".yml", ".yaml")):
            continue
        with open(os.path.join(folder, filename), encoding="utf-8") as handle:
            findings.extend(main_writer_findings(handle.read(), filename))
    return findings


def shipped_status_findings():
    folder = os.path.join(ROOT, ".github", "workflows")
    findings = []
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith((".yml", ".yaml")):
            continue
        with open(os.path.join(folder, filename), encoding="utf-8") as handle:
            lines = handle.read()
        if "HEAD:status" not in lines:
            continue
        findings.extend(main_writer_findings(lines, filename))
    return findings


class WorkflowWritersTest(unittest.TestCase):
    def test_every_scheduled_main_writer_shares_group_and_retries(self):
        self.assertEqual(shipped_findings(), [])

    def test_wrong_concurrency_group_is_a_finding(self):
        text = """# Purpose: Write a report.
# State: live
name: sample
on:
  schedule:
    - cron: '1 2 3 * *'
permissions: {}
concurrency:
  group: sample-writer
  cancel-in-progress: false
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: |
          if git push --quiet origin HEAD:main; then
            echo first
          else
            if ! git push --quiet origin HEAD:main; then
              exit 1
            fi
          fi
"""
        findings = main_writer_findings(text, "sample.yml")
        self.assertTrue(any("sample-writer" in finding for finding in findings))

    def test_missing_retry_is_a_finding(self):
        text = """# Purpose: Write a report.
# State: live
name: sample
on:
  schedule:
    - cron: '1 2 3 * *'
permissions: {}
concurrency:
  group: status-writers-main
  cancel-in-progress: false
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: git push --quiet origin HEAD:main
"""
        findings = main_writer_findings(text, "sample.yml")
        self.assertTrue(any("without a second try" in finding for finding in findings))

    def test_every_status_branch_writer_shares_group_and_retries(self):
        self.assertEqual(shipped_status_findings(), [])

    def test_status_branch_writer_wrong_group_is_a_finding(self):
        text = """# Purpose: Write a status snapshot.
# State: live
name: sample
on:
  schedule:
    - cron: '1 2 3 * *'
permissions: {}
concurrency:
  group: sample-writer
  cancel-in-progress: false
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: |
          if git push --quiet origin HEAD:status; then
            echo first
          else
            if ! git push --quiet origin HEAD:status; then
              exit 1
            fi
          fi
"""
        findings = main_writer_findings(text, "sample.yml")
        self.assertTrue(any("status" in finding and "sample-writer" in finding for finding in findings))

    def test_status_branch_writer_without_retry_is_a_finding(self):
        text = """# Purpose: Write a status snapshot.
# State: live
name: sample
on:
  schedule:
    - cron: '1 2 3 * *'
permissions: {}
concurrency:
  group: status-writers-main
  cancel-in-progress: false
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: git push --quiet origin HEAD:status
"""
        findings = main_writer_findings(text, "sample.yml")
        self.assertTrue(any("status" in finding and "without a second try" in finding for finding in findings))

    def test_manual_only_writer_is_not_checked(self):
        text = """# Purpose: Write a report by hand.
# State: live
name: sample
on:
  workflow_dispatch:
permissions: {}
concurrency:
  group: sample-writer
  cancel-in-progress: false
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: git push --quiet origin HEAD:main
"""
        self.assertEqual(main_writer_findings(text, "sample.yml"), [])


class ReportWriterPullRequestTests(unittest.TestCase):
    """K-103: the three scheduled report writers never push to main or status."""

    WRITERS = (
        ("customers-watch.yml", "customers-watch"),
        ("ecosystem-report.yml", "ecosystem-report"),
        ("flake-ledger.yml", "flake-ledger"),
    )

    def test_report_writers_open_a_pull_request_and_merge_only_on_green(self):
        for filename, kind in self.WRITERS:
            path = os.path.join(ROOT, ".github", "workflows", filename)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("HEAD:main", text, filename)
            self.assertNotIn("HEAD:status", text, filename)
            self.assertIn('git push --quiet origin "HEAD:refs/heads/$branch"', text, filename)
            self.assertIn("gh pr create", text, filename)
            self.assertIn(
                "scripts/organizer_report_merge.py --kind %s" % kind, text, filename
            )
            self.assertEqual(main_writer_findings(text, filename), [])

    def test_pre_push_audit_cancels_only_pull_request_runs(self):
        path = os.path.join(ROOT, ".github", "workflows", "pre-push-audit.yml")
        with open(path, encoding="utf-8") as handle:
            doc = load_yaml(handle.read())
        block = doc.data.get("concurrency")
        self.assertIsInstance(block, dict)
        self.assertEqual(
            _group(block), "${{ github.workflow }}-${{ github.ref }}"
        )
        self.assertEqual(
            str(block.get("cancel-in-progress") or "").strip(),
            "${{ github.event_name == 'pull_request' }}",
        )


if __name__ == "__main__":
    unittest.main()
