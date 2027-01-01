#!/usr/bin/env python3
"""Reject an owner_dues change that lets a closed month issue be duplicated (P122, K-205).

K-203: `owner_dues.find_existing_issue` once skipped issues with state closed,
and `list_issues` once listed only open issues, so a closed
`owner-dues:<month>` issue allowed a second dues issue for the same month.
Only tests stopped a later change from restoring that behavior.

This guard reads `scripts/owner_dues.py` when it exists and fails when:
- `MARKER` is missing or is not `owner-dues:%s`;
- `find_existing_issue` inspects an issue `state` or stops calling
  `body_has_marker`;
- `list_issues` does not request `"state": "all"`.

A repository without `scripts/owner_dues.py` is skipped.

Usage:
    python3 scripts/check_owner_dues_issue_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/path.py:line: P122 what is wrong and how to
fix it (K-205).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import sys

RULE = "P122"
CAUSE = "K-205"
TARGET = "scripts/owner_dues.py"
MARKER_VALUE = "owner-dues:%s"


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (
        label_of(rel, repo_name),
        int(line) if line else 1,
        RULE,
        "%s (%s)." % (text, CAUSE),
    )


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_owner_dues_issue_guard.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


def _docstring_ids(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def _find_function(tree, name):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def _check_marker(tree):
    for node in tree.body:
        targets = []
        value = None
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        if not any(isinstance(target, ast.Name) and target.id == "MARKER" for target in targets):
            continue
        if (
            isinstance(value, ast.Constant)
            and isinstance(value.value, str)
            and value.value == MARKER_VALUE
        ):
            return None
        return (
            getattr(node, "lineno", 1),
            'MARKER must stay "owner-dues:%%s" so any open or closed month issue blocks a second dues issue',
        )
    return (
        1,
        'does not define MARKER = "owner-dues:%s" so closed and open month issues match one marker',
    )


def _state_references(func, docstrings):
    hits = []
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == "state"
            and id(node) not in docstrings
        ):
            hits.append(node)
        elif isinstance(node, ast.Attribute) and node.attr == "state":
            hits.append(node)
    return hits


def _calls(func, name):
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == name:
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr == name:
            return True
    return False


def _state_dict_values(func, docstrings):
    rows = []
    for node in ast.walk(func):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if (
                isinstance(key, ast.Constant)
                and isinstance(key.value, str)
                and key.value == "state"
                and id(key) not in docstrings
            ):
                rows.append((key, value))
    return rows


def scan_source(rel, text):
    clean = rel.replace(os.sep, "/")
    if clean != TARGET:
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [(getattr(error, "lineno", 1) or 1, "cannot parse scripts/owner_dues.py; fix the syntax error")]
    docstrings = _docstring_ids(tree)
    found = []

    marker = _check_marker(tree)
    if marker:
        found.append(marker)

    finder = _find_function(tree, "find_existing_issue")
    if finder is None:
        found.append(
            (
                1,
                "does not define find_existing_issue; keep the open-or-closed month marker lookup",
            )
        )
    else:
        for node in _state_references(finder, docstrings):
            found.append(
                (
                    getattr(node, "lineno", finder.lineno),
                    "filters issues by state; treat open and closed owner-dues:<month> issues as existing",
                )
            )
        if not _calls(finder, "body_has_marker"):
            found.append(
                (
                    finder.lineno,
                    "does not call body_has_marker; keep the owner-dues:<month> marker check",
                )
            )

    lister = _find_function(tree, "list_issues")
    if lister is None:
        found.append(
            (
                1,
                'does not define list_issues; keep "state": "all" so closed month issues are fetched',
            )
        )
    else:
        rows = _state_dict_values(lister, docstrings)
        if not rows:
            found.append(
                (
                    lister.lineno,
                    'does not request state=all ("state": "all") in list_issues; closed month issues would be missed',
                )
            )
        for key, value in rows:
            if (
                isinstance(value, ast.Constant)
                and isinstance(value.value, str)
                and value.value == "all"
            ):
                continue
            shown = value.value if isinstance(value, ast.Constant) else "a dynamic value"
            found.append(
                (
                    getattr(key, "lineno", lister.lineno),
                    'list_issues requests state=%r; it must request state=all ("state": "all") so closed month issues block a second dues issue'
                    % (shown,),
                )
            )

    unique = {}
    for line, message in found:
        unique[(int(line), message)] = (int(line), message)
    return sorted(unique.values())


def check_findings(root, repo_name=""):
    target = os.path.join(root, *TARGET.split("/"))
    if not os.path.isfile(target):
        return []
    with open(target, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    findings = []
    for line, message in scan_source(TARGET, text):
        findings.append(finding_tuple(TARGET, line, message, repo_name))
    findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return findings


def check(root, repo_name=""):
    """Return a list of finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Reject an owner_dues change that lets a closed month issue be duplicated (P122, K-205)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print("Error: repository path is not a directory", file=sys.stderr)
        return 2
    try:
        findings = check_findings(root, args.repo_name)
    except Exception as error:  # noqa: BLE001 - fail loud, not clean
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
