#!/usr/bin/env python3
"""Run every workflow rule on one repository checkout.

P1 to P9 live in `check_workflows.py`, P11 to P19 in `hardening_rules.py`,
P20 in `collect_rules.py`, and P25 in `check_workflow_state.py`. This file runs
all four and prints one list.

Usage:
    python3 scripts/check_all.py <repo-checkout> [--repo-name owner/name] [--skip-p25]

Output: one line per finding, `repo/file.yml:line: P<n> what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself fails,
0 when clean.

When the check itself fails, it prints a `P1-P20` finding and the traceback to
stderr, because a run that fails must never look clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback

import check_workflow_state
import check_workflows
import collect_rules
import hardening_rules


def check_repo(root, repo_name, include_state=True):
    """Every finding in one checkout, from every rule set, in one sorted list."""
    findings = (
        check_workflows.check_repo(root, repo_name)
        + hardening_rules.check_repo(root, repo_name)
        + collect_rules.check_repo(root, repo_name)
    )
    if include_state:
        findings += check_workflow_state.check_findings(root, repo_name)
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
    args = parser.parse_args(argv)

    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print("not a directory: %s" % root, file=sys.stderr)
        return 2
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_repo(root, repo_name, include_state=not args.skip_p25)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
