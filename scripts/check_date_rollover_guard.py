#!/usr/bin/env python3
"""Reject a test that asserts a literal date generated from the clock (P120, K-200).

K-200: a test asserted the literal year `"2026-"` against a line written from
the current UTC date. The test passed every day of 2026 and failed on the
first run of 2027. A test must not hardcode a year, month or date string that
production code derives from the clock; it must derive the expected value from
the same clock rule or pin the clock with a fixed value.

This guard reads every Python test file in a checkout and every production
Python file that both calls the clock and formats a date. It fails when a test
that references such production code asserts a literal year or ISO date and
does not pin the clock, pass a fixed date argument, or state a reviewed
exception with `# P120 allowed: <reason>` on the assertion line or the line
before it. A marker with no reason fails too.

The guard also has `--clock-rollover`: it runs the affected keepalive test with
the clock frozen at `2027-12-31 23:59 UTC` and at `2028-01-01 00:01 UTC`, and
prints one line for each check that passed.

Usage:
    python3 scripts/check_date_rollover_guard.py <repo-root> [--repo-name owner/name] [--clock-rollover]

Output: one line per finding, `repo/path.py:line: P120 what is wrong and how to
fix it (K-200).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import datetime as dt
import io
import os
import re
import sys
import unittest
from unittest import mock

RULE = "P120"
CAUSE = "K-200"
MARKER_RE = re.compile(r"#\s*P120\s+allowed:\s*(.*)$")
DATE_TOKEN_RE = re.compile(r"\b(?:19|20|21)\d{2}(?:-\d{2}(?:-\d{2})?)?")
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

PIN_PATTERNS = (
    re.compile(
        r"\b(?:now|today|date|month|as_of|when|copy_date|frozen_now|fixed_now|"
        r"moment|clock)\s*="
    ),
    re.compile(r"[\"']--(?:date|today|month|now|as-of|copy-date)[\"']"),
    re.compile(
        r"\b(?:monkeypatch|freeze_time|freeze_clock|FakeClock|fixed_clock|"
        r"set_clock|frozen)\b"
    ),
    re.compile(r"\b(?:mock\.patch|patch|Mock)\b"),
    re.compile(r"\b(?:datetime|date)\s*\(\s*\d{4}\b"),
    re.compile(
        r"\b(?:TODAY|NOW|MONTH|DATE|START|FIXED_[A-Z_]+|FROZEN_[A-Z_]+|"
        r"FIXED_CLOCK)\b"
    ),
    re.compile(r"[\"'](?:date|month|today|now|day)[\"']\s*:"),
)

ROLLOVER_TESTS = (
    (
        "2027-12-31 23:59 UTC",
        (2027, 12, 31, 23, 59, 0),
    ),
    (
        "2028-01-01 00:01 UTC",
        (2028, 1, 1, 0, 1, 0),
    ),
)
ROLLOVER_TARGET = (
    "tests.test_keeper_hardening.SelfCheckHardeningTest."
    "test_keepalive_refuses_outside_symlink_and_keeps_inside_write"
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
        "clean run. Read the log and fix scripts/check_date_rollover_guard.py (%s)."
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
    return name.startswith("test_") or name.endswith("_test.py") or "tests" in parts[:-1]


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


def _has_clock_and_date_format(tree):
    clock_call = False
    date_format = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _dotted_name(node.func)
            if name.endswith((".now", ".utcnow", ".today")):
                clock_call = True
            if name.endswith((".strftime", ".isoformat")):
                date_format = True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "%Y" in node.value:
                date_format = True
    return clock_call and date_format


def clock_module_names(root):
    """Map the stem of every clock-and-date production module to its path."""
    modules = {}
    for rel, path in _iter_python_files(root):
        if _is_test_path(rel):
            continue
        try:
            tree = ast.parse(_read_text(path), filename=path)
        except SyntaxError:
            continue
        if _has_clock_and_date_format(tree):
            modules[os.path.splitext(os.path.basename(rel))[0]] = rel
    return modules


def _test_file_references(text, stems):
    for stem in stems:
        if re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(stem), text):
            return True
    return False


def _clock_aliases(tree, stems):
    aliases = {stem: {stem} for stem in stems}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                stem = item.name.split(".")[-1]
                if stem in aliases:
                    aliases[stem].add(item.asname or stem)
        elif isinstance(node, ast.ImportFrom) and node.module:
            stem = node.module.split(".")[-1]
            if stem in aliases:
                for item in node.names:
                    aliases[stem].add(item.asname or item.name)
    return aliases


def _references_clock(snippets, aliases):
    for snippet in snippets:
        for names in aliases.values():
            for name in names:
                if re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name), snippet):
                    return True
    return False


def _parent_map(tree):
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _enclosing(node, parents, kind):
    current = parents.get(node)
    while current is not None:
        if isinstance(current, kind):
            return current
        current = parents.get(current)
    return None


def _called_names(node):
    names = set()
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        if isinstance(child.func, ast.Name):
            names.add(child.func.id)
        elif isinstance(child.func, ast.Attribute):
            names.add(child.func.attr)
    return names


def _function_args(node):
    names = set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            names.add(arg.arg)
    return names


def _reachable_defs(function, parent_class, defs, parents, text):
    """Return source snippets for the test, class setup and called helpers/fixtures."""
    nodes = [function]
    if parent_class is not None:
        for item in parent_class.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in (
                "setUp",
                "setUpClass",
            ):
                nodes.append(item)
    seen = {id(node) for node in nodes}
    pending = list(nodes)
    while pending:
        node = pending.pop()
        names = _called_names(node)
        if node is function:
            names |= _function_args(node)
        for name in names:
            if name.startswith("test_"):
                continue
            for candidate in defs.get(name, ()):
                if id(candidate) in seen:
                    continue
                seen.add(id(candidate))
                nodes.append(candidate)
                pending.append(candidate)
    snippets = []
    for node in nodes:
        snippet = ast.get_source_segment(text, node)
        if snippet:
            snippets.append(snippet)
    return snippets


def _call_string_tokens(node):
    tokens = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and not _is_assertion(child):
            for arg in list(child.args) + [item.value for item in child.keywords]:
                for item in ast.walk(arg):
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        tokens.update(DATE_TOKEN_RE.findall(item.value))
    return tokens


def _tokens_match(left, right):
    return left == right or left.startswith(right) or right.startswith(left)


def _pinned_for_token(token, snippets):
    for snippet in snippets:
        if any(pattern.search(snippet) for pattern in PIN_PATTERNS):
            return True
    for child in ast.walk(ast.parse(snippets[0])) if False else ():
        pass
    return False


def _pinned_with_calls(token, nodes, text):
    for node in nodes:
        snippet = ast.get_source_segment(text, node)
        if snippet and any(pattern.search(snippet) for pattern in PIN_PATTERNS):
            return True
    for node in nodes:
        for candidate in _call_string_tokens(node):
            if _tokens_match(token, candidate):
                return True
    return False


def _reachable_nodes(function, parent_class, defs):
    nodes = [function]
    if parent_class is not None:
        for item in parent_class.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in (
                "setUp",
                "setUpClass",
            ):
                nodes.append(item)
    seen = {id(node) for node in nodes}
    pending = list(nodes)
    while pending:
        node = pending.pop()
        names = _called_names(node)
        if node is function:
            names |= _function_args(node)
        for name in names:
            if name.startswith("test_"):
                continue
            for candidate in defs.get(name, ()):
                if id(candidate) in seen:
                    continue
                seen.add(id(candidate))
                nodes.append(candidate)
                pending.append(candidate)
    return nodes


def _is_assertion(node):
    if isinstance(node, ast.Assert):
        return True
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute):
            return node.func.attr.startswith("assert")
        if isinstance(node.func, ast.Name):
            return node.func.id.startswith("assert")
    return False


def _allow_marker(lines, node):
    start = max(1, getattr(node, "lineno", 1))
    end = max(start, getattr(node, "end_lineno", start) or start)
    checked = set()
    for number in (start - 1, start, end):
        if number < 1 or number > len(lines) or number in checked:
            continue
        checked.add(number)
        match = MARKER_RE.search(lines[number - 1])
        if match:
            reason = match.group(1).strip()
            return True, bool(reason), number
    return False, False, start


def scan_test_text(rel, text, stems):
    findings = []
    if not _test_file_references(text, stems):
        return findings
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as error:
        findings.append(
            finding_tuple(
                rel,
                getattr(error, "lineno", 1) or 1,
                "test file cannot be parsed (%s); its date assertions cannot be checked" % error,
                "",
            )
        )
        return findings
    parents = _parent_map(tree)
    aliases = _clock_aliases(tree, stems)
    defs = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(node.name, []).append(node)
    lines = text.splitlines()
    for node in ast.walk(tree):
        if not _is_assertion(node):
            continue
        tokens = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                tokens.update(DATE_TOKEN_RE.findall(child.value))
        if not tokens:
            continue
        function = _enclosing(node, parents, (ast.FunctionDef, ast.AsyncFunctionDef))
        parent_class = _enclosing(function, parents, ast.ClassDef) if function else None
        nodes = _reachable_nodes(function, parent_class, defs) if function else []
        snippets = [
            ast.get_source_segment(text, item)
            for item in nodes
            if ast.get_source_segment(text, item)
        ]
        if not _references_clock(snippets, aliases):
            continue
        line = getattr(node, "lineno", 1) or 1
        for token in sorted(tokens):
            allowed, has_reason, marker_line = _allow_marker(lines, node)
            if allowed:
                if not has_reason:
                    findings.append(
                        finding_tuple(
                            rel,
                            marker_line,
                            "P120 allow marker has no reason; write `# P120 allowed: <reason>`",
                            "",
                        )
                    )
                continue
            if _pinned_with_calls(token, nodes, text):
                continue
            findings.append(
                finding_tuple(
                    rel,
                    line,
                    "test asserts literal date/year `%s` against clock-derived production "
                    "text without pinning the clock; derive the expected value from the "
                    "same clock rule, pass a fixed date or inject a fixed clock, or add "
                    "`# P120 allowed: <reason>` for a reviewed fixture" % token,
                    "",
                )
            )
    unique, seen = [], set()
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def check_findings(root, repo_name=""):
    """Return every P120 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    stems = sorted(clock_module_names(root))
    if not stems:
        return []
    findings = []
    for rel, path in _iter_python_files(root):
        if not _is_test_path(rel):
            continue
        text = _read_text(path)
        for label, line, rule, message in scan_test_text(rel, text, stems):
            findings.append(
                (
                    label_of(rel, repo_name),
                    int(line),
                    rule,
                    message,
                )
            )
    unique, seen = [], set()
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


def _run_frozen_test(root, target, parts):
    class FrozenDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            fixed = dt.datetime(*parts, tzinfo=dt.timezone.utc)
            return fixed if tz is not None else fixed.replace(tzinfo=None)

        @classmethod
        def utcnow(cls):
            return dt.datetime(*parts)

        @classmethod
        def today(cls):
            return dt.datetime(*parts)

    old_cwd = os.getcwd()
    old_path = list(sys.path)
    try:
        os.chdir(root)
        if root not in sys.path:
            sys.path.insert(0, root)
        with mock.patch.object(dt, "datetime", FrozenDateTime):
            suite = unittest.defaultTestLoader.loadTestsFromName(target)
            stream = io.StringIO()
            result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
        if result.wasSuccessful() and result.testsRun > 0:
            return True, ""
        details = [stream.getvalue().strip()]
        for test, trace in list(result.failures) + list(result.errors):
            details.append("%s: %s" % (test, trace))
        if result.testsRun == 0:
            details.append("loaded no tests")
        return False, "\n".join(part for part in details if part)
    finally:
        os.chdir(old_cwd)
        sys.path[:] = old_path


def rollover_lines(root, target=ROLLOVER_TARGET):
    """Run the affected test at both sides of the new-year boundary."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    test_rel = os.path.join(root, *target.split(".")[:2]) + ".py"
    if not os.path.isfile(test_rel):
        raise ValueError("affected test file is missing: %s" % os.path.relpath(test_rel, root))
    lines = []
    for label, parts in ROLLOVER_TESTS:
        ok, detail = _run_frozen_test(root, target, parts)
        if not ok:
            raise RuntimeError("%s failed under frozen clock %s: %s" % (target, label, detail))
        lines.append("%s clock rollover check at %s passed." % (RULE, label))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Reject tests that assert literal dates derived from the clock (P120, K-200)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--clock-rollover",
        action="store_true",
        help="also run the affected keepalive test at 2027-12-31 23:59 UTC and 2028-01-01 00:01 UTC",
    )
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
    if findings:
        return 1
    if args.clock_rollover:
        try:
            for line in rollover_lines(root):
                print(line)
        except Exception as error:  # noqa: BLE001 - fail loud, not clean
            print("%s clock rollover check failed: %s" % (RULE, error))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
