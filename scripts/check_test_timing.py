#!/usr/bin/env python3
"""Reject raw sleeps and wall-clock measurements in test files (rule P58).

A test must not sleep on the real clock or measure a wall-clock bound. Use a
fake clock, an injected timeout, or a signal that the test delivers itself.
A reviewed exception must carry `# P58 allowed: <reason>` on the same line;
a marker without a reason fails too (K-75).

Usage:
    python3 scripts/check_test_timing.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/tests/test_x.py:line: P58 what is wrong
and how to fix it`, then a count. Exit 1 when there are findings or the check
cannot read a test file, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys

RULE = "P58"
CAUSE = "K-75"
MARKER = "# P58 allowed:"
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SLEEP_NAMES = {"sleep"}
WALL_NAMES = {
    "monotonic",
    "monotonic_ns",
    "perf_counter",
    "perf_counter_ns",
    "process_time",
    "process_time_ns",
    "time",
    "time_ns",
}
SKIP_DIRS = {"__pycache__", "fixtures"}


class TimingError(Exception):
    """A test file that cannot be read or parsed."""


def _label(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def _finding(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (
        _label(rel, repo_name),
        int(line),
        RULE,
        "%s (%s)." % (text, CAUSE),
    )


def _time_imports(tree):
    modules = set()
    functions = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "time":
                    modules.add(alias.asname or "time")
        elif isinstance(node, ast.ImportFrom) and node.module == "time":
            for alias in node.names:
                if alias.name in SLEEP_NAMES | WALL_NAMES:
                    functions[alias.asname or alias.name] = alias.name
    return modules, functions


def _allowed(line_text):
    if MARKER not in line_text:
        return None
    reason = line_text.split(MARKER, 1)[1].strip()
    return bool(reason)


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


def check_text(text, rel, repo_name):
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as error:
        return [
            _finding(
                rel,
                error.lineno or 1,
                "cannot parse test file to check timing: %s" % error.msg,
                repo_name,
            )
        ]
    modules, functions = _time_imports(tree)
    source_lines = text.splitlines()
    findings = []
    seen = set()
    for node in _calls(tree):
        function = node.func
        name = None
        if isinstance(function, ast.Name):
            if function.id in functions:
                name = functions[function.id]
            elif function.id == "sleep":
                name = "sleep"
        elif (
            isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.value.id in modules
        ):
            name = function.attr
        if name not in SLEEP_NAMES and name not in WALL_NAMES:
            continue
        key = (node.lineno, name)
        if key in seen:
            continue
        seen.add(key)
        line_text = source_lines[node.lineno - 1] if node.lineno <= len(source_lines) else ""
        allowed = _allowed(line_text)
        if allowed is True:
            continue
        if allowed is False:
            findings.append(
                _finding(
                    rel,
                    node.lineno,
                    "P58 allowed marker has no reason; write `# P58 allowed: <reason>`",
                    repo_name,
                )
            )
            continue
        if name == "sleep":
            findings.append(
                _finding(
                    rel,
                    node.lineno,
                    "raw sleep in a test; use a fake clock or signal instead so the "
                    "test does not depend on wall time",
                    repo_name,
                )
            )
        else:
            findings.append(
                _finding(
                    rel,
                    node.lineno,
                    "wall-clock measurement with time.%s in a test; fake the clock or "
                    "use a signal so the test does not depend on host load or wall time"
                    % name,
                    repo_name,
                )
            )
    return findings


def _test_files(root):
    tests_dir = os.path.join(root, "tests")
    if not os.path.isdir(tests_dir):
        return []
    found = []
    for base, dirs, files in os.walk(tests_dir):
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in SKIP_DIRS and not name.startswith(".")
        )
        for name in sorted(files):
            if name.startswith("test_") and name.endswith(".py"):
                found.append(os.path.join(base, name))
    return found


def check_repo(root, repo_name=""):
    """Return P58 findings for every test file in one checkout."""
    findings = []
    for path in _test_files(root):
        rel = os.path.relpath(path, root)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeError) as error:
            findings.append(
                _finding(
                    rel,
                    1,
                    "cannot read test file to check timing: %s" % error,
                    repo_name,
                )
            )
            continue
        findings.extend(check_text(text, rel, repo_name))
    findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return findings


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain usage line for bad arguments."""

    def error(self, message):
        print(
            "Error: usage: check_test_timing.py <repo-root> [--repo-name owner/name]",
            file=sys.stderr,
        )
        raise SystemExit(2)


def main(argv=None):
    parser = PlainArgumentParser(description="Check test files for timing flake sources.")
    parser.add_argument("repo", help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)
    if args.repo_name and not REPO_NAME_RE.match(args.repo_name):
        print("Error: --repo-name must be owner/name", file=sys.stderr)
        return 2
    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print("Error: repository path is not a directory", file=sys.stderr)
        return 1
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_repo(root, repo_name)
    except (OSError, UnicodeError, TimingError) as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
