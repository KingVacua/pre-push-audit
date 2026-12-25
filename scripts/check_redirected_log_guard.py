#!/usr/bin/env python3
"""Reject a redirected command whose error is hidden by outer errexit (rule P109).

K-64: a temporary apply workflow ran

    set -uo pipefail
    ( ... ) > /tmp/apply.log 2>&1
    code=$?
    if [ "$code" -ne 0 ]; then cat /tmp/apply.log; exit "$code"; fi

inside a step whose outer shell was `/usr/bin/bash -e`. The redirected
subshell returned nonzero, so the outer shell exited at that line before
`code=$?` and `cat /tmp/apply.log` could run. The job log held only
`Process completed with exit code 1.` with no error message.

This guard reads every workflow in one checkout and checks each step that
redirects stdout and stderr to a log file and then captures `$?` or prints the
log. Such a step must:

- turn outer errexit off with `set +e` before the redirected command;
- capture the redirected command's exit code right after it (`code=$?`);
- print the captured log before exiting;
- check or return the captured exit code, so a failure is never hidden.

A step that redirects output to a log but does not capture or print it is a
plain log writer and is skipped. The rule applies to every workflow file in
the checkout. It also fails loud when a workflow cannot be read, parsed or
checked, and it never edits the checkout.

Usage:
    python3 scripts/check_redirected_log_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file.yml:line: P109 what is wrong and how
to fix it (K-64).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import re
import sys

import workflow_text as check_workflows
from check_workflow_arguments import _run_start_line

RULE = "P109"
CAUSE = "K-64"

REDIRECT_RE = re.compile(
    r"(?<![<>&])(?:1)?>>?\s*(?P<target>\"[^\"\n]+\"|'[^'\n]+'|[^\s;&|()<>]+)"
)
CAPTURE_RE = re.compile(
    r"^\s*(?:export\s+)?(?P<var>[A-Za-z_][A-Za-z0-9_]*)=(?:\"?)\$\?(?:\"?)"
    r"\s*;?\s*(?:#.*)?$"
)
SET_RE = re.compile(r"^\s*set\s+(?P<opts>.+?)\s*$")
PRINT_COMMAND_RE = re.compile(
    r"\b(?:cat|tail|head|sed|awk|grep|more|less)\b"
)
EXIT_RE = re.compile(r"^\s*exit(?:\s|$)")
LOG_SUFFIXES = (".log", ".txt", ".out")
LOG_HINTS = ("/tmp/",)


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
        "clean run. Read the log and fix scripts/check_redirected_log_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _step_label(step, index):
    return str(step.get("name") or step.get("uses") or "step %d" % (index + 1))


def _shell_text(job, step):
    explicit = step.get("shell")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    defaults = job.get("defaults")
    if isinstance(defaults, dict):
        run = defaults.get("run")
        if isinstance(run, dict):
            shell = run.get("shell")
            if isinstance(shell, str) and shell.strip():
                return shell.strip()
    return ""


def _shell_has_errexit(job, step):
    """True when the step's outer shell runs commands with `-e` by default."""
    shell = _shell_text(job, step)
    if not shell:
        # GitHub's default Linux shell is `bash --noprofile --norc -e -o pipefail {0}`;
        # a container job defaults to `sh -e {0}`.
        return True
    tokens = shell.split()
    first = os.path.basename(tokens[0]).lower()
    if len(tokens) == 1 and first in ("bash", "sh"):
        return True
    if first not in ("bash", "sh", "dash", "ash"):
        return False
    for token in tokens[1:]:
        if token.startswith("+") and "e" in token[1:]:
            return False
        if token.startswith("-") and "e" in token[1:]:
            return True
    return False


def _paren_delta(line):
    """Count unmatched parentheses on one shell line, outside quoted text."""
    opens = closes = 0
    quote = None
    index = 0
    while index < len(line):
        ch = line[index]
        if quote == '"' and ch == "\\" and index + 1 < len(line):
            index += 2
            continue
        if quote:
            if ch == quote:
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "(":
            opens += 1
        elif ch == ")":
            closes += 1
        index += 1
    return opens - closes


def _apply_set_line(errexit, text):
    match = SET_RE.match(text)
    if not match:
        return errexit
    for token in match.group("opts").split():
        if token.startswith("+") and "e" in token[1:]:
            errexit = False
        elif token.startswith("-") and "e" in token[1:]:
            errexit = True
    return errexit


def _errexit_before(lines, target_index, initial):
    """Return whether outer errexit is on at the redirected command line."""
    errexit = initial
    depth = 0
    for raw in lines[:target_index]:
        text = raw.strip()
        if depth == 0:
            errexit = _apply_set_line(errexit, text)
        depth = max(0, depth + _paren_delta(text))
    return errexit


def _is_log_target(raw_target):
    target = raw_target.strip("\"'")
    lowered = target.lower()
    if lowered.endswith(LOG_SUFFIXES):
        return True
    return any(hint in lowered for hint in LOG_HINTS)


def _line_redirects_to_log(line):
    if "2>&1" not in line and "&>" not in line:
        return []
    targets = []
    for match in REDIRECT_RE.finditer(line):
        raw_target = match.group("target")
        if not _is_log_target(raw_target):
            continue
        targets.append(raw_target.strip("\"'"))
    return targets


def _prints_target(line, target):
    if not PRINT_COMMAND_RE.search(line):
        return False
    return target in line or os.path.basename(target) in line


def _code_is_used(var, lines):
    escaped = re.escape(var)
    pattern = re.compile(r"\$\{?%s\}?" % escaped)
    for line in lines:
        if not pattern.search(line):
            continue
        if re.search(
            r"\bexit\b|\bcase\b|-(?:ne|eq|gt|ge|lt|le)\b|!=|==",
            line,
        ):
            return True
    return False


def _step_findings(rel, doc, job_name, job, index, step, step_path, repo_name):
    run = check_workflows.run_text(step)
    if not run:
        return []
    lines = run.splitlines()
    start = _run_start_line(doc, step_path)
    label = _step_label(step, index)
    initial = _shell_has_errexit(job, step)
    findings = []

    for line_index, raw in enumerate(lines):
        targets = _line_redirects_to_log(raw)
        if not targets:
            continue
        target = targets[0]
        after = lines[line_index + 1:]

        capture_index = None
        capture_var = None
        for offset, line in enumerate(after):
            match = CAPTURE_RE.match(line)
            if match:
                capture_index = line_index + 1 + offset
                capture_var = match.group("var")
                break

        print_index = None
        for offset, line in enumerate(after):
            if _prints_target(line, target):
                print_index = line_index + 1 + offset
                break

        if capture_index is None and print_index is None:
            # A plain log writer (artifact input or later reader) is not this rule.
            continue

        line_no = start + line_index
        errors = []
        if _errexit_before(lines, line_index, initial):
            errors.append(
                "redirects output to `%s` under an outer errexit shell; put `set +e` "
                "before the redirected command so the exit code and captured log are "
                "reached" % target
            )

        first_exit = None
        for offset, line in enumerate(after):
            if EXIT_RE.match(line):
                first_exit = line_index + 1 + offset
                break

        if capture_index is None or (first_exit is not None and capture_index > first_exit):
            errors.append(
                "does not capture the redirected command's exit code before exiting; "
                "put `code=$?` directly after the command"
            )
        elif print_index is None:
            errors.append(
                "does not print the captured log before exiting; print `%s` with `cat` "
                "or `tail` before the exit" % target
            )
        elif first_exit is not None and print_index > first_exit:
            errors.append(
                "prints `%s` after an exit; print the captured log before exiting" % target
            )

        if capture_var is not None:
            if not _code_is_used(capture_var, lines[capture_index + 1:]):
                errors.append(
                    "captures `%s` but never checks or returns it; print the log and "
                    "`exit \"$%s\"` (or exit nonzero when it is nonzero)"
                    % (capture_var, capture_var)
                )

        for message in errors:
            findings.append(
                finding_tuple(
                    rel,
                    line_no,
                    "a redirected command hides its error: step `%s` %s"
                    % (label, message),
                    repo_name,
                )
            )
        if errors:
            break
    return findings


def _workflow_findings(root, repo_name, paths, problems):
    findings = []
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow %s Its redirected log step cannot be checked"
                % problem.rstrip("."),
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            text = check_workflows.read_workflow_file(path)
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s Its redirected log step cannot be checked" % error,
                    repo_name,
                )
            )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - an unreadable workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its redirected log step cannot be "
                    "checked" % check_workflows.short_text(error),
                    repo_name,
                )
            )
            continue
        problem = check_workflows.workflow_structure_problem(doc)
        if problem:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "%s. Its redirected log step cannot be checked" % problem,
                    repo_name,
                )
            )
            continue
        for job_name, index, step, step_path in check_workflows.steps_of(doc):
            job = doc.data.get("jobs", {}).get(job_name, {})
            if not isinstance(job, dict):
                continue
            findings.extend(
                _step_findings(
                    rel,
                    doc,
                    job_name,
                    job,
                    index,
                    step,
                    step_path,
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P109 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    paths, problems = check_workflows.workflow_scan(root)
    findings = _workflow_findings(root, repo_name, paths, problems)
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
    return ["%s:%d: %s %s" % item for item in check_findings(root, repo_name)]


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Check redirected commands for outer errexit, exit capture, log print and exit code use (P109, K-64)."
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
