#!/usr/bin/env python3
"""Reject a money script that copies the shared folder filter or EXAMPLE- rule (P121, K-204).

K-204: the billable-folder rule lives in `owner_dues.is_skipped_folder` and
`owner_dues.list_customers`, but only tests stopped a new script from making
its own `EXAMPLE-`, demo or own-repo skip check. A new money, report, ledger,
cancel, mail, status or onboarding script must call the shared helper instead
of copying its skip rule or hardcoding an `EXAMPLE-` check.

This guard reads every production Python file in a checkout and checks each
script that reads customer folders or writes a money, report, ledger, cancel,
mail, status or onboarding result. It fails when such a script:
- defines its own copy of the shared skip/filter helpers;
- hardcodes an `EXAMPLE-`, demo or KingVacua own-repo filter;
- does not call `owner_dues.is_skipped_folder`, `owner_dues.skipped_folders`,
  `owner_dues.list_customers` or `owner_dues.list_customers_for_month`.

The helper itself, tests, and the exact files in ALLOWED_FILES are skipped.
Every ALLOWED_FILES entry has a one-line reason beside it.

Usage:
    python3 scripts/check_money_filter_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/path.py:line: P121 what is wrong and how to
fix it (K-204).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import sys

RULE = "P121"
CAUSE = "K-204"

SHARED_HELPERS = frozenset(
    {
        "is_skipped_folder",
        "skipped_folders",
        "list_customers",
        "list_customers_for_month",
    }
)
HELPER_CALLS = SHARED_HELPERS | {"is_example_folder"}
BANNED_DEFS = frozenset(
    {
        "_is_skipped",
        "is_skipped_folder",
        "skipped_folders",
        "list_customers",
        "list_customers_for_month",
        "_candidate_folders",
        "_repository_owner",
        "_index_entries",
    }
)
CANDIDATE_MODULES = frozenset(
    {
        "owner_dues",
        "customer_status",
        "customer_cancel",
        "payment_ledger",
        "customers_watch",
        "customer_dispatch",
        "cancel_customer",
        "money_summary",
        "first_report",
        "record_payment",
        "new_customer_issue",
        "operations_check",
    }
)
CANDIDATE_NAMES = frozenset(
    {
        "customers_dir",
        "customer_dir",
        "default_customers_dir",
        "customer_folder",
        "customer_folders",
        "customers_root",
        "customer_root",
    }
)

# Exact allow list: scripts that must not be flagged, each with a one-line reason.
ALLOWED_FILES = {
    "scripts/owner_dues.py": "shared money filter helper itself",
    "scripts/check_money_filter_guard.py": "the rule script names the banned patterns and this allow list",
    "scripts/check_owner_dues_billing_guard.py": "the rule script reads owner_dues.py, add_customer_from_request.py and customers/index.json to enforce the demo and own-repo billing guard",
    "scripts/add_customer_from_request.py": "reads and refreshes the customer index to add a folder; sends no money, report, ledger, cancel or mail result",
    "scripts/rehearsal_safety.py": "validates throwaway rehearsal customer stores; never bills a real customer folder",
    "scripts/customer_rehearsal.py": "temporary onboarding rehearsal over throwaway folders; never bills a real customer folder",
    "scripts/cancel_rehearsal.py": "temporary cancellation rehearsal over throwaway folders; never bills a real customer folder",
    "scripts/month_rehearsal.py": "temporary monthly money rehearsal over throwaway folders; never bills a real customer folder",
    "scripts/lifecycle_rehearsal.py": "temporary lifecycle rehearsal over throwaway folders; never bills a real customer folder",
    "scripts/intake_rehearsal.py": "temporary intake rehearsal over throwaway folders; never bills a real customer folder",
    "scripts/customer_sandbox.py": "writes a sandbox proof folder for an explicit repository; does not select or bill customer folders",
    "app/customers.py": "vacua-site owner page reads customers/index.json for display; never reads folders or bills",
    "scripts/link_check.py": "vacua-site link checker probes the public /customers/index.json route; never reads folders or bills",
}

SKIP_PARTS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "clones",
    "fixtures",
    "build",
    "dist",
    "coverage",
    "htmlcov",
}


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
        "clean run. Read the log and fix scripts/check_money_filter_guard.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


def _iter_python_files(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in SKIP_PARTS and not name.startswith(".")
        )
        for name in sorted(files):
            if name.endswith(".py"):
                path = os.path.join(base, name)
                rel = os.path.relpath(path, root)
                yield rel, path


def _is_test_path(rel):
    parts = rel.replace(os.sep, "/").split("/")
    name = parts[-1]
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or "tests" in parts[:-1]
    )


def _read_text(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _dotted_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted_name(node.value)
        return "%s.%s" % (inner, node.attr) if inner else node.attr
    return ""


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


def _collect_aliases(tree):
    modules = {}
    functions = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "owner_dues" or alias.name.startswith("owner_dues."):
                    modules[alias.asname or alias.name.split(".", 1)[0]] = "owner_dues"
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").split(".", 1)[0]
            if module == "owner_dues":
                for alias in node.names:
                    if alias.name in HELPER_CALLS:
                        functions[alias.asname or alias.name] = alias.name
    return modules, functions


def _resolve_module(name, modules):
    parts = str(name or "").split(".")
    if parts and parts[0] in modules:
        return modules[parts[0]]
    return ""


def _looks_like_customer_name(name):
    low = str(name or "").lower()
    return (
        low in CANDIDATE_NAMES
        or "customers_dir" in low
        or low.endswith("customer_folder")
        or low.startswith("customer_folder")
    )


def _is_candidate(tree, docstrings):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in CANDIDATE_MODULES:
                    return True
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".", 1)[0] in CANDIDATE_MODULES:
                return True
        elif isinstance(node, ast.Name):
            if _looks_like_customer_name(node.id):
                return True
        elif isinstance(node, ast.Attribute):
            if _looks_like_customer_name(node.attr):
                return True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            norm = node.value.replace("\\", "/").lower()
            if norm.endswith("customers/index.json"):
                return True
    return False


def _example_token(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        up = node.value.strip().upper()
        return up.startswith("EXAMPLE-") or up == "EXAMPLE"
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = node.id if isinstance(node, ast.Name) else node.attr
        up = str(name or "").upper()
        return up.startswith("EXAMPLE") or "EXAMPLE_PREFIX" in up
    return False


def _own_repo_token(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        low = node.value.strip().lower()
        return low.startswith("kingvacua")
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = node.id if isinstance(node, ast.Name) else node.attr
        up = str(name or "").upper()
        return up in {"OWN_OWNER", "OWN_REPO_OWNER", "OWN_REPOSITORY_OWNER"}
    return False


def _string_has_example(value):
    for item in ast.walk(value):
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            if "EXAMPLE-" in item.value.upper():
                return True
    return False


def _string_has_kingvacua(value):
    for item in ast.walk(value):
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            if "kingvacua" in item.value.lower():
                return True
    return False


def _is_own_owner_constant(name):
    upper = str(name or "").upper()
    return (
        upper in {"OWN_OWNER", "OWN_REPO_OWNER", "OWN_REPOSITORY_OWNER"}
        or "OWN_OWNER" in upper
        or (upper.startswith("OWN_") and "OWNER" in upper)
        or ("KINGVACUA" in upper and "OWNER" in upper)
    )


def scan_source(rel, text):
    clean = rel.replace(os.sep, "/")
    if clean in ALLOWED_FILES or _is_test_path(clean):
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    docstrings = _docstring_ids(tree)
    if not _is_candidate(tree, docstrings):
        return []
    modules, functions = _collect_aliases(tree)
    found = []
    helper_called = False

    def add(node, message):
        found.append((getattr(node, "lineno", 1), message))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                base = _dotted_name(node.func.value)
                if attr in HELPER_CALLS and _resolve_module(base, modules) == "owner_dues":
                    if attr in SHARED_HELPERS:
                        helper_called = True
                if attr in ("startswith", "endswith"):
                    for arg in node.args:
                        if _example_token(arg):
                            add(
                                node,
                                "hardcodes an EXAMPLE- folder check; call owner_dues.is_skipped_folder or list_customers instead",
                            )
                            break
                    for arg in node.args:
                        if _own_repo_token(arg):
                            add(
                                node,
                                "hardcodes an own-repository filter; call owner_dues.is_skipped_folder or list_customers instead",
                            )
                            break
                if attr in ("compile", "search", "match", "fullmatch", "findall"):
                    for arg in node.args:
                        if (
                            isinstance(arg, ast.Constant)
                            and isinstance(arg.value, str)
                            and "EXAMPLE-" in arg.value.upper()
                        ):
                            add(
                                node,
                                "hardcodes an EXAMPLE- pattern; call owner_dues.is_skipped_folder or list_customers instead",
                            )
                            break
                if attr == "get" and node.args:
                    first = node.args[0]
                    if (
                        isinstance(first, ast.Constant)
                        and isinstance(first.value, str)
                        and first.value.lower() == "demo"
                    ):
                        add(
                            node,
                            "reads the demo marker itself; call owner_dues.skipped_folders or list_customers instead",
                        )
                if attr == "is_example_folder":
                    if _resolve_module(base, modules) != "owner_dues":
                        add(
                            node,
                            "calls is_example_folder directly; call owner_dues.is_skipped_folder or list_customers instead",
                        )
            elif isinstance(node.func, ast.Name):
                name = node.func.id
                if functions.get(name) in HELPER_CALLS:
                    if functions[name] in SHARED_HELPERS:
                        helper_called = True
                if name == "is_example_folder" and functions.get(name) != "is_example_folder":
                    add(
                        node,
                        "calls is_example_folder directly; call owner_dues.is_skipped_folder or list_customers instead",
                    )
        elif isinstance(node, ast.Compare):
            for part in [node.left] + list(node.comparators):
                for sub in ast.walk(part):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        up = sub.value.strip().upper()
                        low = sub.value.strip().lower()
                        if up.startswith("EXAMPLE-") or up == "EXAMPLE":
                            add(
                                node,
                                "hardcodes an EXAMPLE- comparison; call owner_dues.is_skipped_folder or list_customers instead",
                            )
                        elif low == "demo":
                            add(
                                node,
                                "compares against the demo marker itself; call owner_dues.skipped_folders or list_customers instead",
                            )
                        elif low in ("kingvacua", "kingvacua/"):
                            add(
                                node,
                                "compares against the own repository owner itself; call owner_dues.is_skipped_folder or list_customers instead",
                            )
                    elif isinstance(sub, (ast.Name, ast.Attribute)) and _example_token(sub):
                        add(
                            node,
                            "hardcodes an EXAMPLE- comparison; call owner_dues.is_skipped_folder or list_customers instead",
                        )
        elif isinstance(node, ast.Subscript):
            if (
                isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
                and node.slice.value.lower() == "demo"
            ):
                add(
                    node,
                    "reads the demo marker itself; call owner_dues.skipped_folders or list_customers instead",
                )
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                name = _dotted_name(target)
                upper = name.upper()
                if "EXAMPLE" in upper and _string_has_example(node.value):
                    add(
                        node,
                        "defines its own EXAMPLE- constant; call owner_dues.is_skipped_folder or list_customers instead",
                    )
                if _is_own_owner_constant(name) and _string_has_kingvacua(node.value):
                    add(
                        node,
                        "defines its own KingVacua owner filter; call owner_dues.is_skipped_folder or list_customers instead",
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in BANNED_DEFS:
                add(
                    node,
                    "defines its own copy of %s; call the owner_dues shared helper instead"
                    % node.name,
                )

    if not helper_called:
        found.append(
            (
                1,
                "does not call owner_dues shared money filter helper (is_skipped_folder, skipped_folders, list_customers or list_customers_for_month)",
            )
        )
    unique = {}
    for line, message in found:
        unique[(int(line), message)] = (int(line), message)
    return sorted(unique.values())


def check_findings(root, repo_name=""):
    findings = []
    for rel, path in _iter_python_files(root):
        clean = rel.replace(os.sep, "/")
        if clean in ALLOWED_FILES or _is_test_path(clean):
            continue
        text = _read_text(path)
        for line, message in scan_source(clean, text):
            findings.append(finding_tuple(clean, line, message, repo_name))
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
        description="Reject a money script that copies the shared folder filter or EXAMPLE- rule (P121, K-204)."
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
