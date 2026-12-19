#!/usr/bin/env python3
"""Check the self-check workflow template and scripts (rule P46).

This covers causes K-34, K-38 and K-40.

- K-34: every `self_check.py` copy must pick the dispatch target from the
  workflow `file` field, not the display `name`. In this repository,
  `tests/test_self_check.py` must also keep the regression test that proves a
  display name with a space never reaches the URL.
- K-38: every local `.github/self-check/*.py` script used by a repository's
  `self-check.yml` must exist. When `self-check.yml` stages `status`, some step
  or the script must create the status folder before the first commit.
- K-40: a repository without `self-check.yml` or `.github/self-check/` is not
  checked here, so an app script named `scripts/self_check.py` is not mistaken
  for the self-heal template.

Repositories without a `self-check.yml` or `.github/self-check/self_check.py`
are skipped.
Plain Python 3, no third-party packages.

Usage:
    python3 scripts/check_self_check_guard.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_self_check_guard.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RULE = "P46"
MAX_INPUT_BYTES = 1024 * 1024


def short_text(value, limit=160):
    text = " ".join(str("" if value is None else value).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser whose errors become one plain Error line."""

    def error(self, message):
        raise ValueError(short_text(message, 240))
CAUSE = "K-34, K-38 and K-40"
CONTRACT = os.path.join("contract", "contract.json")

SELF_WORKFLOW = os.path.join(".github", "workflows", "self-check.yml")
SELF_SCRIPT = os.path.join(".github", "self-check", "self_check.py")
CANONICAL_SCRIPT = os.path.join("scripts", "self_check.py")
SELF_TEST = os.path.join("tests", "test_self_check.py")
DISPATCH_TEST = "test_a_display_name_with_a_space_never_reaches_the_url"

LOCAL_SCRIPT_RE = re.compile(r"\.github/self-check/[A-Za-z0-9_.-]+\.py")
STATUS_STAGE_RE = re.compile(r"(?<![\w-])git\s+add\b[^\n]*\bstatus\b")
MKDIR_STATUS_RE = re.compile(r"\bmkdir\s+-p\b[^\n]*(?:status|self_check_status|self_check_state|SELF_CHECK_(?:STATUS|STATE))", re.I)
MAKEDIRS_RE = re.compile(r"os\.makedirs\([^\n]*exist_ok\s*=\s*True")
DIRNAME_RE = re.compile(r"os\.path\.dirname")


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    return (label_of(rel, repo_name), int(line), RULE, message)


def finding(rel, line, message, repo_name):
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_self_check_guard.py."
        % (RULE, type(error).__name__, error)
    )


def _inside(root, path):
    try:
        return os.path.commonpath([os.path.realpath(root), os.path.realpath(path)]) == os.path.realpath(root)
    except ValueError:
        return False


def _read_safe(root, path, label=None):
    """Read one text file safely; raise ValueError with one plain reason."""
    label = label or path
    if not os.path.lexists(path):
        raise ValueError("%s does not exist" % label)
    if not _inside(root, path):
        raise ValueError("%s resolves outside the repository" % label)
    if not os.path.isfile(path):
        raise ValueError("%s is not a regular file" % label)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ValueError("%s cannot be read (%s)" % (label, error.strerror or error))
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("%s is larger than the %d-byte size limit" % (label, MAX_INPUT_BYTES))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("%s is not valid UTF-8 text" % label)


def _code_lines(text):
    """Yield (line_number, line) for lines that are not YAML/shell comments."""
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        yield number, line


def _dispatch_problem(source):
    """Return (line, problem) when the dispatch target is not the workflow file."""
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if "/actions/workflows/" not in line or "dispatches" not in line:
            continue
        variable = None
        match = re.search(r"%\s*\([^)]*,\s*([A-Za-z_]\w*)\s*\)", line)
        if match:
            variable = match.group(1)
        search_from = max(0, index - 40)
        if variable:
            assignment = None
            assign_re = re.compile(r"^\s*%s\s*=\s*(.+)$" % re.escape(variable))
            for previous in range(search_from, index + 1):
                found = assign_re.match(lines[previous])
                if found:
                    assignment = (previous, found.group(1))
            if assignment is not None:
                if re.search(r"[\"']file[\"']", assignment[1]):
                    return None
                return (
                    assignment[0] + 1,
                    "dispatch target `%s` is not taken from the workflow `file` field; "
                    "use the workflow file name, not the display name (K-34)"
                    % variable,
                )
        window = "\n".join(lines[search_from : index + 1])
        if re.search(r"[\"']file[\"']", window):
            return None
        return (
            index + 1,
            "dispatch target is not taken from the workflow `file` field; use the "
            "workflow file name, not the display name (K-34)",
        )
    return (
        1,
        "no workflow dispatch URL found in the script; the self-check dispatch must "
        "use the workflow `file` field (K-34)",
    )


def _script_refs(root, workflow_text):
    """Return (line, rel path) for every local self-check script reference."""
    refs = []
    seen = set()
    for line_number, line in _code_lines(workflow_text):
        for match in LOCAL_SCRIPT_RE.finditer(line):
            rel = match.group(0)
            if rel not in seen:
                seen.add(rel)
                refs.append((line_number, rel))
    return refs


def _script_creates_status_dir(root, refs):
    paths = [rel for _line, rel in refs]
    for rel in list(paths) + [SELF_SCRIPT, CANONICAL_SCRIPT]:
        path = os.path.join(root, *rel.replace("/", os.sep).split("/"))
        try:
            source = _read_safe(root, path, rel)
        except ValueError:
            continue
        if MAKEDIRS_RE.search(source) and DIRNAME_RE.search(source):
            return True
    return False


def _check_repo(root, repo_name):
    findings = []
    workflow_path = os.path.join(root, SELF_WORKFLOW)
    has_workflow = os.path.lexists(workflow_path)
    has_script = os.path.lexists(os.path.join(root, SELF_SCRIPT))
    has_canonical = os.path.lexists(os.path.join(root, CANONICAL_SCRIPT))
    # The canonical scripts/self_check.py is the template source only when the
    # repository also has the self-check workflow or its local copy. An app
    # script with the same name is not the self-heal template (K-40).
    if not (has_workflow or has_script):
        return findings

    refs = []
    workflow_text = ""
    if has_workflow:
        rel_workflow = SELF_WORKFLOW.replace(os.sep, "/")
        try:
            workflow_text = _read_safe(root, workflow_path, rel_workflow)
        except ValueError as error:
            findings.append(
                finding_tuple(
                    rel_workflow,
                    1,
                    "self-check workflow cannot be read (%s); its scripts cannot be "
                    "checked (%s)." % (error, CAUSE),
                    repo_name,
                )
            )
            workflow_text = ""
        if workflow_text:
            refs = _script_refs(root, workflow_text)
            for line_number, rel in refs:
                path = os.path.join(root, *rel.replace("/", os.sep).split("/"))
                if not os.path.lexists(path):
                    findings.append(
                        finding_tuple(
                            rel_workflow,
                            line_number,
                            "step runs `%s`, but that file does not exist in the "
                            "repository (K-38)." % rel,
                            repo_name,
                        )
                    )
                    continue
                try:
                    _read_safe(root, path, rel)
                except ValueError as error:
                    findings.append(
                        finding_tuple(
                            rel_workflow,
                            line_number,
                            "step runs `%s`, but that file cannot be read: %s (K-38)." % (rel, error),
                            repo_name,
                        )
                    )

    for rel in (SELF_SCRIPT, CANONICAL_SCRIPT):
        path = os.path.join(root, rel)
        if not os.path.lexists(path):
            continue
        rel_text = rel.replace(os.sep, "/")
        try:
            source = _read_safe(root, path, rel_text)
        except ValueError as error:
            findings.append(
                finding_tuple(
                    rel_text,
                    1,
                    "self-check script cannot be read (%s); its dispatch cannot be "
                    "checked (%s)." % (error, CAUSE),
                    repo_name,
                )
            )
            continue
        problem = _dispatch_problem(source)
        if problem:
            line, message = problem
            findings.append(finding_tuple(rel_text, line, message, repo_name))

    if has_canonical:
        test_path = os.path.join(root, SELF_TEST)
        rel_test = SELF_TEST.replace(os.sep, "/")
        test_text = ""
        if os.path.lexists(test_path):
            try:
                test_text = _read_safe(root, test_path, rel_test)
            except ValueError as error:
                findings.append(
                    finding_tuple(
                        rel_test,
                        1,
                        "self-check test file cannot be read (%s); the dispatch regression "
                        "test cannot be checked (%s)." % (error, CAUSE),
                        repo_name,
                    )
                )
                test_text = None
        if test_text is not None and not re.search(r"\bdef\s+%s\s*\(" % re.escape(DISPATCH_TEST), test_text):
            findings.append(
                finding_tuple(
                    rel_test,
                    1,
                    "test `%s` is missing; keep the regression test that proves a "
                    "display name with a space never reaches the dispatch URL (K-34)."
                    % DISPATCH_TEST,
                    repo_name,
                )
            )

    if has_workflow and workflow_text:
        stage_line = None
        for line_number, line in _code_lines(workflow_text):
            if STATUS_STAGE_RE.search(line):
                stage_line = line_number
                break
        if stage_line is not None:
            workflow_creates = False
            for _line_number, line in _code_lines(workflow_text):
                if MKDIR_STATUS_RE.search(line):
                    workflow_creates = True
                    break
            if not workflow_creates and not _script_creates_status_dir(root, refs):
                findings.append(
                    finding_tuple(
                        SELF_WORKFLOW.replace(os.sep, "/"),
                        stage_line,
                        "step stages `status` but no earlier step creates the status "
                        "folder and the self-check script does not create its parent "
                        "folder; add `mkdir -p` for the status folder or call "
                        "`os.makedirs(..., exist_ok=True)` in the script (K-38).",
                        repo_name,
                    )
                )
    return findings


def check_findings(root, repo_name=""):
    """Return every P46 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = _check_repo(root, repo_name)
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
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def contract_repos(path):
    if not os.path.lexists(path):
        raise ValueError("%s does not exist" % path)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ValueError("%s cannot be read (%s)" % (path, error.strerror or error))
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("%s is larger than the %d-byte size limit" % (path, MAX_INPUT_BYTES))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("%s is not valid UTF-8 text" % path)
    if not text.strip():
        raise ValueError("%s is empty" % path)
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("%s is not valid JSON" % path)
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
    parser = PlainArgumentParser(
        description="Check the self-check workflow template and scripts (%s)." % RULE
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
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % short_text(error, 240), file=sys.stderr)
        return 1

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print("Error: %s: is not a directory" % args.root, file=sys.stderr)
        return 1
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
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
    except ValueError as error:
        print("Error: %s" % short_text(error, 300), file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        findings = [failed(error)]
    unique, seen = [], set()
    for item in findings:
        key = (item[0], item[1], item[2], item[3])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    findings = unique
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
