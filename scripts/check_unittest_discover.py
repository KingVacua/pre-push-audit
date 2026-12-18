#!/usr/bin/env python3
"""Reject unittest discover start directories that cannot be imported (rule P52).

A workflow step that runs `python -m unittest discover` or
`python3 -m unittest discover` must use a start directory that contains
`__init__.py`, or whose test files and test subfolders are importable by that
discover command (K-58).

The checker is narrow: it reads every workflow in a checkout, follows each
discover command's working directory (step `working-directory`, job default and
literal `cd` before the command), and inspects only the start directory that
command discovers (`-s` if given, else `tests` when present). Repositories that
do not run unittest discover pass, pytest-only steps pass, and directories with
no matching test files are skipped. A nested folder with its own project file
(`pyproject.toml`, `setup.py` or `setup.cfg`) is a separate project and is
skipped. Dynamic paths and unreadable or unparsable workflows are skipped when
they cannot be decided safely.

When the start directory is not the top-level directory (`-t`), discover raises
`Start directory is not importable` unless the start directory has
`__init__.py`. Nested test subfolders need `__init__.py` at every level below
the start directory, or discover skips them.

Usage:
    python3 scripts/check_unittest_discover.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_unittest_discover.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shlex
import sys
import traceback

import check_workflows
from check_workflow_arguments import (
    ENV_ASSIGN_RE,
    _logical_commands,
    _run_start_line,
    _strip_redirections,
)

RULE = "P52"
CAUSE = "K-58"
CONTRACT = os.path.join("contract", "contract.json")
PYTHON_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?$")
VALID_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.py$")
SKIP_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}
PROJECT_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg")
DISCOVER_OPTIONS_WITH_VALUE = {
    "-k",
    "-p",
    "-s",
    "-t",
    "--durations",
    "--pattern",
    "--start-directory",
    "--top-level-directory",
}


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text, CAUSE))


def finding(rel, line, message, repo_name):
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_unittest_discover.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


def _never_runs(value):
    if value is False:
        return True
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in ("false", "0", "no"):
            return True
        if re.fullmatch(r"\$\{\{\s*false\s*\}\}", text, re.I):
            return True
    return False


def _dynamic(value):
    text = str(value or "")
    return any(marker in text for marker in ("$", "{{", "}}"))


def _inside(root, path):
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def _rel(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _discover_args(command):
    """Return (start, top, pattern) for an unittest discover command, or None."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return None
    tokens = _strip_redirections(tokens)
    if not tokens:
        return None
    index = 0
    while index < len(tokens) and (
        ENV_ASSIGN_RE.match(tokens[index]) or tokens[index] in ("env", "sudo")
    ):
        index += 1
    if index >= len(tokens) or not PYTHON_RE.match(os.path.basename(tokens[index])):
        return None
    python_args = tokens[index + 1:]
    if "-c" in python_args:
        return None
    module_index = None
    for position in range(len(python_args) - 2):
        if (
            python_args[position] == "-m"
            and python_args[position + 1] == "unittest"
            and python_args[position + 2] == "discover"
        ):
            module_index = position + 3
            break
    if module_index is None:
        return None
    rest = python_args[module_index:]
    start = top = pattern = None
    position = 0
    while position < len(rest):
        token = rest[position]
        if token in ("-s", "--start-directory"):
            if position + 1 >= len(rest):
                return None
            start = rest[position + 1]
            position += 2
            continue
        if token.startswith("--start-directory="):
            start = token.split("=", 1)[1]
            position += 1
            continue
        if token.startswith("-s") and len(token) > 2 and not token.startswith("--"):
            start = token[2:].lstrip("=")
            position += 1
            continue
        if token in ("-t", "--top-level-directory"):
            if position + 1 >= len(rest):
                return None
            top = rest[position + 1]
            position += 2
            continue
        if token.startswith("--top-level-directory="):
            top = token.split("=", 1)[1]
            position += 1
            continue
        if token.startswith("-t") and len(token) > 2 and not token.startswith("--"):
            top = token[2:].lstrip("=")
            position += 1
            continue
        if token in ("-p", "--pattern"):
            if position + 1 >= len(rest):
                return None
            pattern = rest[position + 1]
            position += 2
            continue
        if token.startswith("--pattern="):
            pattern = token.split("=", 1)[1]
            position += 1
            continue
        if token.startswith("-p") and len(token) > 2 and not token.startswith("--"):
            pattern = token[2:].lstrip("=")
            position += 1
            continue
        if token in DISCOVER_OPTIONS_WITH_VALUE and position + 1 < len(rest):
            position += 2
            continue
        position += 1
    return (start, top, pattern or "test*.py")


def _test_files(start_dir, pattern):
    """Return matching test files below start_dir."""
    found = []
    for base, dirs, files in os.walk(start_dir):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in SKIP_DIRS
            and not any(
                os.path.isfile(os.path.join(base, d, marker))
                for marker in PROJECT_MARKERS
            )
        )
        for name in sorted(files):
            if VALID_MODULE_RE.match(name) and fnmatch.fnmatch(name, pattern):
                found.append(os.path.normpath(os.path.join(base, name)))
    return found


def _first_missing_nested_init(start_dir, test_file):
    """Return the first missing __init__.py below start_dir, or None."""
    current = os.path.dirname(test_file)
    start_dir = os.path.normpath(start_dir)
    chain = []
    while os.path.normpath(current) != start_dir:
        chain.append(current)
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent
    for directory in reversed(chain):
        if not os.path.isfile(os.path.join(directory, "__init__.py")):
            return os.path.join(directory, "__init__.py")
    return None


def _check_command(root, cwd_abs, line, command, rel, repo_name):
    args = _discover_args(command)
    if args is None:
        return []
    start_value, top_value, pattern = args
    if any(_dynamic(value) for value in (start_value, top_value, pattern)):
        return []
    if start_value is None:
        if not os.path.isdir(os.path.join(cwd_abs, "tests")):
            return []
        start_value = "tests"
    start_dir = os.path.abspath(os.path.normpath(os.path.join(cwd_abs, start_value)))
    if not _inside(root, start_dir) or not os.path.isdir(start_dir):
        return []
    if top_value is None:
        top_dir = start_dir
    else:
        top_dir = os.path.abspath(os.path.normpath(os.path.join(cwd_abs, top_value)))
        if not _inside(root, top_dir) or not os.path.isdir(top_dir):
            return []
    files = _test_files(start_dir, pattern)
    if not files:
        return []
    missing = None
    if os.path.normpath(start_dir) != os.path.normpath(top_dir):
        init_file = os.path.join(start_dir, "__init__.py")
        if not os.path.isfile(init_file):
            missing = init_file
    if missing is None:
        for test_file in files:
            missing = _first_missing_nested_init(start_dir, test_file)
            if missing is not None:
                break
    if missing is None:
        return []
    start_rel = _rel(root, start_dir)
    missing_rel = _rel(root, missing)
    if missing == os.path.join(start_dir, "__init__.py") and start_dir != top_dir:
        message = (
            "unittest discover start directory `%s` is not importable without `%s`; "
            "add `__init__.py` to the test directory or run discover without a "
            "separate top-level directory" % (start_rel, missing_rel)
        )
    else:
        message = (
            "unittest discover cannot recurse into tests below `%s` because `%s` is "
            "missing; add `__init__.py` or remove the test files from that folder"
            % (start_rel, missing_rel)
        )
    return [finding_tuple(rel, line, message, repo_name)]


def _workflow_findings(root, repo_name):
    findings = []
    for path in check_workflows.workflow_files(root):
        rel = _rel(root, path)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be read (%s); its unittest discover commands "
                    "cannot be checked" % (error.strerror or error),
                    repo_name,
                )
            )
            continue
        try:
            doc = check_workflows.load_yaml(text)
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s); its unittest discover commands "
                    "cannot be checked" % error,
                    repo_name,
                )
            )
            continue
        jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            if job.get("uses") or _never_runs(job.get("if")):
                continue
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for index, step in enumerate(steps):
                if not isinstance(step, dict) or _never_runs(step.get("if")):
                    continue
                run = check_workflows.run_text(step)
                if not run or "unittest" not in run or "discover" not in run:
                    continue
                spath = ("jobs", job_name, "steps", index)
                start = _run_start_line(doc, spath)
                workdir = check_workflows._step_workdir(doc, job_name, step)
                cwd = "" if not workdir else workdir
                cwd_unknown = False
                for line, command in _logical_commands(run, start):
                    try:
                        tokens = shlex.split(command, posix=True)
                    except ValueError:
                        continue
                    if tokens and tokens[0] == "cd":
                        if len(tokens) < 2 or tokens[1] == "-" or _dynamic(tokens[1]):
                            cwd_unknown = True
                        elif not cwd_unknown:
                            cwd = os.path.normpath(os.path.join(cwd, tokens[1]))
                        continue
                    if cwd_unknown:
                        continue
                    if "unittest" not in command or "discover" not in command:
                        continue
                    cwd_abs = os.path.abspath(os.path.normpath(os.path.join(root, cwd)))
                    if not _inside(root, cwd_abs):
                        continue
                    findings.extend(
                        _check_command(root, cwd_abs, line, command, rel, repo_name)
                    )
    return findings


def check_findings(root, repo_name=""):
    """Return every P52 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = _workflow_findings(root, repo_name)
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
    """Return a list of finding lines in the format the checker uses."""
    return [
        finding(rel, line, message, repo_name)
        for rel, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def contract_repos(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    return sorted(str(name) for name in repos)


def find_clone(clones, repo_name):
    if not os.path.isdir(clones):
        return None
    short = repo_name.split("/", 1)[-1]
    direct = os.path.join(clones, short)
    if os.path.isdir(direct):
        return direct
    flat = repo_name.replace("/", "-")
    for entry in sorted(os.listdir(clones)):
        candidate = os.path.join(clones, entry)
        if not os.path.isdir(candidate):
            continue
        if entry == flat or entry == repo_name:
            return candidate
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check that unittest discover test directories are importable (%s)."
        % RULE
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--clones",
        default=None,
        help="also check every repo in the contract that has a checkout in this folder",
    )
    parser.add_argument(
        "--contract",
        default=None,
        help="path to contract.json (default <root>/contract/contract.json)",
    )
    args = parser.parse_args(argv)

    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    findings = []
    failed_finding = None
    try:
        findings = check_findings(root, repo_name)
        if args.clones:
            contract = args.contract or os.path.join(root, CONTRACT)
            clones = os.path.abspath(args.clones)
            root_real = os.path.realpath(root)
            for listed in contract_repos(contract):
                if listed == repo_name:
                    continue
                clone = find_clone(clones, listed)
                if clone is None or os.path.realpath(clone) == root_real:
                    continue
                findings.extend(check_findings(clone, listed))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        failed_finding = (
            "checker",
            1,
            RULE,
            "the check itself failed (%s: %s). A run that fails is not a clean run. "
            "Read the log and fix scripts/check_unittest_discover.py (%s)."
            % (type(error).__name__, error, CAUSE),
        )
    if failed_finding is not None:
        findings = [failed_finding]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
