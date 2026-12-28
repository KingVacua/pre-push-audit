#!/usr/bin/env python3
"""Reject a workflow step that fails on wall-clock time alone (rule P114, K-151).

K-151: a workflow step or check that compares elapsed wall time with a fixed
budget reported failure when only the shared runner was slow. The same commit
passed on rerun with no code change. A timing-based check must not report
failure when only the runner was slow.

This guard reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout
and checks each `run:` step. It fails when a step measures elapsed wall time
and compares that measurement with a threshold and exits nonzero, returns
nonzero, raises, or asserts on the result. A reviewed exception uses
`# P114 allowed: <reason>` on the comparison line; a marker without a reason
fails too.

A step that only logs elapsed time or prints a warning passes. A step that
fails a real product assertion (exit 1 with no timing comparison) passes.
Malformed YAML is left to P43. Findings name the workflow file, line and K-151.

Usage:
    python3 scripts/check_timing_failure_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/.github/workflows/ci.yml:line: P114 what is
wrong and how to fix it (K-151).`, then a count. Exit 1 when there are findings
or the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P114"
CAUSE = "K-151"
MARKER = "# P114 allowed:"

TIMING_PATTERNS = (
    re.compile(r"\bSECONDS\b"),
    re.compile(r"\bdate\s+\+%s"),
    re.compile(r"\bdate\s+\+%N"),
    re.compile(r"\btime\.(?:monotonic|perf_counter|process_time|time)(?:_ns)?\s*\("),
    re.compile(r"\b(?:Time|OS)\.get_ticks_(?:msec|usec)\s*\("),
    re.compile(r"\bclock_gettime\s*\("),
)
TIMING_NAME_RE = re.compile(
    r"\b(?:elapsed|duration|seconds|secs|took|delta|difference|wall|runtime)\b",
    re.I,
)
TIMING_VAR_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)")
COMPARE_RE = re.compile(
    r"(?:-gt|-ge|\bgt\b|\bge\b|>=|>)\s*\$?\{?\s*\d",
    re.I,
)
FAILURE_RE = re.compile(
    r"(?:\bexit\s+[1-9]\d*\b|\breturn\s+[1-9]\d*\b|"
    r"\bsys\.exit\(\s*[1-9]\d*\s*\)|\braise\s+(?:SystemExit|AssertionError)\b|"
    r"\bassert\b|quit\(\s*[1-9]\d*\s*\)|push_error\s*\()"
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
        "clean run. Read the log and fix scripts/check_timing_failure_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _has_timing_measurement(line):
    return any(pattern.search(line) for pattern in TIMING_PATTERNS)


def _timing_variables(lines):
    variables = set()
    changed = True
    while changed:
        changed = False
        for line in lines:
            if _has_timing_measurement(line):
                match = TIMING_VAR_RE.search(line)
                if match and match.group(1) not in variables:
                    variables.add(match.group(1))
                    changed = True
                continue
            match = TIMING_VAR_RE.search(line)
            if not match:
                continue
            name, value = match.group(1), match.group(2)
            if TIMING_NAME_RE.search(name):
                if name not in variables:
                    variables.add(name)
                    changed = True
                continue
            if any(re.search(r"\b%s\b" % re.escape(var), value) for var in variables):
                if name not in variables:
                    variables.add(name)
                    changed = True
    return variables


def _allowed(line_text):
    if MARKER not in line_text:
        return None
    reason = line_text.split(MARKER, 1)[1].strip()
    return bool(reason)


def _is_timing_compare(line, variables):
    if not COMPARE_RE.search(line):
        return False
    if any(re.search(r"\b%s\b" % re.escape(var), line) for var in variables):
        return True
    return bool(TIMING_NAME_RE.search(line))


def _run_failure_line(run_text):
    """Return (local line number, message) for a timing-based failure, or None."""
    lines = run_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    variables = _timing_variables(lines)
    for index, line in enumerate(lines):
        if not _is_timing_compare(line, variables):
            continue
        window = "\n".join(lines[index:index + 7])
        if not FAILURE_RE.search(window):
            continue
        allowed = _allowed(line)
        if allowed is True:
            continue
        if allowed is False:
            return (
                index,
                "P114 allowed marker has no reason; write `# P114 allowed: <reason>`",
            )
        return (
            index,
            "workflow step fails on a wall-clock comparison; do not report failure "
            "when only the runner was slow: keep timing advisory, use an invariant or "
            "injected clock, or mark the reviewed line `# P114 allowed: <reason>`",
        )
    return None


def _findings_for_workflow(text, rel, repo_name):
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception:  # noqa: BLE001 - malformed YAML is left to P43
        return []
    data = doc.data if isinstance(doc.data, dict) else {}
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return []
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    findings = []
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for step_index, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            run_text = step.get("run")
            if not isinstance(run_text, str):
                continue
            result = _run_failure_line(run_text)
            if result is None:
                continue
            local_index, message = result
            run_line = doc.line(("jobs", job_name, "steps", step_index, "run"), 1)
            run_lines = run_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            needle = run_lines[local_index].strip()
            line_no = run_line
            for offset in range(run_line - 1, len(raw_lines)):
                if needle and needle in raw_lines[offset]:
                    line_no = offset + 1
                    break
            if line_no == run_line and local_index:
                line_no = min(run_line + local_index, len(raw_lines))
            findings.append(finding_tuple(rel, line_no, message, repo_name))
    return findings


def _check_workflow(path, rel, repo_name):
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow %s Its timing-based failures cannot be checked" % error,
                repo_name,
            )
        ]
    return _findings_for_workflow(text, rel, repo_name)


def check_findings(root, repo_name=""):
    """Return every P114 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Timing-based failures cannot be checked" % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(path, rel, repo_name))
        except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its timing-based failures cannot "
                    "be checked" % check_workflows.short_text(error),
                    repo_name,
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
    """Return P114 finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


class PlainArgumentParser(argparse.ArgumentParser):
    """Print one plain usage line for bad arguments."""

    def error(self, message):
        print(
            "Error: usage: check_timing_failure_guard.py <repo-root> "
            "[--repo-name owner/name]",
            file=sys.stderr,
        )
        raise SystemExit(2)


def main(argv=None):
    parser = PlainArgumentParser(description="Reject workflow steps that fail on wall-clock time.")
    parser.add_argument("repo", help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.repo)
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
