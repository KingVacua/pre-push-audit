#!/usr/bin/env python3
"""Reject a workflow YAML reader change that brings back false customer findings (P124, K-207).

K-201: the customer trial turned valid workflow YAML into Medium findings.
The strict YAML reader in `scripts/workflow_text.py` rejected inline flow maps
with quoted values, multi-line flow collections, plain scalar continuations,
a plain scalar under an empty key, and a block scalar with an anchor.
`scripts/customer_scan.py` calls `check_workflow_state.check_findings`, which
uses the strict reader, and `_state_finding` fell back to the Medium finding
`Workflow state needs attention`. Only tests stopped a later change from
removing the valid-form support or the strict parse path.

This guard checks the customer YAML files when they exist:
- `scripts/workflow_text.py`: keep the flow map, flow list, scalar
  continuation and anchored block scalar support; keep quoted scalar and flow
  validation raising `WorkflowParseError`; keep plain scalar under an empty
  key in `_parse_map`;
- `scripts/check_workflow_state.py`: every `load_yaml` call must pass
  `strict=True`;
- `scripts/customer_scan.py`: `_state_findings` must call
  `check_workflow_state.check_findings`; `_state_finding` must keep the Medium
  fallback `Workflow state needs attention`.

A repository without these files is skipped.

Usage:
    python3 scripts/check_customer_yaml_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/path.py:line: P124 what is wrong and how to
fix it (K-207).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import sys

RULE = "P124"
CAUSE = "K-207"
WORKFLOW_TEXT_TARGET = "scripts/workflow_text.py"
STATE_TARGET = "scripts/check_workflow_state.py"
CUSTOMER_TARGET = "scripts/customer_scan.py"
FALLBACK_TITLE = "Workflow state needs attention"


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
        "clean run. Read the log and fix scripts/check_customer_yaml_guard.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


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


def _calls_dotted(func, dotted):
    wanted = dotted.split(".")
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        parts = []
        current = node.func
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
            if list(reversed(parts)) == wanted:
                return True
    return False


def _raises_parse_error(func):
    for node in ast.walk(func):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            if _call_name(node.exc) == "WorkflowParseError":
                return True
    return False


def _has_join_call(func):
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "join"
            and isinstance(node.func.value, ast.Constant)
            and isinstance(node.func.value.value, str)
            and " " in node.func.value.value
        ):
            return True
    return False


def _has_plain_child_name(func):
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and node.id == "plain_child":
            return True
    return False


def _anchored_block_regex_count(func):
    count = 0
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "&(" in node.value
            and "[|>]" in node.value
        ):
            count += 1
    return count


def _load_yaml_calls(func):
    calls = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and _call_name(node) == "load_yaml":
            calls.append(node)
    return calls


def _strict_true(call):
    for keyword in call.keywords:
        if keyword.arg == "strict" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is True
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        return call.args[1].value is True
    return False


def _has_medium_finding(func, severity, title):
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        if _call_name(node) != "_finding" or len(node.args) < 3:
            continue
        sev, text = node.args[1], node.args[2]
        if (
            isinstance(sev, ast.Constant)
            and sev.value == severity
            and isinstance(text, ast.Constant)
            and text.value == title
        ):
            return True
    return False


def scan_workflow_text(text):
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [
            (
                getattr(error, "lineno", 1) or 1,
                "cannot parse scripts/workflow_text.py; fix the syntax error",
            )
        ]
    found = []
    required = (
        "_validate_quoted",
        "_validate_flow",
        "_flow_balance",
        "_flow_tail",
        "_scalar_continuation",
        "_parse_flow_map",
        "_parse_map",
        "_scalar",
        "load_yaml",
    )
    functions = {}
    for name in required:
        func = _find_function(tree, name)
        functions[name] = func
        if func is None:
            found.append(
                (
                    1,
                    "does not define %s; keep the strict YAML reader support for valid workflow forms" % name,
                )
            )

    for name in ("_validate_quoted", "_validate_flow"):
        func = functions[name]
        if func is not None and not _raises_parse_error(func):
            found.append(
                (
                    func.lineno,
                    "%s must raise WorkflowParseError on invalid YAML so malformed workflows are still rejected" % name,
                )
            )

    scalar = functions["_scalar"]
    if scalar is not None:
        for name in ("_validate_quoted", "_validate_flow"):
            if not _calls(scalar, name):
                found.append(
                    (
                        scalar.lineno,
                        "_scalar must call %s so quoted and flow YAML are still validated" % name,
                    )
                )

    flow_map = functions["_parse_flow_map"]
    if flow_map is not None:
        for name in ("_split_mapping_pair", "_scalar"):
            if not _calls(flow_map, name):
                found.append(
                    (
                        flow_map.lineno,
                        "_parse_flow_map must call %s so inline flow maps with quoted values parse" % name,
                    )
                )

    loader = functions["load_yaml"]
    if loader is not None:
        for name, why in (
            ("_flow_tail", "multi-line flow collections parse"),
            ("_flow_balance", "multi-line flow collections are balanced"),
            ("_scalar_continuation", "plain scalar continuation lines parse"),
        ):
            if not _calls(loader, name):
                found.append(
                    (
                        loader.lineno,
                        "load_yaml must call %s so %s" % (name, why),
                    )
                )
        if _anchored_block_regex_count(loader) < 2:
            found.append(
                (
                    loader.lineno,
                    "load_yaml must keep both anchored block scalar regexes with an optional &anchor before | or >",
                )
            )

    parser = functions["_parse_map"]
    if parser is not None:
        if not _has_plain_child_name(parser) or not _has_join_call(parser):
            found.append(
                (
                    parser.lineno,
                    "must keep plain scalar under an empty key (plain_child and join) so `run:` scalar lines parse",
                )
            )
    return sorted(set(found))


def scan_state_check(text):
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [
            (
                getattr(error, "lineno", 1) or 1,
                "cannot parse scripts/check_workflow_state.py; fix the syntax error",
            )
        ]
    calls = _load_yaml_calls(tree)
    if not calls:
        return [
            (
                1,
                "does not call load_yaml with strict=True; the workflow state reader must stay strict",
            )
        ]
    found = []
    for call in calls:
        if not _strict_true(call):
            found.append(
                (
                    getattr(call, "lineno", 1),
                    "load_yaml must pass strict=True so invalid workflow YAML still fails and valid forms parse strictly",
                )
            )
    return sorted(set(found))


def scan_customer_scan(text):
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [
            (
                getattr(error, "lineno", 1) or 1,
                "cannot parse scripts/customer_scan.py; fix the syntax error",
            )
        ]
    found = []
    findings_func = _find_function(tree, "_state_findings")
    if findings_func is None:
        found.append(
            (
                1,
                "does not define _state_findings; keep the strict workflow state scan path",
            )
        )
    elif not _calls_dotted(findings_func, "check_workflow_state.check_findings"):
        found.append(
            (
                findings_func.lineno,
                "_state_findings must call check_workflow_state.check_findings so the strict YAML reader is used",
            )
        )

    state_func = _find_function(tree, "_state_finding")
    if state_func is None:
        found.append(
            (
                1,
                "does not define _state_finding; keep the Medium workflow state fallback",
            )
        )
    elif not _has_medium_finding(state_func, "medium", FALLBACK_TITLE):
        found.append(
            (
                state_func.lineno,
                'must keep the Medium fallback "%s" so an unknown state message cannot silently pass' % FALLBACK_TITLE,
            )
        )
    return sorted(set(found))


def check_findings(root, repo_name=""):
    findings = []
    checks = (
        (WORKFLOW_TEXT_TARGET, scan_workflow_text),
        (STATE_TARGET, scan_state_check),
        (CUSTOMER_TARGET, scan_customer_scan),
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
        description="Reject a customer YAML reader change that brings back false findings (P124, K-207)."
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
