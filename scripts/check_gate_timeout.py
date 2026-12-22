#!/usr/bin/env python3
"""Reject a CI gate job that can outrun its own timeout or rerun tests nested.

Rule P66 (`CI-GATE-TIMEOUT-AND-NESTED-E2E`, cause K-86) checks two things in a
repository that has the full gate script `scripts/check_all.py`:

1. A workflow job that runs the full gate must give itself enough time. The job
   `timeout-minutes` must be at least 20 minutes and must be strictly larger
   than the gate's own rule timeout (`RULE_TIMEOUT` or `DEFAULT_RULE_TIMEOUT`
   in `scripts/check_all.py`). A gate job is a job that runs
   `scripts/check_all.py`, a job that runs `scripts/write_status.py` with
   `STATUS_INCLUDE_TESTS: '1'`, or a job that runs
   `hooks/pre-push-audit.sh --check` when the repository has a nested
   end-to-end test that runs `scripts/check_all.py`.

2. An end-to-end test (`*end_to_end*.py` or `*e2e*.py` under `tests/`) that
   invokes `scripts/check_all.py` must pass `CHECK_ALL_SKIP_TESTS=1` to the
   inner run. Without the marker the inner gate re-runs the full test suite
   inside the copy and can hide a real failure behind a killed job.

Repositories without `scripts/check_all.py` are skipped, so the other contract
repositories pass cleanly. Malformed workflow files are left to P43.

Usage:
    python3 scripts/check_gate_timeout.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_gate_timeout.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P66 what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P66"
CAUSE = "K-86"
RULE_NAME = "CI-GATE-TIMEOUT-AND-NESTED-E2E"
GATE_MIN_TIMEOUT_MINUTES = 20
GATE_SCRIPT = os.path.join("scripts", "check_all.py")
CONTRACT = os.path.join("contract", "contract.json")
TIMEOUT_RE = re.compile(
    r"(?m)^(?P<name>(?:DEFAULT_)?RULE_TIMEOUT)\s*=\s*(?P<value>[0-9]+(?:\.[0-9]+)?)\s*$"
)
E2E_NAME_RE = re.compile(r"(?:^|_)(?:e2e|end_to_end)(?:_|$)", re.I)
CHECK_ALL_RE = re.compile(r"(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9_.@+/-]+/)?check_all\.py\b")
SKIP_MARKER_RE = re.compile(
    r"CHECK_ALL_SKIP_TESTS[\"']?\s*\]?\s*(?:=|:)\s*[\"']1[\"']"
)
MAX_TEST_BYTES = 2 * 1024 * 1024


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
        "clean run. Read the log and fix scripts/check_gate_timeout.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _read_text(path, limit=None):
    with open(path, "rb") as handle:
        raw = handle.read(limit + 1 if limit else None)
    if limit is not None and len(raw) > limit:
        return None
    return raw.decode("utf-8")


def _gate_rule_timeout(root):
    """Return the gate's own rule timeout in seconds, or None."""
    path = os.path.join(root, GATE_SCRIPT)
    if not os.path.isfile(path) or not _inside(root, path):
        return None
    try:
        text = _read_text(path)
    except (OSError, UnicodeError):
        return None
    values = {}
    for match in TIMEOUT_RE.finditer(text):
        try:
            values[match.group("name")] = float(match.group("value"))
        except ValueError:
            continue
    if "RULE_TIMEOUT" in values:
        return values["RULE_TIMEOUT"]
    return values.get("DEFAULT_RULE_TIMEOUT")


def _e2e_test_findings(root, repo_name):
    """Return (findings, has_nested_e2e_test)."""
    tests_dir = os.path.join(root, "tests")
    findings = []
    nested = False
    if not os.path.isdir(tests_dir) or not _inside(root, tests_dir):
        return findings, nested
    for folder, dirs, files in os.walk(tests_dir):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__"))
        for name in sorted(files):
            if not name.endswith(".py") or not E2E_NAME_RE.search(name[:-3]):
                continue
            path = os.path.join(folder, name)
            if not _inside(root, path):
                continue
            try:
                text = _read_text(path, MAX_TEST_BYTES)
            except (OSError, UnicodeError):
                continue
            if not text:
                continue
            match = CHECK_ALL_RE.search(text)
            if not match:
                continue
            nested = True
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if SKIP_MARKER_RE.search(text):
                continue
            line = text.count("\n", 0, match.start()) + 1
            findings.append(
                finding_tuple(
                    rel,
                    line,
                    "end-to-end test runs the gate nested by calling scripts/check_all.py "
                    "without CHECK_ALL_SKIP_TESTS=1; the inner run repeats the full test "
                    "suite and can outrun the gate job timeout. Set "
                    "CHECK_ALL_SKIP_TESTS=1 for the inner run",
                    repo_name,
                )
            )
    return findings, nested


def _job_env(job, doc):
    env = {}
    top = doc.data.get("env") if isinstance(doc.data, dict) else None
    if isinstance(top, dict):
        env.update(top)
    job_env = job.get("env") if isinstance(job, dict) else None
    if isinstance(job_env, dict):
        env.update(job_env)
    steps = job.get("steps") if isinstance(job, dict) else None
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict) and isinstance(step.get("env"), dict):
                env.update(step["env"])
    return env


def _job_runs_gate(job, doc, has_nested_e2e):
    """Return (runs_gate, gate_line_step) for one job."""
    steps = job.get("steps") if isinstance(job, dict) else None
    if not isinstance(steps, list):
        return False, None
    env = _job_env(job, doc)
    include_tests = str(env.get("STATUS_INCLUDE_TESTS", "")).strip() == "1"
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        lines = [line for line in run.splitlines() if not line.lstrip().startswith("#")]
        cleaned = "\n".join(lines)
        if CHECK_ALL_RE.search(cleaned):
            return True, index
        if "write_status.py" in cleaned and include_tests:
            return True, index
        if has_nested_e2e and "hooks/pre-push-audit.sh" in cleaned and "--check" in cleaned:
            return True, index
    return False, None


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _workflow_findings(root, repo_name, has_nested_e2e, rule_timeout):
    paths, _problems = check_workflows.workflow_scan(root)
    findings = []
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            text = check_workflows.read_workflow_file(path)
            doc = check_workflows.load_yaml(text)
        except Exception:  # noqa: BLE001 - P43 reports parse and read errors
            continue
        if check_workflows.workflow_structure_problem(doc):
            continue
        jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            runs_gate, step_index = _job_runs_gate(job, doc, has_nested_e2e)
            if not runs_gate:
                continue
            raw_timeout = job.get("timeout-minutes")
            timeout = _number(raw_timeout)
            line = doc.line(("jobs", job_name, "timeout-minutes"))
            if "timeout-minutes" not in job:
                line = doc.line(("jobs", job_name))
                findings.append(
                    finding_tuple(
                        rel,
                        line,
                        "gate job '%s' has no timeout-minutes; a full-gate job needs at "
                        "least %d minutes and more than the gate rule timeout"
                        % (job_name, GATE_MIN_TIMEOUT_MINUTES),
                        repo_name,
                    )
                )
                continue
            if timeout is None:
                findings.append(
                    finding_tuple(
                        rel,
                        line,
                        "gate job '%s' has a non-numeric timeout-minutes; give it at "
                        "least %d minutes" % (job_name, GATE_MIN_TIMEOUT_MINUTES),
                        repo_name,
                    )
                )
                continue
            problems = []
            if timeout < GATE_MIN_TIMEOUT_MINUTES:
                problems.append(
                    "it is below the %d-minute minimum for a full-gate job"
                    % GATE_MIN_TIMEOUT_MINUTES
                )
            if rule_timeout is not None and timeout * 60 <= rule_timeout:
                problems.append(
                    "the gate rule timeout is %g minutes, so the job can be killed "
                    "before the gate reports a failure" % (rule_timeout / 60.0)
                )
            if not problems:
                continue
            shown = raw_timeout.strip() if isinstance(raw_timeout, str) else raw_timeout
            findings.append(
                finding_tuple(
                    rel,
                    line,
                    "gate job '%s' has timeout-minutes %s; %s. Raise timeout-minutes"
                    % (job_name, shown, " and ".join(problems)),
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P66 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    rule_timeout = _gate_rule_timeout(root)
    if rule_timeout is None:
        return []
    findings, nested = _e2e_test_findings(root, repo_name)
    findings.extend(_workflow_findings(root, repo_name, nested, rule_timeout))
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
        for rel, line, _rule, message in check_findings(root, repo_name)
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
    parser = check_workflows.PlainArgumentParser(
        description="Check CI gate job timeouts and nested end-to-end gate runs (P66, %s)."
        % RULE_NAME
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
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1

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
        findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        failed_finding = (
            "checker",
            1,
            RULE,
            "the check itself failed (%s: %s). A run that fails is not a clean run. "
            "Read the log and fix scripts/check_gate_timeout.py (%s)."
            % (type(error).__name__, check_workflows.short_text(error, 200), CAUSE),
        )
    if failed_finding is not None:
        findings = [failed_finding]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
