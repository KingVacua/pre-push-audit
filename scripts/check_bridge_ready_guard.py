#!/usr/bin/env python3
"""Reject a bridge smoke test that runs before the bridge reports ready (P112, K-61).

K-61: the BOOK-VACUA bridge smoke workflow in `KingVacua/VacuaInterval` failed
with `RuntimeError: Readiness not reported ready` from `smoke.py`. The smoke
script did not wait on the readiness endpoint, and the failure message did not
include the HTTP response code or body. The prevention rule is to start the
bridge, wait for `/readyz` to return HTTP 200 with JSON status `ready` before
running the MCP smoke probe, and include the response code/body when readiness
fails.

This guard reads a target repository checkout by path and checks its bridge
workflow, smoke script and server. It fails when:

- the workflow runs `smoke.py` without an earlier `bridge_core.py` step in the
  same job, or runs `smoke.py` before `bridge_core.py`;
- the smoke script does not start the bridge, has no bounded startup wait loop
  before the readiness request, calls `/readyz` only after the MCP probe, or
  does not require both HTTP 200 and JSON status `ready` from `/readyz`;
- the smoke readiness guard does not raise before the probe, or does not read
  both the response status code and the JSON body;
- the bridge server has no `/readyz` route, or does not return HTTP 200 with
  `ready` only when readiness passes and a non-200 status with `not_ready`
  otherwise.

A repository without either bridge file and not named
`KingVacua/VacuaInterval` is skipped. Missing files on the canonical
repository, and unreadable, malformed or structurally broken files, fail loud.
The guard never edits the target repository.

Usage:
    python3 scripts/check_bridge_ready_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P112 what is wrong and how to
fix it (K-61).`, then a count. Exit 1 when there are findings or the check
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

RULE = "P112"
CAUSE = "K-61"
CANONICAL_REPO = "KingVacua/VacuaInterval"
WORKFLOW_REL = ".github/workflows/book-vacua-bridge-tests.yml"
SMOKE_REL = "projects/BOOK-VACUA/bridge/smoke.py"
SERVER_REL = "projects/BOOK-VACUA/bridge/server.py"

LOOP_LINE_RE = re.compile(r"^\s*(?:for|while)\b")
CODE_CHECK_RE = re.compile(
    r"status_code\s*(?:==|!=)\s*200|200\s*(?:==|!=)\s*[A-Za-z_][\w.]*\.status_code"
)
STATUS_CHECK_RE = re.compile(
    r"\[\s*['\"]status['\"]\s*\]\s*(?:==|!=)\s*['\"]ready['\"]|"
    r"\.get\(\s*['\"]status['\"]\s*\)\s*(?:==|!=)\s*['\"]ready['\"]"
)
RAISE_READY_RE = re.compile(r"\braise\s+RuntimeError\s*\(\s*[fFrRbB]?['\"]")
SERVER_READY_RE = re.compile(
    r"['\"]ready['\"]\s+if\s+[A-Za-z_]\w*\s+else\s+['\"]not_ready['\"]"
)
SERVER_CODE_RE = re.compile(r"200\s+if\s+[A-Za-z_]\w*\s+else\s+503")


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
        "clean run. Read the log and fix scripts/check_bridge_ready_guard.py (%s)."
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
    for rel in (WORKFLOW_REL, SMOKE_REL, SERVER_REL):
        path = os.path.join(root, *rel.split("/"))
        if os.path.isfile(path):
            return True
    return False


def _step_label(step, index):
    return str(step.get("name") or step.get("uses") or "step %d" % (index + 1))


def _step_runs(step, filename):
    run = check_workflows.run_text(step)
    return bool(run) and filename in run


def _workflow_findings(doc, repo_name):
    findings = []
    data = doc.data if isinstance(doc.data, dict) else {}
    jobs = data.get("jobs") or {}
    if not isinstance(jobs, dict):
        return findings
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps") or []
        if not isinstance(steps, list):
            continue
        smoke_index = None
        bridge_index = None
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            if smoke_index is None and _step_runs(step, "smoke.py"):
                smoke_index = index
            if bridge_index is None and _step_runs(step, "bridge_core.py"):
                bridge_index = index
        if smoke_index is None:
            continue
        smoke_step = steps[smoke_index]
        start = _run_start_line(doc, ("jobs", job_name, "steps", smoke_index))
        line = doc.line(("jobs", job_name, "steps", smoke_index), start)
        label = _step_label(smoke_step, smoke_index)
        if bridge_index is None:
            findings.append(
                finding_tuple(
                    WORKFLOW_REL,
                    line,
                    "job `%s` runs `smoke.py` with no earlier `bridge_core.py` step; "
                    "build the bridge snapshot before the readiness smoke test"
                    % job_name,
                    repo_name,
                )
            )
        elif bridge_index > smoke_index:
            findings.append(
                finding_tuple(
                    WORKFLOW_REL,
                    line,
                    "job `%s` step `%s` runs `smoke.py` before `bridge_core.py`; "
                    "build the bridge snapshot before the readiness smoke test"
                    % (job_name, label),
                    repo_name,
                )
            )
    return findings


def _load_workflow(root, repo_name, findings):
    path = os.path.join(root, *WORKFLOW_REL.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "bridge smoke workflow is outside the checkout; its readiness order "
                "cannot be checked",
                repo_name,
            )
        )
        return None
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "bridge smoke workflow is missing; keep `book-vacua-bridge-tests.yml` "
                "with `bridge_core.py` before `smoke.py`",
                repo_name,
            )
        )
        return None
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "workflow %s Its bridge readiness guard cannot be checked" % error,
                repo_name,
            )
        )
        return None
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - an unreadable workflow must fail loud
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "workflow cannot be parsed (%s). Its bridge readiness guard cannot be "
                "checked" % check_workflows.short_text(error),
                repo_name,
            )
        )
        return None
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                1,
                "%s. Its bridge readiness guard cannot be checked" % problem,
                repo_name,
            )
        )
        return None
    findings.extend(_workflow_findings(doc, repo_name))
    return text


def _contains_string(node, needle):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return needle in node.value
    if isinstance(node, ast.BinOp):
        return _contains_string(node.left, needle) or _contains_string(
            node.right, needle
        )
    return False


def _ready_call_lines(tree):
    lines = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and _contains_string(node.args[0], "/readyz")
        ):
            lines.append(node.lineno)
    return sorted(lines)


def _probe_call_lines(tree):
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "probe":
            lines.append(node.lineno)
        elif isinstance(func, ast.Attribute) and func.attr == "probe":
            lines.append(node.lineno)
    return sorted(lines)


def _has_wait_before(lines, ready_line):
    for index in range(max(0, ready_line - 1)):
        if not LOOP_LINE_RE.match(lines[index]):
            continue
        window = "\n".join(lines[index:ready_line])
        if "client.get" in window and "sleep(" in window:
            return True
    return False


def _smoke_findings(text, tree, repo_name):
    findings = []
    lines = text.splitlines()
    ready_lines = _ready_call_lines(tree)
    probe_lines = _probe_call_lines(tree)
    if not ready_lines:
        findings.append(
            finding_tuple(
                SMOKE_REL,
                1,
                "smoke script never calls `/readyz`; wait for readiness HTTP 200 with "
                "status `ready` before the smoke test",
                repo_name,
            )
        )
        return findings
    ready_line = ready_lines[0]
    if not probe_lines:
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "smoke script has no MCP `probe(...)` call after readiness; run the "
                "probe only after `/readyz` reports ready",
                repo_name,
            )
        )
        return findings
    probe_line = probe_lines[0]
    if probe_line < ready_line:
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "smoke script calls the MCP probe before checking `/readyz`; wait for "
                "HTTP 200 with status `ready` before the smoke test",
                repo_name,
            )
        )
        return findings
    before_ready = "\n".join(lines[: ready_line - 1])
    if "uvicorn" not in before_ready and "server:app" not in before_ready and "subprocess.Popen" not in before_ready:
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "smoke script does not start the bridge before checking `/readyz`; "
                "start the bridge and wait for readiness before the smoke test",
                repo_name,
            )
        )
    if not _has_wait_before(lines, ready_line):
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "smoke script has no bounded wait loop before requesting `/readyz`; "
                "wait for readiness HTTP 200 with status `ready` before the smoke test",
                repo_name,
            )
        )
    section = "\n".join(lines[ready_line - 1 : max(ready_line, probe_line - 1)])
    if not CODE_CHECK_RE.search(section):
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "readiness check does not require HTTP status 200 from `/readyz`; "
                "include the response code in the readiness failure message",
                repo_name,
            )
        )
    if not STATUS_CHECK_RE.search(section):
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "readiness check does not require JSON status `ready` from `/readyz`; "
                "include the response body in the readiness failure message",
                repo_name,
            )
        )
    if not RAISE_READY_RE.search(section):
        findings.append(
            finding_tuple(
                SMOKE_REL,
                ready_line,
                "readiness check does not raise a RuntimeError before the probe; fail "
                "with the response code and body when `/readyz` is not ready",
                repo_name,
            )
        )
    return findings


def _server_findings(text, repo_name):
    findings = []
    ready_lines = [
        index
        for index, line in enumerate(text.splitlines(), 1)
        if "/readyz" in line and not line.strip().startswith("#")
    ]
    if not ready_lines:
        findings.append(
            finding_tuple(
                SERVER_REL,
                1,
                "bridge server has no `/readyz` endpoint; return HTTP 200 with status "
                "`ready` only when readiness passes",
                repo_name,
            )
        )
        return findings
    line = ready_lines[0]
    if not SERVER_READY_RE.search(text):
        findings.append(
            finding_tuple(
                SERVER_REL,
                line,
                "bridge server does not return status `ready` only when readiness "
                "passes; return `ready` with HTTP 200 and `not_ready` otherwise",
                repo_name,
            )
        )
    if not SERVER_CODE_RE.search(text):
        findings.append(
            finding_tuple(
                SERVER_REL,
                line,
                "bridge server does not return HTTP 200 only when readiness passes; "
                "return 503 with `not_ready` otherwise",
                repo_name,
            )
        )
    return findings


def _load_python(root, rel, kind, repo_name, findings):
    path = os.path.join(root, *rel.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s is outside the checkout; its bridge readiness behavior cannot be "
                "checked" % kind,
                repo_name,
            )
        )
        return None, None
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s is missing; keep the bridge readiness check and its response "
                "diagnostics" % kind,
                repo_name,
            )
        )
        return None, None
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeError) as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s cannot be read (%s); its bridge readiness behavior cannot be "
                "checked" % (kind, check_workflows.short_text(error, 120)),
                repo_name,
            )
        )
        return None, None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        findings.append(
            finding_tuple(
                rel,
                getattr(error, "lineno", 1) or 1,
                "%s cannot be parsed (%s); its bridge readiness behavior cannot be "
                "checked" % (kind, check_workflows.short_text(error, 120)),
                repo_name,
            )
        )
        return None, None
    return text, tree


def check_findings(root, repo_name=""):
    """Return every P112 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not _applies(root, repo_name):
        return []
    findings = []
    _load_workflow(root, repo_name, findings)
    smoke_text, smoke_tree = _load_python(
        root, SMOKE_REL, "bridge smoke script", repo_name, findings
    )
    if smoke_tree is not None:
        findings.extend(_smoke_findings(smoke_text, smoke_tree, repo_name))
    server_text, _server_tree = _load_python(
        root, SERVER_REL, "bridge server", repo_name, findings
    )
    if server_text is not None:
        findings.extend(_server_findings(server_text, repo_name))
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
        description="Check the bridge smoke test waits for readiness HTTP 200 with status ready (P112, K-61)."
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
