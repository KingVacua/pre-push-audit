#!/usr/bin/env python3
"""Reject pytest jobs that do not install requirements.txt first (rule P106).

K-113: a CI test job ran `pytest` after installing only the test runner and
never installed the repository's pinned `requirements.txt`. The suite passed
with a fake dependency, so the missing install stayed hidden. This guard scans
the workflows in `KingVacua/pre-push-audit` itself and fails when a job runs
`pytest` without an earlier step in the same job that installs
`requirements.txt` (for example `python -m pip install -r requirements.txt`).

The guard also fails loud when a workflow file or the workflows folder cannot
be read, parsed or checked. Other repositories are skipped.

Usage:
    python3 scripts/check_test_requirements.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file.yml:line: P106 what is wrong and how to
fix it (K-113).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import posixpath
import re
import shlex
import sys

import workflow_text as check_workflows
from check_workflow_arguments import (
    ENV_ASSIGN_RE,
    _logical_commands,
    _run_start_line,
    _strip_redirections,
)

RULE = "P106"
CAUSE = "K-113"
CANONICAL_REPO = "KingVacua/pre-push-audit"
CONTRACT_REL = "contract/contract.json"
PYTHON_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?$")
PIP_RE = re.compile(r"^pip(?:\d+(?:\.\d+)?)?$")
SHELL_PREFIX = {"!", "command", "do", "elif", "else", "exec", "if", "then", "time", "while"}
PIP_OPTIONS_WITH_VALUE = {
    "--cache-dir",
    "--cert",
    "--constraint",
    "--extra-index-url",
    "--find-links",
    "--index-url",
    "--prefix",
    "--proxy",
    "--target",
    "--timeout",
    "--trusted-host",
    "-c",
    "-e",
    "-i",
    "-t",
}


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
        "clean run. Read the log and fix scripts/check_test_requirements.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def applies(root, repo_name):
    """True for the canonical repository that owns this guard."""
    if repo_name == CANONICAL_REPO:
        return True
    contract = os.path.join(root, CONTRACT_REL)
    return os.path.isfile(contract) and _inside(root, contract)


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


def _strip_command_prefix(tokens):
    index = 0
    while index < len(tokens) and ENV_ASSIGN_RE.match(tokens[index]):
        index += 1
    if index < len(tokens) and tokens[index] == "env":
        index += 1
        while index < len(tokens) and (
            ENV_ASSIGN_RE.match(tokens[index]) or tokens[index] in ("-i", "-u")
        ):
            index += 1
    if index < len(tokens) and tokens[index] == "sudo":
        index += 1
        while index < len(tokens) and tokens[index].startswith("-"):
            index += 1
    while index < len(tokens) and tokens[index] in SHELL_PREFIX:
        index += 1
    return tokens[index:]


def _split_command(command):
    try:
        tokens = shlex.split(command, comments=True, posix=True)
    except ValueError:
        tokens = command.split()
    return _strip_command_prefix(_strip_redirections(tokens))


def _is_python(token):
    return bool(PYTHON_RE.match(os.path.basename(token)))


def _is_requirements_target(target, workdir):
    raw = str(target or "").strip().strip("\"'")
    if not raw or _dynamic(raw):
        return False
    if workdir is None or _dynamic(workdir):
        return False
    clean_target = raw.replace("\\", "/")
    if clean_target.startswith("/"):
        return False
    joined = posixpath.normpath(
        posixpath.join(str(workdir).replace("\\", "/") or ".", clean_target)
    )
    while joined.startswith("./"):
        joined = joined[2:]
    return joined == "requirements.txt"


def _requirements_install(tokens, workdir):
    """True for a command that installs requirements.txt in this job."""
    if not tokens:
        return False
    command = os.path.basename(tokens[0])
    args = None
    if PIP_RE.match(command) and len(tokens) >= 2 and tokens[1] == "install":
        args = tokens[2:]
    elif _is_python(command):
        for index in range(1, len(tokens) - 2):
            if tokens[index] == "-m" and tokens[index + 1] == "pip" and tokens[index + 2] == "install":
                args = tokens[index + 3:]
                break
    elif command == "uv" and len(tokens) >= 4 and tokens[1:3] == ["pip", "install"]:
        args = tokens[3:]
    if args is None:
        return False
    index = 0
    while index < len(args):
        token = args[index]
        if token in ("-r", "--requirement"):
            if index + 1 >= len(args):
                return False
            return _is_requirements_target(args[index + 1], workdir)
        if token.startswith("--requirement="):
            return _is_requirements_target(token.split("=", 1)[1], workdir)
        if token.startswith("-r") and len(token) > 2 and not token.startswith("--"):
            return _is_requirements_target(token[2:].lstrip("="), workdir)
        if token in PIP_OPTIONS_WITH_VALUE:
            index += 2
            continue
        index += 1
    return False


def _is_pytest(tokens):
    if not tokens:
        return False
    command = os.path.basename(tokens[0])
    if command == "pytest":
        return True
    if _is_python(command):
        for index in range(1, len(tokens) - 1):
            if tokens[index] == "-m" and tokens[index + 1] == "pytest":
                return True
        return False
    if command in ("uv", "poetry", "pipx", "pdm", "hatch") and "run" in tokens[1:]:
        after_run = tokens[tokens.index("run") + 1:]
        return bool(after_run) and os.path.basename(after_run[0]) == "pytest"
    if command == "coverage":
        for index in range(1, len(tokens) - 1):
            if tokens[index] == "-m" and tokens[index + 1] == "pytest":
                return True
    return False


def _workdir_for(job, step):
    value = step.get("working-directory")
    if value is None:
        defaults = job.get("defaults")
        if isinstance(defaults, dict):
            run_defaults = defaults.get("run")
            if isinstance(run_defaults, dict):
                value = run_defaults.get("working-directory")
    if value is None:
        value = "."
    if not isinstance(value, str) or _dynamic(value):
        return None
    return value


def _workflow_findings(root, path, repo_name):
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow %s Its requirements install step cannot be checked" % error,
                repo_name,
            )
        ]
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - an unreadable workflow must fail loud
        return [
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). Its requirements install step cannot be checked"
                % check_workflows.short_text(error),
                repo_name,
            )
        ]
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        return [
            finding_tuple(
                rel,
                1,
                "%s. Its requirements install step cannot be checked" % problem,
                repo_name,
            )
        ]
    findings = []
    jobs = doc.data.get("jobs") or {}
    for job_name, job in jobs.items():
        if not isinstance(job, dict) or _never_runs(job.get("if")):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        installed = False
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or _never_runs(step.get("if")) or step.get("uses"):
                continue
            run = check_workflows.run_text(step)
            if not run:
                continue
            workdir = _workdir_for(job, step)
            spath = ("jobs", job_name, "steps", index)
            start = _run_start_line(doc, spath)
            step_name = step.get("name") or "unnamed step"
            step_installs = False
            for line, command in _logical_commands(run, start):
                tokens = _split_command(command)
                if not tokens:
                    continue
                if _requirements_install(tokens, workdir):
                    step_installs = True
                    continue
                if not _is_pytest(tokens):
                    continue
                if installed:
                    continue
                findings.append(
                    finding_tuple(
                        rel,
                        line,
                        "job `%s` step `%s` runs pytest, but no earlier step in the same job "
                        "installs `requirements.txt`; add a step such as "
                        "`python -m pip install -r requirements.txt` before the test step"
                        % (job_name, step_name),
                        repo_name,
                    )
                )
            if step_installs:
                installed = True
    return findings


def check_findings(root, repo_name=""):
    """Return every P106 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root, repo_name):
        return []
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its requirements install step cannot be checked" % problem.rstrip("."),
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_workflow_findings(root, path, repo_name))
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow check failed (%s: %s). Its requirements install step cannot be checked"
                    % (type(error).__name__, check_workflows.short_text(error)),
                    repo_name,
                )
            )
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
        "%s:%d: %s %s" % item for item in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Check that pytest jobs install requirements.txt first (P106, K-113)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
