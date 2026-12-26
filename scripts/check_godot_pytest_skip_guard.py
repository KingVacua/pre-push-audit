#!/usr/bin/env python3
"""Reject a pre-push hook that does not skip pytest exit 5 as "no Python tests" (P113, K-121).

K-121: a repository with no collected Python tests made `pytest` exit 5, and the
pre-push hook treated that as a failing test run, blocking pushes even when every
other check passed. The prevention rule is to treat pytest exit 5 (no tests
collected) as "this repository has no Python tests": print one visible line, record
a SKIP row for the tests gate, and keep blocking on exit 1, 2, 4, missing pytest
and any failing Godot check.

This guard reads a target repository checkout by path and checks its
`hooks/pre-push-audit.sh`. It fails when:

- the hook has no pytest test-suite selection;
- the hook has no `unittest` fallback for a repository without pytest;
- the hook has no failure path with `record FAIL "tests" "$label exited $STEP_STATUS"`
  and `show_failures "$STEP_OUT" 20`;
- the hook has no pytest exit-5 skip with `[ "$label" = "pytest" ]` and
  `[ "$STEP_STATUS" -eq 5 ]`;
- that skip does not record a SKIP row for the tests gate;
- that skip does not print a visible line containing "no Python tests were found";
- that skip is not placed before `if step_ok` (i.e. before the pass/fail handling).

A repository without the hook is skipped, except the canonical repository, where
a missing hook fails loud. Missing, unreadable, or truncated hook files fail
loud. The guard never edits the target repository.

Usage:
    python3 scripts/check_godot_pytest_skip_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/hooks/pre-push-audit.sh:line: P113 what is
wrong and how to fix it (K-121).`, then a count. Exit 1 when there are findings
or the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import re
import sys

RULE = "P113"
CAUSE = "K-121"
CANONICAL_REPO = "KingVacua/pre-push-audit"
HOOK_REL = "hooks/pre-push-audit.sh"

PYTEST_SELECT_RE = re.compile(r"command\s+-v\s+pytest")
UNITTEST_FALLBACK_RE = re.compile(r"compgen\s+-G\s+\"tests/test_\*\.\.py\"|unittest\s+discover")
# looser fallback check
UNITTEST_FALLBACK_ALT = re.compile(r"unittest\s+discover")
SKIP_CONDITION_RE = re.compile(
    r'\[\s*"\$label"\s*=\s*"pytest"\s*\]\s*&&\s*\[\s*"\$STEP_STATUS"\s*-eq\s*5\s*\]'
)


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text, CAUSE))


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_godot_pytest_skip_guard.py (%s)."
        % (RULE, type(error).__name__, _short(error), CAUSE)
    )


def _short(error, limit=200):
    text = str(error)
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _applies(root, repo_name):
    if repo_name == CANONICAL_REPO:
        return True
    path = os.path.join(root, *HOOK_REL.split("/"))
    return os.path.isfile(path)


def _line_of(text, needle):
    for index, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return index
    return 1


def check_findings(root, repo_name=""):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not _applies(root, repo_name):
        return []
    findings = []
    rel = HOOK_REL
    path = os.path.join(root, *rel.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook is outside the checkout; its pytest exit-5 skip cannot "
                "be checked",
                repo_name,
            )
        )
        return findings
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook is missing; keep `hooks/pre-push-audit.sh` with the "
                "pytest exit-5 skip",
                repo_name,
            )
        )
        return findings
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeError) as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook cannot be read (%s); its pytest exit-5 skip cannot be "
                "checked" % _short(error, 120),
                repo_name,
            )
        )
        return findings

    lines = text.splitlines()

    # 1. pytest test-suite selection present
    if not PYTEST_SELECT_RE.search(text):
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook has no pytest test-suite selection; keep the pytest "
                "branch so exit 5 can be recognised",
                repo_name,
            )
        )

    # 2. unittest fallback for missing pytest
    if 'compgen -G "tests/test_*.py"' not in text:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook has no unittest fallback for a repository without "
                "pytest; keep the unittest discover fallback",
                repo_name,
            )
        )

    # 3. failure path present
    fail_line = _line_of(text, 'record FAIL "tests" "$label exited $STEP_STATUS"')
    if 'record FAIL "tests" "$label exited $STEP_STATUS"' not in text:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook has no failure path record FAIL tests label exited status; "
                "keep blocking on real test failures",
                repo_name,
            )
        )
    if 'show_failures "$STEP_OUT" 20' not in text:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook has no `show_failures \"$STEP_OUT\" 20` failure "
                "diagnostics; keep showing failing tests",
                repo_name,
            )
        )

    # 4. skip condition present
    skip_match = SKIP_CONDITION_RE.search(text)
    if not skip_match:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook has no pytest exit-5 skip with `[ \"$label\" = "
                "\"pytest\" ] && [ \"$STEP_STATUS\" -eq 5 ]`; add it so a repo with "
                "no Python tests is not blocked",
                repo_name,
            )
        )

    pass_tests_pos = text.find('record PASS "tests"')
    if pass_tests_pos != -1:
        step_ok_pos = text.rfind("if step_ok; then", 0, pass_tests_pos)
    else:
        step_ok_pos = text.find("if step_ok; then")
    skip_pos = text.find('[ "$label" = "pytest" ]')
    if skip_pos == -1:
        skip_pos = text.find("[ \"$label\" = \"pytest\" ]")
    if skip_match is not None:
        skip_pos = skip_match.start()

    # 5. SKIP tests row (must appear in the pytest exit-5 skip block)
    skip_record_pos = text.find('record SKIP "tests"', skip_pos) if skip_pos != -1 else -1
    if not (skip_pos != -1 and skip_record_pos != -1
            and (step_ok_pos == -1 or skip_record_pos < step_ok_pos)):
        findings.append(
            finding_tuple(
                rel,
                (text[:skip_pos].count("\n") + 1) if skip_pos != -1 else 1,
                "pre-push hook does not record a SKIP row for the tests gate on "
                "pytest exit 5; the skip must never be silent",
                repo_name,
            )
        )

    # 6. visible line
    if "no Python tests were found" not in text:
        findings.append(
            finding_tuple(
                rel,
                1,
                "pre-push hook prints no visible line saying no Python tests were "
                "found; the skip must never be silent",
                repo_name,
            )
        )

    # 7. ordering: skip before `if step_ok`
    if step_ok_pos != -1 and skip_pos != -1 and not (skip_pos < step_ok_pos):
        findings.append(
            finding_tuple(
                rel,
                _line_of(text, '[ "$label" = "pytest" ]') if skip_pos == -1 else
                (text[:skip_pos].count("\n") + 1),
                "pre-push hook places the pytest exit-5 skip after `if step_ok`; "
                "move it before the pass/fail handling so exit 5 is skipped",
                repo_name,
            )
        )

    # 8. skip must come before failure path (defensive)
    if fail_line and skip_match is not None:
        skip_line = text[: skip_match.start()].count("\n") + 1
        if not (skip_line < fail_line):
            findings.append(
                finding_tuple(
                    rel,
                    skip_line,
                    "pre-push hook evaluates the pytest exit-5 skip after the failure "
                    "path; move it before `record FAIL`",
                    repo_name,
                )
            )

    # dedupe
    unique, seen = [], set()
    for item in findings:
        key = (item[0], item[1], item[2], item[3])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    return ["%s:%d: %s %s" % item for item in check_findings(root, repo_name)]


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Check the pre-push hook skips pytest exit 5 as no Python tests (P113, K-121)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % _short(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
