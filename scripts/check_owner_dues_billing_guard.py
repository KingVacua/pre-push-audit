#!/usr/bin/env python3
"""Reject an owner_dues change that could bill a demo or KingVacua own repo (P123, K-206).

K-202: owner_dues once billed the KingVacua demo repository because it derived
billable customers from folder names alone. The fix skips example, demo and
KingVacua own-repo folders, prints the skipped count on every dues issue body,
and keeps the demo marker when customers/index.json is refreshed. Only tests
stopped a later change from removing that protection.

This guard checks the money files when they exist:
- `scripts/owner_dues.py`: `OWN_OWNER` must resolve to KingVacua; `_is_skipped`
  must skip EXAMPLE- folders, folders marked `"demo": true`, and folders whose
  repository owner is KingVacua; `skipped_folders` and `list_customers` must
  use that check; `render_body` and `open_monthly_issue` must print
  `Skipped entries: %d (demo or own-repo, not billed).`;
- `scripts/add_customer_from_request.py`: `refresh_index` must keep
  `"demo": true` only when the previous index entry had it;
- `customers/index.json`: every KingVacua-owned entry must be marked
  `"demo": true`.

A repository without these files is skipped.

Usage:
    python3 scripts/check_owner_dues_billing_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/path.py:line: P123 what is wrong and how to
fix it (K-206).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import sys

RULE = "P123"
CAUSE = "K-206"
OWNER_TARGET = "scripts/owner_dues.py"
REFRESH_TARGET = "scripts/add_customer_from_request.py"
INDEX_TARGET = "customers/index.json"
SKIPPED_TEXT = "Skipped entries: %d (demo or own-repo, not billed)."
OWN_OWNER = "kingvacua"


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
        "clean run. Read the log and fix scripts/check_owner_dues_billing_guard.py (%s)."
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


def _call_name(node):
    if not isinstance(node, ast.Call):
        return ""
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _calls(func, name):
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and _call_name(node) == name:
            return True
    return False


def _contains_call(node, name):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and _call_name(sub) == name:
            return True
    return False


def _contains_name(node, name):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id == name:
            return True
    return False


def _resolve_string(node, env):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in env:
        return env[node.id]
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("casefold", "lower")
        and not node.args
    ):
        inner = _resolve_string(node.func.value, env)
        if inner is not None:
            return inner.casefold() if node.func.attr == "casefold" else inner.lower()
    return None


def _owner_constant(tree):
    env = {}
    lines = {}
    for node in tree.body:
        targets = []
        value = None
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            resolved = _resolve_string(value, env)
            if resolved is not None:
                env[target.id] = resolved
                lines[target.id] = getattr(node, "lineno", 1)
    value = env.get("OWN_OWNER")
    if value is not None and value.casefold() == OWN_OWNER:
        return None
    line = lines.get("OWN_OWNER") or lines.get("DEFAULT_OWNER") or 1
    return (
        line,
        'OWN_OWNER must resolve to "KingVacua" (kingvacua) so KingVacua own-repository folders are skipped',
    )


def _mentions_demo(node, docstrings):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            if id(sub) in docstrings:
                continue
            if sub.value.casefold() == "demo":
                return True
        elif isinstance(sub, ast.Call) and _call_name(sub) == "get" and sub.args:
            arg = sub.args[0]
            if (
                isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and arg.value.casefold() == "demo"
                and id(arg) not in docstrings
            ):
                return True
        elif isinstance(sub, ast.Subscript):
            sl = sub.slice
            if (
                isinstance(sl, ast.Constant)
                and isinstance(sl.value, str)
                and sl.value.casefold() == "demo"
                and id(sl) not in docstrings
            ):
                return True
    return False


def _requires_true(test, docstrings):
    if not _mentions_demo(test, docstrings):
        return False
    constants = []
    for sub in ast.walk(test):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, bool):
            if id(sub) not in docstrings:
                constants.append(sub.value)
    if True in constants:
        return True
    if False in constants:
        return False
    return isinstance(test, (ast.Call, ast.Subscript))


def _returns_true(body):
    for stmt in body:
        for sub in ast.walk(stmt):
            if (
                isinstance(sub, ast.Return)
                and isinstance(sub.value, ast.Constant)
                and sub.value.value is True
            ):
                return True
    return False


def _demo_if_check(func, docstrings):
    candidate = None
    for node in ast.walk(func):
        if not isinstance(node, ast.If):
            continue
        if not _mentions_demo(node.test, docstrings):
            continue
        if candidate is None:
            candidate = node
        if _requires_true(node.test, docstrings) and _returns_true(node.body):
            return None
    if candidate is not None:
        return (
            getattr(candidate, "lineno", func.lineno),
            'demo check is wrong; return True when entry.get("demo") is True so a demo folder is never billed',
        )
    return (
        func.lineno,
        'must skip folders marked "demo": true in customers/index.json',
    )


def _owner_compare(func):
    for node in ast.walk(func):
        if not isinstance(node, ast.Compare):
            continue
        if not any(isinstance(op, ast.Eq) for op in node.ops):
            continue
        sides = [node.left] + list(node.comparators)
        has_owner_call = any(_contains_call(side, "_repository_owner") for side in sides)
        has_owner_name = any(_contains_name(side, "OWN_OWNER") for side in sides)
        if has_owner_call and has_owner_name:
            return True
    return False


def _has_skipped_count(func, docstrings):
    for node in ast.walk(func):
        if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mod):
            continue
        left = node.left
        right = node.right
        if (
            isinstance(left, ast.Constant)
            and isinstance(left.value, str)
            and id(left) not in docstrings
            and SKIPPED_TEXT in left.value
            and isinstance(right, ast.Call)
            and _call_name(right) == "len"
        ):
            return True
    return False


def scan_owner_dues(text):
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [(getattr(error, "lineno", 1) or 1, "cannot parse scripts/owner_dues.py; fix the syntax error")]
    docstrings = _docstring_ids(tree)
    found = []

    owner_constant = _owner_constant(tree)
    if owner_constant:
        found.append(owner_constant)

    skipper = _find_function(tree, "_is_skipped")
    if skipper is None:
        found.append(
            (
                1,
                "does not define _is_skipped; keep example, demo and KingVacua own-repo skipping",
            )
        )
    else:
        if not _calls(skipper, "is_example_folder"):
            found.append(
                (
                    skipper.lineno,
                    "must call is_example_folder so EXAMPLE- folders are never billed",
                )
            )
        demo = _demo_if_check(skipper, docstrings)
        if demo:
            found.append(demo)
        if not _owner_compare(skipper):
            found.append(
                (
                    skipper.lineno,
                    "must compare _repository_owner(...) with OWN_OWNER so KingVacua own repositories are never billed",
                )
            )

    skipped = _find_function(tree, "skipped_folders")
    if skipped is None:
        found.append((1, "does not define skipped_folders; keep the shared skipped folder list"))
    elif not _calls(skipped, "_is_skipped"):
        found.append(
            (
                skipped.lineno,
                "must call _is_skipped so demo, example and own-repo folders are left out of billable customers",
            )
        )

    lister = _find_function(tree, "list_customers")
    if lister is None:
        found.append((1, "does not define list_customers; keep billable customers filtered"))
    else:
        if not _calls(lister, "skipped_folders"):
            found.append(
                (
                    lister.lineno,
                    "must call skipped_folders so demo and KingVacua own-repo folders are never billed",
                )
            )
        if not _calls(lister, "_candidate_folders"):
            found.append(
                (
                    lister.lineno,
                    "must call _candidate_folders so billable customers are still listed",
                )
            )

    renderer = _find_function(tree, "render_body")
    if renderer is None:
        found.append((1, "does not define render_body; keep the skipped count in the dues issue body"))
    else:
        if not _calls(renderer, "skipped_folders"):
            found.append(
                (
                    renderer.lineno,
                    "render_body must call skipped_folders so the skipped count is real",
                )
            )
        if not _has_skipped_count(renderer, docstrings):
            found.append(
                (
                    renderer.lineno,
                    'render_body must print the skipped count with "Skipped entries: %%d (demo or own-repo, not billed)." so a demo never looks like a paying customer',
                )
            )

    opener = _find_function(tree, "open_monthly_issue")
    if opener is None:
        found.append((1, "does not define open_monthly_issue; keep the no-customer skipped count"))
    else:
        if not _calls(opener, "skipped_folders"):
            found.append(
                (
                    opener.lineno,
                    "open_monthly_issue must call skipped_folders so the no-customer line names the skipped count",
                )
            )
        if not _has_skipped_count(opener, docstrings):
            found.append(
                (
                    opener.lineno,
                    'open_monthly_issue must print the skipped count with "Skipped entries: %%d (demo or own-repo, not billed)." when no customer folders bill',
                )
            )

    return sorted(set(found))


def _assigns_demo_true(body):
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Constant)
                        and isinstance(target.slice.value, str)
                        and target.slice.value.casefold() == "demo"
                        and isinstance(node.value, ast.Constant)
                        and node.value.value is True
                    ):
                        return True
            elif isinstance(node, ast.AnnAssign):
                target = node.target
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.slice, ast.Constant)
                    and isinstance(target.slice.value, str)
                    and target.slice.value.casefold() == "demo"
                    and isinstance(node.value, ast.Constant)
                    and node.value.value is True
                ):
                    return True
    return False


def scan_refresh_index(text):
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [(getattr(error, "lineno", 1) or 1, "cannot parse scripts/add_customer_from_request.py; fix the syntax error")]
    func = _find_function(tree, "refresh_index")
    if func is None:
        return [(1, "does not define refresh_index; keep the demo marker when refreshing customers/index.json")]
    docstrings = _docstring_ids(tree)
    candidate = None
    for node in ast.walk(func):
        if not isinstance(node, ast.If):
            continue
        if not _mentions_demo(node.test, docstrings):
            continue
        if candidate is None:
            candidate = node
        if _requires_true(node.test, docstrings) and _assigns_demo_true(node.body):
            return []
    if candidate is not None:
        return [
            (
                getattr(candidate, "lineno", func.lineno),
                'refresh_index must keep "demo": true only when the previous index entry had demo true',
            )
        ]
    return [
        (
            func.lineno,
            'refresh_index must preserve the "demo": true marker when it refreshes customers/index.json so a demo folder is never billed',
        )
    ]


def _index_entry_line(text, entry):
    folder = str(entry.get("folder") or "")
    repository = str(entry.get("repository") or "")
    lines = text.splitlines()
    for index, line in enumerate(lines, 1):
        if folder and '"folder"' in line and folder in line:
            return index
    for index, line in enumerate(lines, 1):
        if repository and '"repository"' in line and repository in line:
            return index
    return 1


def scan_index(text):
    try:
        data = json.loads(text)
    except ValueError as error:
        return [
            (
                getattr(error, "lineno", 1) or 1,
                "cannot parse customers/index.json; fix the JSON syntax so the demo marker can be checked",
            )
        ]
    if not isinstance(data, dict) or not isinstance(data.get("customers"), list):
        return [(1, "customers/index.json must be an object with a customers list")]
    found = []
    for entry in data["customers"]:
        if not isinstance(entry, dict):
            continue
        folder = str(entry.get("folder") or "").strip()
        repository = str(entry.get("repository") or "").strip()
        if "/" in repository:
            owner = repository.split("/", 1)[0].casefold()
        elif folder:
            owner = folder.split("-", 1)[0].casefold()
        else:
            owner = ""
        if owner == OWN_OWNER and entry.get("demo") is not True:
            found.append(
                (
                    _index_entry_line(text, entry),
                    'KingVacua index entry %s is not marked "demo": true; mark it demo so it is never billed'
                    % (folder or repository),
                )
            )
    return sorted(set(found))


def check_findings(root, repo_name=""):
    findings = []
    checks = (
        (OWNER_TARGET, scan_owner_dues),
        (REFRESH_TARGET, scan_refresh_index),
        (INDEX_TARGET, scan_index),
    )
    for rel, scan in checks:
        path = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        for line, message in scan(text):
            findings.append(finding_tuple(rel, line, message, repo_name))
    seen = set()
    unique = []
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return a list of finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Reject an owner_dues change that could bill a demo or KingVacua own repo (P123, K-206)."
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
