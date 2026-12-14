#!/usr/bin/env python3
"""Run every workflow rule on one repository checkout.

P1 to P9 live in `check_workflows.py`, P11 to P19 in `hardening_rules.py`, and
P20 in `collect_rules.py`. This file runs all three and prints one list.

Usage:
    python3 scripts/check_all.py <repo-checkout> [--repo-name owner/name]

Output: one line per finding, `repo/file.yml:line: P<n> what is wrong and how to
fix it`, then a count. Exit 1 when there are findings, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import sys

import check_workflows
import collect_rules
import hardening_rules


def check_repo(root, repo_name):
    """Every finding in one checkout, from every rule set, in one sorted list."""
    findings = (
        check_workflows.check_repo(root, repo_name)
        + hardening_rules.check_repo(root, repo_name)
        + collect_rules.check_repo(root, repo_name)
    )
    unique, seen = [], set()
    for finding in findings:
        if finding in seen:
            continue
        seen.add(finding)
        unique.append(finding)
    unique.sort(key=lambda f: (f[0], f[1], f[2]))
    return unique


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check GitHub workflows for CI mistakes.")
    parser.add_argument("repo", help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)

    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print("not a directory: %s" % root, file=sys.stderr)
        return 2
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    findings = check_repo(root, repo_name)
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
