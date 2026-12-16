#!/usr/bin/env python3
"""Catch a repo's copy of the workflow checker that drifted from the canonical copy.

Usage:
    python3 scripts/check_checker_drift.py <repo-root> --canonical <path> [--repo-name owner/name] [--required]

The rule is P21. It compares scripts/check_workflows.py with the canonical copy,
byte for byte, and reports the first line that differs. A repo without the copy
is skipped, so the rule reports drift only. With --required, a missing copy is a
finding too, for a repo that must keep one copy, such as KingVacua/StepOne.

When the canonical copy is missing, cannot be read or was not given, the check
reports a finding for that path. A wrong path must fail the run instead of
letting every repo pass. When the check itself fails, it prints a finding too
and the traceback to stderr, because a run that fails must never look clean.

Exit 1 when a copy differs, a required copy is missing, the canonical copy is
unusable or the check itself fails, 0 otherwise.
"""

import argparse
import os
import sys
import traceback

CHECKER = "scripts/check_workflows.py"
SOURCE = "KingVacua/pre-push-audit"


def first_different_line(mine, theirs):
    """Return the 1-based number of the first line that differs."""
    mine_lines = mine.split(b"\n")
    theirs_lines = theirs.split(b"\n")
    line = 1
    for left, right in zip(mine_lines, theirs_lines):
        if left != right:
            break
        line += 1
    return min(line, len(mine_lines), len(theirs_lines))


def unusable(reason, path):
    """Return one finding that says the canonical copy cannot be used."""
    label = path or "canonical copy"
    message = (
        "P21 %s. Drift cannot be checked, so no repo was compared. "
        "Point --canonical at %s in %s." % (reason, CHECKER, SOURCE)
    )
    return "%s:1: %s" % (label, message)


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P21 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_checker_drift.py." % (type(error).__name__, error)
    )
    return "checker:1: %s" % message


def check(root, canonical, repo_name="", required=False):
    """Return a list of finding lines in the format the checker uses."""
    if not canonical:
        return [unusable("no canonical copy was given", None)]
    try:
        with open(canonical, "rb") as handle:
            theirs = handle.read()
    except FileNotFoundError:
        return [unusable("%s does not exist" % canonical, canonical)]
    except OSError as error:
        return [unusable("%s cannot be read (%s)" % (canonical, error.strerror or error), canonical)]

    path = os.path.join(root, CHECKER)
    label = "%s/%s" % (repo_name, CHECKER) if repo_name else CHECKER
    if not os.path.isfile(path):
        if not required:
            return []
        message = (
            "P21 %s is missing. This repo must keep a copy of the canonical checker. "
            "Copy %s from %s into it." % (CHECKER, CHECKER, SOURCE)
        )
        return ["%s:1: %s" % (label, message)]
    try:
        with open(path, "rb") as handle:
            mine = handle.read()
    except OSError as error:
        message = (
            "P21 %s cannot be read (%s). Drift cannot be checked, so this copy may differ "
            "from the canonical file." % (CHECKER, error.strerror or error)
        )
        return ["%s:1: %s" % (label, message)]
    if mine == theirs:
        if mine == theirs:
            return []
    message = (
        "P21 %s differs from the canonical copy (%d bytes here, %d bytes there). "
        "Copy %s from %s over it."
        % (CHECKER, len(mine), len(theirs), CHECKER, SOURCE)
    )
    return ["%s:%d: %s" % (label, first_different_line(mine, theirs), message)]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Catch a workflow checker copy that drifted from the canonical copy."
    )
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument("--canonical", required=True, help="path to the canonical %s" % CHECKER)
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/line")
    parser.add_argument(
        "--required",
        action="store_true",
        help="report a finding when the repo has no copy of the checker",
    )
    args = parser.parse_args(argv)

    try:
        findings = check(args.root, args.canonical, args.repo_name, args.required)
    except Exception as error:  # noxa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        findings = [failed(error)]
    for finding in findings:
        print(finding)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
