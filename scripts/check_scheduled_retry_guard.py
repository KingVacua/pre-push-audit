#!/usr/bin/env python3
"""Reject a broad retry that hides a 4xx or test failure in the adaptive schedule (P111, K-62).

K-62: a scheduled `book-vacua-adaptive.yml` run in `KingVacua/VacuaInterval`
failed with `urllib.error.HTTPError: HTTP Error 502: Bad Gateway`. The
failure was a transient external gateway error, and no repository code can
prevent it. The prevention rule is to keep the scheduled request retryable
and never add a broad retry that hides a real 4xx or test failure.

This guard reads a target repository checkout by path and checks its adaptive
workflow and automation script. It fails when:

- the adaptive workflow has no `schedule` trigger, so a failed request is not
  retried by the next scheduled run;
- the adaptive workflow hides a test failure with `|| true`, (`|| :` or
  `|| exit 0`), `continue-on-error: true`, or a retry loop around a test
  command;
- the automation script retries every HTTP status (including 4xx) or retries
  through a catch-all `except Exception` / bare `except` instead of retrying
  only 429, 500, 502, 503 and 504 and re-raising other errors.

A repository without either adaptive file and not named
`KingVacua/VacuaInterval` is skipped. Missing files on the canonical
repository, and unreadable, malformed or structurally broken files, fail
loud. The guard never edits the target repository.

Usage:
    python3 scripts/check_scheduled_retry_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P111 what is wrong and how to
fix it (K-62).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import ast
import os
import re
import sys

import workflow_text as check_workflows
from check_workflow_arguments import _run_start_line

RULE = "P111"
CAUSE = "K-62"
CANONICAL_REPO = "KingVacua/VacuaInterval"
WORKFLOW_REL = ".github/workflows/book-vacua-adaptive.yml"
AUTOMATION_REL = "projects/BOOK-VACUA/adaptive/automation.py"
TRANSIENT_CODES = {429, 500, 502, 503, 504}

TEST_COMMAND_RE = re.compile(r"\b(?:unittest|pytest)\b|\bdocument_checks\.py\b")
SWALLOW_SUFFIX_RE = re.compile(
    r"(?:\|\|\s*(?:true|:|exit\s+0)\b|;\s*true\b)\s*(?:#.*)?$"
)
STEP_LOOP_START_RE = re.compile(r"^\s*(?:for|while|until)\s+")
STEP_DONE_RE = re.compile(r"^\s*done\b")
RETRY_WRAPPER_RE = re.compile(r"^\s*(?:retry|with_retry|run_with_retry)\b")
TRIGGER_LINE_RE = re.compile(r"^on\s*:")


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
        "clean run. Read the log and fix scripts/check_scheduled_retry_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _applies(root, repo_name):
    if repo_name == CANONICAL_REPO:
        return True
    for rel in (WORKFLOW_REL, AUTOMATION_REL):
        path = os.path.join(root, *rel.split("/"))
        if os.path.isfile(path):
            return True
    return False


def _has_schedule(data):
    trigger = data.get("on") if isinstance(data, dict) else None
    if isinstance(trigger, dict):
        return "schedule" in trigger
    if isinstance(trigger, list):
        return "schedule" in trigger
    if isinstance(trigger, str):
        return trigger.strip() == "schedule"
    return False


def _step_label(step, index):
    return str(step.get("name") or step.get("uses") or "step %d" % (index + 1))


def _step_hides_test(doc, job_name, index, step, findings, repo_name):
    run = check_workflows.run_text(step)
    if not run:
        return
    lines = run.splitlines()
    test_lines = [
        line
        for line in lines
        if TEST_COMMAND_RE.search(line) and not line.strip().startswith("#")
    ]
    if not test_lines:
        return
    label = _step_label(step, index)
    start = _run_start_line(doc, ("jobs", job_name, "steps", index))
    step_line = doc.line(("jobs", job_name, "steps", index), start)
    continue_on_error = step.get("continue-on-error")
    if continue_on_error is True or str(continue_on_error).strip().lower() == "true":
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                step_line,
                "step `%s` sets continue-on-error on test commands; do not hide a test "
                "failure with a broad retry or success exit" % label,
                repo_name,
            )
        )
    loop_depth = 0
    for line_index, raw in enumerate(lines):
        text = raw.strip()
        if not text or text.startswith("#"):
            continue
        line_no = start + line_index
        is_loop_start = bool(STEP_LOOP_START_RE.match(text))
        in_loop = loop_depth > 0 or is_loop_start
        if TEST_COMMAND_RE.search(text):
            if SWALLOW_SUFFIX_RE.search(text):
                findings.append(
                    finding_tuple(
                        WORKFLOW_REL,
                        line_no,
                        "step `%s` hides a test failure with `|| true`; never mask a "
                        "test failure with a broad retry or success exit" % label,
                        repo_name,
                    )
                )
            if in_loop or RETRY_WRAPPER_RE.match(text):
                findings.append(
                    finding_tuple(
                        WORKFLOW_REL,
                        line_no,
                        "step `%s` retries a test command; do not retry a test failure "
                        "with a broad retry" % label,
                        repo_name,
                    )
                )
        if is_loop_start:
            loop_depth += 1
        if STEP_DONE_RE.match(text) and loop_depth > 0:
            loop_depth -= 1


def _load_workflow(root, repo_name, findings):
    path = os.path.join(root, *WORKFLOW_REL.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "scheduled adaptive workflow is outside the checkout; its schedule "
                "and test commands cannot be checked",
                repo_name,
            )
        )
        return None, None
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "scheduled adaptive workflow is missing; keep `book-vacua-adaptive.yml` "
                "with a `schedule` trigger so the scheduled request stays retryable",
                repo_name,
            )
        )
        return None, None
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "workflow %s Its scheduled retry guard cannot be checked" % error,
                repo_name,
            )
        )
        return None, None
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - an unreadable workflow must fail loud
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "workflow cannot be parsed (%s). Its scheduled retry guard cannot be "
                "checked" % check_workflows.short_text(error),
                repo_name,
            )
        )
        return None, None
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "%s. Its scheduled retry guard cannot be checked" % problem,
                repo_name,
            )
        )
        return None, None
    data = doc.data if isinstance(doc.data, dict) else {}
    if not _has_schedule(data):
        line = 1
        for index, raw in enumerate(text.splitlines(), 1):
            if TRIGGER_LINE_RE.match(raw):
                line = index
                break
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                line,
                "scheduled adaptive workflow has no `schedule` trigger; keep the schedule "
                "trigger so a transient request failure stays retryable",
                repo_name,
            )
        )
    jobs = data.get("jobs") or {}
    if isinstance(jobs, dict):
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps") or []
            if not isinstance(steps, list):
                continue
            for index, step in enumerate(steps):
                if isinstance(step, dict):
                    _step_hides_test(doc, job_name, index, step, findings, repo_name)
    return text, doc


def _exc_names(handler):
    if handler.type is None:
        return ["bare"]
    names = []

    def collect(node):
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for item in node.elts:
                collect(item)

    collect(handler.type)
    return names or ["unknown"]


def _int_constants(node):
    return {
        item.value
        for item in ast.walk(node)
        if isinstance(item, ast.Constant)
        and isinstance(item.value, int)
        and not isinstance(item.value, bool)
    }


def _transient_names(tree):
    names = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and len(_int_constants(node.value) & TRANSIENT_CODES) >= 2
        ):
            names.add(node.targets[0].id)
    return names


def _always_raises(handler):
    if not handler.body:
        return False
    return isinstance(handler.body[-1], ast.Raise)


def _has_raise(handler):
    return any(isinstance(node, ast.Raise) for node in ast.walk(handler))


def _retry_like(handler, in_loop):
    if any(isinstance(node, ast.Continue) for node in ast.walk(handler)):
        return True
    return in_loop and not _always_raises(handler)


def _checks_transient(handler, transient_names):
    if not _has_raise(handler):
        return False
    if _int_constants(handler) & TRANSIENT_CODES:
        return True
    refs = {
        node.id for node in ast.walk(handler) if isinstance(node, ast.Name)
    }
    return bool(refs & transient_names)


def _automation_findings(rel, tree, repo_name):
    findings = []
    transient_names = _transient_names(tree)

    def visit(node, loop_depth):
        if isinstance(node, (ast.For, ast.While)):
            loop_depth += 1
        if isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            for handler in node.handlers:
                names = _exc_names(handler)
                broad = handler.type is None or any(
                    name in ("Exception", "BaseException") for name in names
                )
                http = any(
                    "HTTPError" in name or "URLError" in name for name in names
                )
                if broad:
                    if not _always_raises(handler):
                        kind = (
                            "a bare `except`"
                            if handler.type is None
                            else "`except %s`" % "/".join(names)
                        )
                        findings.append(
                            finding_tuple(
                                rel,
                                handler.lineno,
                                "broad retry via %s hides a real 4xx or test failure; "
                                "catch only HTTP 429/500/502/503/504 and re-raise other "
                                "errors" % kind,
                                repo_name,
                            )
                        )
                    continue
                if http:
                    retries = _retry_like(handler, loop_depth > 0)
                    if retries or not _always_raises(handler):
                        if not _checks_transient(handler, transient_names):
                            findings.append(
                                finding_tuple(
                                    rel,
                                    handler.lineno,
                                    "broad retry on HTTP errors hides a real 4xx; retry "
                                    "only HTTP 429/500/502/503/504 and re-raise 4xx",
                                    repo_name,
                                )
                            )
        for child in ast.iter_child_nodes(node):
            visit(child, loop_depth)

    visit(tree, 0)
    return findings


def _load_automation(root, repo_name, findings):
    path = os.path.join(root, *AUTOMATION_REL.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                AUTOMATION_REL,
                1,
                "scheduled adaptive automation script is outside the checkout; its retry "
                "handling cannot be checked",
                repo_name,
            )
        )
        return None
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                AUTOMATION_REL,
                1,
                "scheduled adaptive automation script is missing; keep the scheduled "
                "request retryable without a broad retry",
                repo_name,
            )
        )
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeError) as error:
        findings.append(
            finding_tuple(
                AUTOMATION_REL,
                1,
                "scheduled adaptive automation script cannot be read (%s); its retry "
                "handling cannot be checked" % check_workflows.short_text(error, 120),
                repo_name,
            )
        )
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        findings.append(
            finding_tuple(
                AUTOMATION_REL,
                getattr(error, "lineno", 1) or 1,
                "scheduled adaptive automation script cannot be parsed (%s); its retry "
                "handling cannot be checked" % check_workflows.short_text(error, 120),
                repo_name,
            )
        )
        return None
    findings.extend(_automation_findings(AUTOMATION_REL, tree, repo_name))
    return text


def check_findings(root, repo_name=""):
    """Return every P111 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not _applies(root, repo_name):
        return []
    findings = []
    _load_workflow(root, repo_name, findings)
    _load_automation(root, repo_name, findings)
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
        description="Check the scheduled adaptive request keeps its schedule and avoids broad retries (P111, K-62)."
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
