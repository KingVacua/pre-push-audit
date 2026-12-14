#!/usr/bin/env python3
"""Catch a repo's copy of the pre-push hook that drifted from the canonical copy.

Usage:
    python3 scripts/check_hook_drift.py <repo-root> --canonical <path> [--repo-name owner/name]

The rule is P10. It compares hooks/pre-push-audit.sh with the canonical copy,
byte for byte, and reports the first line that differs. A repo without the hook
is skipped, so the rule reports drift only and never a missing hook.

When the canonical copy is missing, cannot be read or was not given, the check
reports a finding for that path. A wrong path must fail the run instead of
letting every repo pass.

Exit 1 when a copy differs or the canonical copy is unusable, 0 otherwise.
"""

import argparse
import os
import sys

HOOK = "hooks/pre-push-audit.sh"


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
        "P10 %s. Drift cannot be checked, so no repo was compared. "
        "Point --canonical at hooks/pre-push-audit.sh in KingVacua/pre-push-audit." % reason
    )
    return "%s:1: %s" % (label, message)


def check(root, canonical, repo_name=""):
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

    path = os.path.join(root, HOOK)
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "rb") as handle:
            mine = handle.read()
    except OSError:
        return []
    if mine == theirs:
        return []
    label = "%s/%s" % (repo_name, HOOK) if repo_name else HOOK
    message = (
        "P10 %s differs from the canonical copy (%d bytes here, %d bytes there). "
        "Copy %s from KingVacua/pre-push-audit over it, or re-run install.sh."
        % (HOOK, len(mine), len(theirs), HOOK)
    )
    return ["%s:%d: %s" % (label, first_different_line(mine, theirs), message)]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Catch a pre-push hook that drifted from the canonical copy.")
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument("--canonical", required=True, help="path to the canonical hooks/pre-push-audit.sh")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)

    findings = check(args.root, args.canonical, args.repo_name)
    for finding in findings:
        print(finding)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
