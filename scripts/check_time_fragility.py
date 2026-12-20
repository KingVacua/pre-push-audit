#!/usr/bin/env python3
"""Reject tests that wait on real time under a tight or shared step timeout (rule P59).

Rule P59 flags two shapes in Python test files:

1. A real sleep (`time.sleep` or `sleep(...)`) or a subprocess call that can
   run long, inside a test whose step timeout is below the named threshold
   (`--threshold`, default 1 second).
2. A test that sets one step timeout for all steps while a step sleeps.

The output is one plain line per finding, `repo/tests/test_x.py:line: P59
what is wrong`, naming the sleep or subprocess and the timeout, then a count.
`--json` prints the same findings as a machine-readable object. The script
exits 1 on findings and 0 when clean.

Usage:
    python3 scripts/check_time_fragility.py <repo-root> [--repo-name owner/name]
        [--threshold SECONDS] [--json]
    python3 scripts/check_time_fragility.py --all-repos
        [--contract contract/contract.json] [--clones DIR]
        [--threshold SECONDS] [--json]

With `--all-repos`, every repository in the `repos` object of the contract is
checked. Existing checkouts in `--clones` are read; missing checkouts are
cloned shallow into that folder, or into a temporary folder when `--clones` is
not given. Other repositories are only read, never changed.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
RULE = "P59"
CAUSE = "K-77"
DEFAULT_TIMEOUT_THRESHOLD = 1.0
SLEEP_NAMES = {"sleep"}
TIMEOUT_KEYWORDS = {"step_timeout", "step_timeout_seconds"}
SUBPROCESS_ATTRS = {
    "run",
    "Popen",
    "call",
    "check_call",
    "check_output",
    "getoutput",
    "getstatusoutput",
}
OS_SUBPROCESS_ATTRS = {"system", "popen"}
SKIP_DIRS = {"__pycache__", "fixtures"}


class FragilityError(Exception):
    """A repository input that cannot be read."""


def _format_number(value):
    if value == int(value):
        return str(int(value))
    return ("%.6f" % value).rstrip("0").rstrip(".")


def _unparse(node):
    try:
        text = ast.unparse(node)
    except Exception:  # noqa: BLE001 - keep the finding even on odd syntax
        text = "<expression>"
    text = " ".join(str(text).split())
    if len(text) > 160:
        text = text[:157] + "..."
    return text


def _number(node, constants=None):
    """Read a numeric constant expression, or return None."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            return None
        return float(node.value)
    if isinstance(node, ast.UnaryOp):
        value = _number(node.operand, constants)
        if value is None:
            return None
        if isinstance(node.op, ast.USub):
            return -value
        if isinstance(node.op, ast.UAdd):
            return value
        return None
    if isinstance(node, ast.BinOp):
        left = _number(node.left, constants)
        right = _number(node.right, constants)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div) and right != 0:
            return left / right
        if isinstance(node.op, ast.FloorDiv) and right != 0:
            return left // right
        if isinstance(node.op, ast.Pow):
            return left ** right
        return None
    if isinstance(node, ast.Name) and constants:
        return constants.get(node.id)
    return None


class _Imports:
    def __init__(self, tree):
        self.time_modules = {"time", "asyncio"}
        self.subprocess_modules = {"subprocess"}
        self.os_modules = {"os"}
        self.sleep_functions = set()
        self.subprocess_functions = {}
        self.os_functions = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    local = alias.asname or alias.name
                    if alias.name in ("time", "asyncio"):
                        self.time_modules.add(local)
                    elif alias.name == "subprocess":
                        self.subprocess_modules.add(local)
                    elif alias.name == "os":
                        self.os_modules.add(local)
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    local = alias.asname or alias.name
                    if node.module == "time" and alias.name in SLEEP_NAMES:
                        self.sleep_functions.add(local)
                    elif node.module == "subprocess" and alias.name in SUBPROCESS_ATTRS:
                        self.subprocess_functions[local] = alias.name
                    elif node.module == "os" and alias.name in OS_SUBPROCESS_ATTRS:
                        self.os_functions[local] = alias.name


def _is_sleep(func, imports):
    if isinstance(func, ast.Name):
        return func.id in SLEEP_NAMES or func.id in imports.sleep_functions
    if isinstance(func, ast.Attribute) and func.attr in SLEEP_NAMES:
        if isinstance(func.value, ast.Name) and func.value.id in imports.time_modules:
            return True
    return False


def _subprocess_name(func, imports):
    if isinstance(func, ast.Name):
        if func.id in imports.subprocess_functions:
            return "subprocess." + imports.subprocess_functions[func.id]
        if func.id in imports.os_functions:
            return "os." + imports.os_functions[func.id]
        return None
    if isinstance(func, ast.Attribute):
        if isinstance(func.value, ast.Name):
            if func.value.id in imports.subprocess_modules and func.attr in SUBPROCESS_ATTRS:
                return "subprocess." + func.attr
            if func.value.id in imports.os_modules and func.attr in OS_SUBPROCESS_ATTRS:
                return "os." + func.attr
    return None


def _callee_name(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _constants(node):
    """Collect simple numeric Name assignments inside one test subtree."""
    constants = {}
    for child in ast.walk(node):
        if isinstance(child, ast.Assign):
            value = _number(child.value, constants)
            if value is None:
                continue
            for target in child.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = value
        elif isinstance(child, ast.AnnAssign) and child.value is not None:
            value = _number(child.value, constants)
            if value is not None and isinstance(child.target, ast.Name):
                constants[child.target.id] = value
    return constants


def _timeouts(node, constants, imports):
    """Return (value, line, shared_all_steps) timeout settings in a test."""
    found = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        callee = _callee_name(child.func)
        callee_lower = callee.lower()
        for keyword in child.keywords:
            if keyword.arg is None:
                if isinstance(keyword.value, ast.Dict):
                    for key, value in zip(keyword.value.keys, keyword.value.values):
                        if (
                            isinstance(key, ast.Constant)
                            and key.value in TIMEOUT_KEYWORDS
                        ):
                            amount = _number(value, constants)
                            if amount is not None:
                                found.append(
                                    (
                                        amount,
                                        getattr(keyword, "lineno", child.lineno),
                                        True,
                                    )
                                )
                continue
            if keyword.arg in TIMEOUT_KEYWORDS or (
                keyword.arg == "timeout" and "rehearse" in callee_lower
            ):
                amount = _number(keyword.value, constants)
                if amount is not None:
                    found.append(
                        (
                            amount,
                            getattr(keyword, "lineno", child.lineno),
                            True,
                        )
                    )
            elif (
                keyword.arg == "timeout"
                and _subprocess_name(child.func, imports) is None
            ):
                amount = _number(keyword.value, constants)
                if amount is not None:
                    found.append(
                        (
                            amount,
                            getattr(keyword, "lineno", child.lineno),
                            "step" in callee_lower or "rehearse" in callee_lower,
                        )
                    )
    return found


def _waits_in_node(node, imports, constants):
    """Return wait dicts for sleep and subprocess calls inside one AST node."""
    waits = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        if _is_sleep(child.func, imports):
            waits.append(
                {
                    "kind": "sleep",
                    "line": child.lineno,
                    "text": _unparse(child),
                    "own_timeout": None,
                }
            )
            continue
        name = _subprocess_name(child.func, imports)
        if name is None:
            continue
        own_timeout = None
        for keyword in child.keywords:
            if keyword.arg == "timeout":
                own_timeout = _number(keyword.value, constants)
                break
        waits.append(
            {
                "kind": "subprocess",
                "line": child.lineno,
                "text": _unparse(child),
                "own_timeout": own_timeout,
            }
        )
    return waits


def _module_helpers(tree, imports, constants):
    """Map module-level non-test helper names to their waits."""
    helpers = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                continue
            helpers[node.name] = _waits_in_node(node, imports, constants)
    return helpers


def _test_nodes(tree):
    """Yield top-level test functions and test methods in classes."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                yield node
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if child.name.startswith("test_"):
                        yield child


def _detail(rel, repo_name, line, kind, message, sleep=None, subprocess_text=None,
            timeout=None, timeout_line=None, threshold=None):
    label = "%s/%s" % (repo_name, rel) if repo_name else rel
    return {
        "repo": repo_name,
        "label": label,
        "file": rel,
        "line": int(line),
        "rule": RULE,
        "kind": kind,
        "sleep": sleep,
        "subprocess": subprocess_text,
        "timeout": timeout,
        "timeout_line": timeout_line,
        "threshold": threshold,
        "message": message,
    }


def analyze_text(text, rel, repo_name, threshold=DEFAULT_TIMEOUT_THRESHOLD):
    """Return rich finding dicts for one test file."""
    clean_rel = rel.replace(os.sep, "/")
    try:
        tree = ast.parse(text, filename=clean_rel)
    except SyntaxError as error:
        return [
            _detail(
                clean_rel,
                repo_name,
                error.lineno or 1,
                "parse_error",
                "cannot parse test file to check time fragility: %s (%s)."
                % (error.msg, CAUSE),
                threshold=threshold,
            )
        ]
    imports = _Imports(tree)
    module_constants = _constants(tree)
    helpers = _module_helpers(tree, imports, module_constants)
    findings = []
    seen = set()
    for test_node in _test_nodes(tree):
        constants = dict(module_constants)
        constants.update(_constants(test_node))
        waits = _waits_in_node(test_node, imports, constants)
        referenced = {
            child.id
            for child in ast.walk(test_node)
            if isinstance(child, ast.Name)
        }
        queued = sorted(referenced)
        expanded = set()
        while queued:
            name = queued.pop()
            if name in expanded or name not in helpers:
                continue
            expanded.add(name)
            waits.extend(helpers[name])
        timeouts = _timeouts(test_node, constants, imports)
        # Deduplicate waits collected from nested code and helpers.
        unique_waits = []
        wait_keys = set()
        for wait in waits:
            key = (wait["kind"], wait["line"], wait["text"])
            if key in wait_keys:
                continue
            wait_keys.add(key)
            unique_waits.append(wait)
        sleeps = [wait for wait in unique_waits if wait["kind"] == "sleep"]
        subprocesses = [
            wait for wait in unique_waits if wait["kind"] == "subprocess"
        ]
        timeout_values = []
        timeout_keys = set()
        for amount, line, shared in timeouts:
            key = (amount, line, shared)
            if key in timeout_keys:
                continue
            timeout_keys.add(key)
            timeout_values.append((amount, line, shared))
        # Rule 1a: a real sleep under a step timeout below the threshold.
        for amount, timeout_line, shared in timeout_values:
            if amount >= threshold:
                continue
            for sleep in sleeps:
                message = (
                    "real sleep %s runs inside a test whose step timeout is %ss, "
                    "under the %ss threshold; remove the real wait or give the step "
                    "a safe timeout (%s)."
                    % (
                        sleep["text"],
                        _format_number(amount),
                        _format_number(threshold),
                        CAUSE,
                    )
                )
                key = ("short_timeout_sleep", sleep["line"], sleep["text"], amount)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    _detail(
                        clean_rel,
                        repo_name,
                        sleep["line"],
                        "short_timeout_sleep",
                        message,
                        sleep=sleep["text"],
                        timeout=amount,
                        timeout_line=timeout_line,
                        threshold=threshold,
                    )
                )
                break
        # Rule 1b: a subprocess that can run long under a short step timeout.
        for amount, timeout_line, shared in timeout_values:
            if amount >= threshold:
                continue
            for process in subprocesses:
                own = process["own_timeout"]
                if own is not None and own < amount:
                    continue
                message = (
                    "%s can run long inside a test whose step timeout is %ss, "
                    "under the %ss threshold; bound it below the step timeout or "
                    "remove the tight step timeout (%s)."
                    % (
                        process["text"],
                        _format_number(amount),
                        _format_number(threshold),
                        CAUSE,
                    )
                )
                key = (
                    "short_timeout_subprocess",
                    process["line"],
                    process["text"],
                    amount,
                )
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    _detail(
                        clean_rel,
                        repo_name,
                        process["line"],
                        "short_timeout_subprocess",
                        message,
                        subprocess_text=process["text"],
                        timeout=amount,
                        timeout_line=timeout_line,
                        threshold=threshold,
                    )
                )
                break
        # Rule 2: one timeout for all steps while a step sleeps.
        for amount, timeout_line, shared in timeout_values:
            if not shared:
                continue
            for sleep in sleeps:
                message = (
                    "one step timeout %ss applies to all steps while a step "
                    "sleeps with %s; give the sleeping step its own timeout or "
                    "replace the sleep with a signal (%s)."
                    % (
                        _format_number(amount),
                        sleep["text"],
                        CAUSE,
                    )
                )
                key = (
                    "shared_timeout_sleep",
                    sleep["line"],
                    sleep["text"],
                    amount,
                    timeout_line,
                )
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    _detail(
                        clean_rel,
                        repo_name,
                        sleep["line"],
                        "shared_timeout_sleep",
                        message,
                        sleep=sleep["text"],
                        timeout=amount,
                        timeout_line=timeout_line,
                        threshold=threshold,
                    )
                )
    findings.sort(
        key=lambda item: (
            item["file"],
            item["line"],
            item["kind"],
            item["timeout"] if item["timeout"] is not None else -1,
            item["timeout_line"] if item["timeout_line"] is not None else -1,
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
            if not name.endswith(".py"):
                continue
            if name.startswith("test_") or name.endswith("_test.py"):
                found.append(os.path.join(base, name))
    return found


def check_repo_details(root, repo_name="", threshold=DEFAULT_TIMEOUT_THRESHOLD):
    """Return rich P59 findings for every test file in one checkout."""
    if threshold <= 0:
        raise FragilityError("threshold must be greater than zero.")
    findings = []
    for path in _test_files(root):
        rel = os.path.relpath(path, root)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeError) as error:
            findings.append(
                _detail(
                    rel.replace(os.sep, "/"),
                    repo_name,
                    1,
                    "read_error",
                    "cannot read test file to check time fragility: %s (%s)."
                    % (error, CAUSE),
                    threshold=threshold,
                )
            )
            continue
        findings.extend(analyze_text(text, rel, repo_name, threshold))
    findings.sort(
        key=lambda item: (
            item["label"],
            item["line"],
            item["rule"],
            item["kind"],
            item["message"],
        )
    )
    return findings


def check_repo(root, repo_name="", threshold=DEFAULT_TIMEOUT_THRESHOLD):
    """Return (label, line, rule, message) tuples for one checkout."""
    return [
        (item["label"], item["line"], item["rule"], item["message"])
        for item in check_repo_details(root, repo_name, threshold)
    ]


def check_text(text, rel, repo_name="", threshold=DEFAULT_TIMEOUT_THRESHOLD):
    """Return (label, line, rule, message) tuples for one test file."""
    return [
        (item["label"], item["line"], item["rule"], item["message"])
        for item in analyze_text(text, rel, repo_name, threshold)
    ]


def contract_repos(path):
    """Read the sorted owner/name list from contract/contract.json."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeError) as error:
        raise FragilityError("cannot read contract %s: %s" % (path, error))
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise FragilityError(
            "%s has no repos object with at least one repository." % path
        )
    names = sorted(str(name) for name in repos)
    for name in names:
        if "/" not in name or name.count("/") != 1:
            raise FragilityError("%s has a name that is not owner/name: %s" % (path, name))
    return names


def _find_clone(clones_dir, listed):
    short = listed.split("/", 1)[1]
    for candidate in (short, listed.replace("/", "__"), listed):
        path = os.path.join(clones_dir, candidate)
        if os.path.isdir(path):
            return path
    return None


def _clone_repo(clones_dir, listed):
    target = os.path.join(clones_dir, listed.split("/", 1)[1])
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    result = subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "--quiet",
            "https://github.com/%s.git" % listed,
            target,
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else "git clone exited %s" % result.returncode
        raise FragilityError(reason[:240])
    return target


def check_all_repos(contract_path, clones_dir=None, threshold=DEFAULT_TIMEOUT_THRESHOLD):
    """Scan every repository in the contract and return a rich report."""
    repos = contract_repos(contract_path)
    temp = None
    if clones_dir:
        work = os.path.abspath(clones_dir)
        os.makedirs(work, exist_ok=True)
    else:
        temp = tempfile.TemporaryDirectory(prefix="time-fragility-")
        work = temp.name
    results = []
    flat = []
    try:
        for listed in repos:
            target = _find_clone(work, listed)
            if target is None:
                try:
                    target = _clone_repo(work, listed)
                except Exception as error:  # noqa: BLE001 - report the clone failure
                    detail = _detail(
                        "",
                        listed,
                        1,
                        "clone_error",
                        "could not clone repository for P59: %s (%s)."
                        % (error, CAUSE),
                        threshold=threshold,
                    )
                    detail["repo"] = listed
                    detail["label"] = listed
                    results.append(
                        {
                            "repo": listed,
                            "status": "error",
                            "error": str(error),
                            "tests_scanned": 0,
                            "findings": [detail],
                        }
                    )
                    flat.append(detail)
                    continue
            try:
                findings = check_repo_details(target, listed, threshold)
                status = "ok"
                error_text = None
            except Exception as error:  # noqa: BLE001 - report the read failure
                findings = []
                status = "error"
                error_text = str(error)
                detail = _detail(
                    "",
                    listed,
                    1,
                    "scan_error",
                    "could not scan repository for P59: %s (%s)."
                    % (error, CAUSE),
                    threshold=threshold,
                )
                detail["repo"] = listed
                detail["label"] = listed
                findings.append(detail)
            results.append(
                {
                    "repo": listed,
                    "status": status,
                    "error": error_text,
                    "tests_scanned": (
                        len(_test_files(target)) if status == "ok" else 0
                    ),
                    "findings": findings,
                }
            )
            flat.extend(findings)
    finally:
        if temp is not None:
            temp.cleanup()
    with_findings = sum(1 for item in results if item["findings"])
    return {
        "schema_version": 1,
        "rule": RULE,
        "cause": CAUSE,
        "threshold": threshold,
        "all_repos": True,
        "contract": os.path.abspath(contract_path),
        "repositories": results,
        "findings": flat,
        "summary": {
            "repositories": len(results),
            "repositories_with_findings": with_findings,
            "tests_scanned": sum(item["tests_scanned"] for item in results),
            "findings": len(flat),
        },
    }


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain usage line for bad arguments."""

    def error(self, message):
        print(
            "Error: usage: check_time_fragility.py <repo-root> [--repo-name owner/name] "
            "[--threshold SECONDS] [--json] | --all-repos [--contract PATH] [--clones DIR]",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _print_plain(details):
    for item in details:
        print(
            "%s:%d: %s %s"
            % (item["label"], item["line"], RULE, item["message"])
        )
    print("%d findings" % len(details))


def main(argv=None):
    parser = PlainArgumentParser(description="Check tests for time-fragile waits (P59).")
    parser.add_argument("repo", nargs="?", default=None, help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_TIMEOUT_THRESHOLD,
        help="step timeout threshold in seconds (default 1)",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of plain lines")
    parser.add_argument(
        "--all-repos",
        action="store_true",
        help="scan every repository in the contract",
    )
    parser.add_argument(
        "--contract",
        default=None,
        help="path to contract.json for --all-repos",
    )
    parser.add_argument(
        "--clones",
        default=None,
        help="folder of contract checkouts for --all-repos",
    )
    args = parser.parse_args(argv)
    if args.threshold <= 0:
        print("Error: --threshold must be greater than zero", file=sys.stderr)
        return 2
    try:
        if args.all_repos:
            if args.repo:
                print("Error: give either a repo path or --all-repos, not both", file=sys.stderr)
                return 2
            contract = args.contract or DEFAULT_CONTRACT
            if not os.path.isfile(contract):
                print("Error: contract file does not exist: %s" % contract, file=sys.stderr)
                return 2
            report = check_all_repos(contract, args.clones, args.threshold)
            details = report["findings"]
            if args.json:
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                _print_plain(details)
            return 1 if details else 0
        root = os.path.abspath(args.repo or ".")
        if not os.path.isdir(root):
            print("Error: repository path is not a directory: %s" % root, file=sys.stderr)
            return 2
        repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
        details = check_repo_details(root, repo_name, args.threshold)
        if args.json:
            report = {
                "schema_version": 1,
                "rule": RULE,
                "cause": CAUSE,
                "threshold": args.threshold,
                "all_repos": False,
                "repo": repo_name,
                "findings": details,
                "summary": {"findings": len(details)},
            }
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            _print_plain(details)
        return 1 if details else 0
    except (FragilityError, OSError, UnicodeError, subprocess.SubprocessError) as error:
        if args.json:
            print(json.dumps({"error": str(error), "rule": RULE}, sort_keys=True))
        else:
            print("Error: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
