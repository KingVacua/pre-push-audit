#!/usr/bin/env python3
"""Reject raw sleeps and wall-clock measurements in test files (rule P58).

A test must not sleep on the real clock or measure a wall-clock bound. Use a
fake clock, an injected timeout, or a signal that the test delivers itself.
This scans Python test files under `tests/` and GDScript test files under a
`tests/` folder, including `game/tests/`. A reviewed exception must carry
`# P58 allowed: <reason>` on the same line; a marker without a reason fails
too (K-75, K-150).

Usage:
    python3 scripts/check_test_timing.py <repo-root> [--repo-name owner/name] [--scan-config PATH]
    python3 scripts/check_test_timing.py --all-repos [--contract contract/contract.json] [--clones DIR] [--scan-config PATH]

With `--all-repos`, every repository in the `repos` object of the contract is
checked except each repository named in the scan config's `exclusions` object.
The default scan config is `config/test-timing-scan.json`; one named entry
excludes a repository with a short reason. Existing checkouts in `--clones`
are read; missing checkouts are cloned shallow into that folder, or into a
temporary folder when `--clones` is not given.

Output: one line per finding, `repo/tests/test_x.py:line: P58 what is wrong
and how to fix it`, then a count. Exit 1 when there are findings or the check
cannot read a test file, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile

RULE = "P58"
CAUSE = "K-75"
MARKER = "# P58 allowed:"
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
DEFAULT_SCAN_CONFIG = os.path.join(HERE, "..", "config", "test-timing-scan.json")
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
GD_SLEEP_RE = re.compile(r"\bOS\.delay_(msec|usec)\s*\(")
GD_WALL_PATTERNS = (
    re.compile(r"\bTime\.(get_ticks_msec|get_ticks_usec|get_unix_time_from_system)\s*\("),
    re.compile(r"\bOS\.(get_ticks_msec|get_ticks_usec)\s*\("),
)


class TimingError(Exception):
    """A test file that cannot be read or parsed."""


def _label(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def _finding(rel, line, message, repo_name, cause=CAUSE):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (
        _label(rel, repo_name),
        int(line),
        RULE,
        "%s (%s)." % (text, cause),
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


def _gdscript_code(line):
    """Return one GDScript line without its comment, keeping quoted text."""
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote is not None:
            escaped = True
            continue
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char == "#":
            return line[:index]
    return line


def check_gdscript_text(text, rel, repo_name):
    """Return P58 findings for one GDScript test file."""
    source_lines = text.splitlines()
    findings = []
    seen = set()
    for lineno, raw in enumerate(source_lines, 1):
        code = _gdscript_code(raw)
        hits = []
        sleep_match = GD_SLEEP_RE.search(code)
        if sleep_match:
            hits.append(("sleep", "OS.delay_%s" % sleep_match.group(1)))
        for pattern in GD_WALL_PATTERNS:
            match = pattern.search(code)
            if match:
                hits.append(("wall", match.group(1)))
        for kind, name in hits:
            key = (lineno, kind, name)
            if key in seen:
                continue
            seen.add(key)
            allowed = _allowed(raw)
            if allowed is True:
                continue
            if allowed is False:
                findings.append(
                    _finding(
                        rel,
                        lineno,
                        "P58 allowed marker has no reason; write `# P58 allowed: <reason>`",
                        repo_name,
                        cause="K-150",
                    )
                )
                continue
            if kind == "sleep":
                findings.append(
                    _finding(
                        rel,
                        lineno,
                        "raw sleep with %s in a GDScript test; use a fake clock or "
                        "signal instead so the test does not depend on wall time" % name,
                        repo_name,
                        cause="K-150",
                    )
                )
            else:
                findings.append(
                    _finding(
                        rel,
                        lineno,
                        "wall-clock measurement with %s in a GDScript test; fake the "
                        "clock or use a signal so the test does not depend on host "
                        "load or wall time" % name,
                        repo_name,
                        cause="K-150",
                    )
                )
    return findings


def _gdscript_test_files(root):
    found = []
    skip_dirs = SKIP_DIRS | {"addons", "node_modules"}
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in skip_dirs and not name.startswith(".")
        )
        rel_base = os.path.relpath(base, root)
        parts = [] if rel_base == "." else rel_base.replace(os.sep, "/").split("/")
        if "tests" not in parts and "test" not in parts:
            continue
        for name in sorted(files):
            if name.endswith(".gd"):
                found.append(os.path.join(base, name))
    return found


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
    for path in _gdscript_test_files(root):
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
        findings.extend(check_gdscript_text(text, rel, repo_name))
    findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return findings


def load_scan_config(path):
    """Read one scan config and return {repo: reason} for its exclusions."""
    if not os.path.isfile(path):
        raise TimingError("scan config does not exist: %s" % path)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeError) as error:
        raise TimingError("cannot read scan config %s: %s" % (path, error))
    if not isinstance(data, dict):
        raise TimingError("scan config %s must be a JSON object" % path)
    exclusions = data.get("exclusions", {})
    if not isinstance(exclusions, dict):
        raise TimingError("scan config %s has no exclusions object" % path)
    cleaned = {}
    for repo, reason in exclusions.items():
        repo_name = str(repo)
        if not REPO_NAME_RE.match(repo_name):
            raise TimingError(
                "scan config %s has an exclusion that is not owner/name: %s"
                % (path, repo_name)
            )
        text = reason.strip() if isinstance(reason, str) else ""
        if not text:
            raise TimingError(
                "scan config %s has an exclusion without a reason: %s"
                % (path, repo_name)
            )
        cleaned[repo_name] = text
    return cleaned


def contract_repos(path):
    """Read the sorted owner/name list from contract/contract.json."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeError) as error:
        raise TimingError("cannot read contract %s: %s" % (path, error))
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise TimingError("%s has no repos object with at least one repository" % path)
    names = sorted(str(name) for name in repos)
    for name in names:
        if not REPO_NAME_RE.match(name):
            raise TimingError("%s has a name that is not owner/name: %s" % (path, name))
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
        raise TimingError(reason[:240])
    return target


def check_all_repos(contract_path, clones_dir=None, scan_config=None):
    """Scan every contract repository except the configured exclusions."""
    repos = contract_repos(contract_path)
    config_path = scan_config or DEFAULT_SCAN_CONFIG
    exclusions = load_scan_config(config_path)
    temp = None
    if clones_dir:
        work = os.path.abspath(clones_dir)
        os.makedirs(work, exist_ok=True)
    else:
        temp = tempfile.TemporaryDirectory(prefix="test-timing-")
        work = temp.name
    results = []
    flat = []
    try:
        for listed in repos:
            if listed in exclusions:
                results.append(
                    {
                        "repo": listed,
                        "status": "excluded",
                        "reason": exclusions[listed],
                        "findings": [],
                    }
                )
                continue
            target = _find_clone(work, listed)
            if target is None:
                try:
                    target = _clone_repo(work, listed)
                except Exception as error:  # noqa: BLE001 - report the clone failure
                    finding = _finding(
                        "",
                        1,
                        "could not clone repository for P58: %s" % error,
                        listed,
                    )
                    results.append(
                        {
                            "repo": listed,
                            "status": "error",
                            "error": str(error),
                            "findings": [finding],
                        }
                    )
                    flat.append(finding)
                    continue
            try:
                findings = check_repo(target, listed)
                status = "ok"
                error_text = None
            except Exception as error:  # noqa: BLE001 - keep scanning other repos
                findings = [
                    _finding(
                        "",
                        1,
                        "could not scan repository for P58: %s" % error,
                        listed,
                    )
                ]
                status = "error"
                error_text = str(error)
            results.append(
                {
                    "repo": listed,
                    "status": status,
                    "error": error_text,
                    "findings": findings,
                }
            )
            flat.extend(findings)
    finally:
        if temp is not None:
            temp.cleanup()
    return {
        "schema_version": 1,
        "rule": RULE,
        "cause": "K-75/K-150",
        "all_repos": True,
        "contract": os.path.abspath(contract_path),
        "scan_config": os.path.abspath(config_path),
        "exclusions": exclusions,
        "repos": results,
        "findings": flat,
        "summary": {
            "repos": len(repos),
            "checked": sum(1 for item in results if item["status"] != "excluded"),
            "excluded": sum(1 for item in results if item["status"] == "excluded"),
            "findings": len(flat),
        },
    }


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain usage line for bad arguments."""

    def error(self, message):
        print(
            "Error: usage: check_test_timing.py <repo-root> [--repo-name owner/name] "
            "[--scan-config PATH] | --all-repos [--contract PATH] [--clones DIR] "
            "[--scan-config PATH] [--json]",
            file=sys.stderr,
        )
        raise SystemExit(2)


def main(argv=None):
    parser = PlainArgumentParser(description="Check test files for timing flake sources.")
    parser.add_argument(
        "repo", nargs="?", default=None, help="path to a repository checkout"
    )
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--all-repos", action="store_true", help="scan every repository in the contract"
    )
    parser.add_argument(
        "--contract", default=None, help="path to contract.json for --all-repos"
    )
    parser.add_argument(
        "--clones", default=None, help="folder of contract checkouts for --all-repos"
    )
    parser.add_argument(
        "--scan-config", default=None, help="path to the P58 scan config JSON"
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of plain lines")
    args = parser.parse_args(argv)
    try:
        if args.all_repos:
            if args.repo:
                print("Error: give either a repo path or --all-repos, not both", file=sys.stderr)
                return 2
            contract = args.contract or DEFAULT_CONTRACT
            if not os.path.isfile(contract):
                print("Error: contract file does not exist: %s" % contract, file=sys.stderr)
                return 2
            report = check_all_repos(contract, args.clones, args.scan_config)
            if args.json:
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                for item in report["repos"]:
                    if item["status"] == "excluded":
                        print("Skipped %s: %s" % (item["repo"], item["reason"]))
                for label, line, rule, message in report["findings"]:
                    print("%s:%d: %s %s" % (label, line, rule, message))
                print("%d findings" % len(report["findings"]))
            return 1 if report["findings"] else 0
        root = os.path.abspath(args.repo or ".")
        if not os.path.isdir(root):
            print("Error: repository path is not a directory", file=sys.stderr)
            return 1
        repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
        if args.repo_name and not REPO_NAME_RE.match(args.repo_name):
            print("Error: --repo-name must be owner/name", file=sys.stderr)
            return 2
        config_path = args.scan_config
        if config_path is None and os.path.isfile(DEFAULT_SCAN_CONFIG):
            config_path = DEFAULT_SCAN_CONFIG
        exclusions = load_scan_config(config_path) if config_path else {}
        if repo_name in exclusions:
            if args.json:
                print(
                    json.dumps(
                        {
                            "schema_version": 1,
                            "rule": RULE,
                            "all_repos": False,
                            "repo": repo_name,
                            "excluded": True,
                            "reason": exclusions[repo_name],
                            "findings": [],
                            "summary": {"findings": 0},
                        },
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                print("Skipped %s: %s" % (repo_name, exclusions[repo_name]))
                print("0 findings")
            return 0
        findings = check_repo(root, repo_name)
        if args.json:
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "rule": RULE,
                        "all_repos": False,
                        "repo": repo_name,
                        "excluded": False,
                        "findings": [
                            {
                                "label": label,
                                "line": line,
                                "rule": rule,
                                "message": message,
                            }
                            for label, line, rule, message in findings
                        ],
                        "summary": {"findings": len(findings)},
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            for label, line, rule, message in findings:
                print("%s:%d: %s %s" % (label, line, rule, message))
            print("%d findings" % len(findings))
        return 1 if findings else 0
    except (OSError, UnicodeError, TimingError, subprocess.SubprocessError) as error:
        print("Error: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
