#!/usr/bin/env python3
"""Run every workflow rule on one repository checkout.

P1 to P9 live in `check_workflows.py`, P11 to P19 in `hardening_rules.py`,
P20 in `collect_rules.py`, P25 in `check_workflow_state.py`, P26 in
`check_schedule_freshness.py`, P27 in `knowledge_check.py` (when the
checkout has `plans/knowledge/ci-causes.md` and a P rule table), P28 in
`check_test_customers.py`, P36 in `check_workflow_commands.py`, P37 in
`check_workflow_permissions.py`, P38 in `check_workflow_arguments.py`,
P39 in `check_workflow_secrets.py`, P41 in `check_gate_tools.py`, P42 in
`check_doc_commands.py`, P43 in `check_workflow_yaml.py`, P44 in `check_workflow_shell.py`, P45 in `check_workflow_git.py`, P46 in
`check_self_check_guard.py`, P47 in `check_vacuainterval_registry.py`, P48 in
`check_privileged_writers.py`, P49 in `check_roles_bot.py`, P50 in
`check_playwright_runner.py`, P51 in `check_dependabot_manifest.py`, P52 in
`check_unittest_discover.py`, and P53 in `check_workflow_paths.py`. It
also runs scripts/intake_rehearsal.py offline with the pinned site fixture on
a checkout that carries the intake files, so a broken payload key fails the
run. This file runs all of them and prints one
list.

Usage:
    python3 scripts/check_all.py <repo-checkout> [--repo-name owner/name] [--skip-p25] [--skip-p26]

Output: one line per finding, `repo/file.yml:line: P<n> what is wrong and how to
fix it`, then a count. P26 also prints a plain line for each unknown schedule
when it is not a finding. Exit 1 when there are findings or the check itself
fails, 0 when clean.

When the check itself fails, it prints a `P1-P20` finding and the traceback to
stderr, because a run that fails must never look clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import traceback

import check_doc_commands
import check_privileged_writers
import check_self_check_guard
import check_gate_tools
import check_playwright_runner
import check_dependabot_manifest
import check_unittest_discover
import check_workflow_paths
import check_roles_bot
import check_schedule_freshness
import check_test_customers
import check_workflow_arguments
import check_workflow_commands
import check_workflow_git
import check_workflow_permissions
import check_workflow_secrets
import check_workflow_shell
import check_workflow_state
import check_workflow_yaml
import check_vacuainterval_registry
import check_workflows
import collect_rules
import hardening_rules

INTAKE_REHEARSAL_FILES = (
    "scripts/intake_rehearsal.py",
    "scripts/add_customer_from_request.py",
    "scripts/new_customer_issue.py",
    "config/site_payload.json",
    "tests/fixtures/site_payload/app_intake.py",
)
INTAKE_REHEARSAL_HINT = (
    "Run python3 scripts/intake_rehearsal.py "
    "--site-file tests/fixtures/site_payload/app_intake.py by hand."
)


def _last_nonempty_line(text):
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def check_intake_rehearsal(root, repo_name):
    """Run the intake rehearsal offline on a checkout that carries its files."""
    root = os.path.abspath(root)
    present = [
        rel for rel in INTAKE_REHEARSAL_FILES if os.path.exists(os.path.join(root, rel))
    ]
    if not present:
        return []
    missing = [rel for rel in INTAKE_REHEARSAL_FILES if rel not in present]
    if missing:
        return [
            (
                "scripts/intake_rehearsal.py",
                1,
                "P1-P20",
                "intake rehearsal cannot run: missing %s. Restore the file and rerun the checker."
                % ", ".join(missing),
            )
        ]
    script = os.path.join(root, "scripts", "intake_rehearsal.py")
    site_file = os.path.join(root, "tests", "fixtures", "site_payload", "app_intake.py")
    try:
        result = subprocess.run(
            [sys.executable, script, "--site-file", site_file],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except Exception as error:  # noqa: BLE001 - a check crash must become a finding
        return [
            (
                "scripts/intake_rehearsal.py",
                1,
                "P1-P20",
                "intake rehearsal could not run (%s). %s"
                % (type(error).__name__, INTAKE_REHEARSAL_HINT),
            )
        ]
    if result.returncode == 0:
        return []
    detail = (
        _last_nonempty_line(result.stderr)
        or _last_nonempty_line(result.stdout)
        or "exit code %s with no message" % result.returncode
    )
    detail = " ".join(detail.split())
    return [
        (
            "scripts/intake_rehearsal.py",
            1,
            "P1-P20",
            "intake rehearsal failed: %s %s" % (detail, INTAKE_REHEARSAL_HINT),
        )
    ]


def check_repo(
    root,
    repo_name,
    include_state=True,
    include_freshness=True,
    now=None,
    token=None,
    client=None,
    notices=None,
):
    """Every finding in one checkout, from every rule set, in one sorted list.

    P26 plain lines for unknown results that are not findings are appended to
    `notices` when a list is given.
    """
    findings = (
        check_workflows.check_repo(root, repo_name)
        + hardening_rules.check_repo(root, repo_name)
        + collect_rules.check_repo(root, repo_name)
        + check_test_customers.check_repo(root, repo_name)
        + check_workflow_commands.check_findings(root, repo_name)
        + check_workflow_arguments.check_findings(root, repo_name)
        + check_workflow_permissions.check_findings(root, repo_name)
        + check_workflow_secrets.check_findings(root, repo_name)
        + check_gate_tools.check_findings(root, repo_name)
        + check_doc_commands.check_findings(root, repo_name)
        + check_workflow_yaml.check_findings(root, repo_name)
        + check_workflow_shell.check_findings(root, repo_name)
        + check_workflow_git.check_findings(root, repo_name)
        + check_self_check_guard.check_findings(root, repo_name)
        + check_vacuainterval_registry.check_findings(root, repo_name)
        + check_privileged_writers.check_findings(root, repo_name)
        + check_roles_bot.check_findings(root, repo_name)
        + check_playwright_runner.check_findings(root, repo_name)
        + check_dependabot_manifest.check_findings(root, repo_name)
        + check_unittest_discover.check_findings(root, repo_name)
        + check_workflow_paths.check_findings(root, repo_name)
        + check_intake_rehearsal(root, repo_name)
    )
    if include_state:
        findings += check_workflow_state.check_findings(root, repo_name)
    if include_freshness:
        records = check_schedule_freshness.evaluate(
            root, repo_name, now=now, token=token, client=client
        )
        findings += [record["finding"] for record in records if record.get("finding")]
        if notices is not None:
            notices.extend(check_schedule_freshness.notice_lines(records))
    causes_path = os.path.join(root, "plans", "knowledge", "ci-causes.md")
    rules_path = os.path.join(root, "README.md")
    if os.path.isfile(causes_path) and os.path.isfile(rules_path):
        import knowledge_check

        with open(rules_path, encoding="utf-8") as handle:
            rules_text = handle.read()
        rows, malformed = knowledge_check._scan_rules(rules_text)
        if rows or malformed:
            findings += knowledge_check.check_repo(root, repo_name)
    unique, seen = [], set()
    for finding in findings:
        if finding in seen:
            continue
        seen.add(finding)
        unique.append(finding)
    unique.sort(key=lambda f: (f[0], f[1], f[2]))
    return unique


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P1-P20 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_all.py." % (type(error).__name__, error)
    )
    return "checker:1: %s" % message


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check GitHub workflows for CI mistakes.")
    parser.add_argument("repo", help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--skip-p25",
        action="store_true",
        help="skip P25 when the caller runs it in its own step",
    )
    parser.add_argument(
        "--skip-p26",
        action="store_true",
        help="skip P26 schedule freshness check",
    )
    args = parser.parse_args(argv)

    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print("not a directory: %s" % root, file=sys.stderr)
        return 2
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    notices = []
    try:
        findings = check_repo(
            root,
            repo_name,
            include_state=not args.skip_p25,
            include_freshness=not args.skip_p26,
            notices=notices,
        )
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    for notice in notices:
        print(notice)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
