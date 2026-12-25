#!/usr/bin/env python3
"""Reject wrong or unencoded organizer commit lookups and lost error prints (rule P107).

K-102: the Repository Organizer report live pilot read branch commits with
`GET /repos/{owner}/{repo}/commits/{branch}`. That endpoint returns one commit
object, not a list, and a branch name with `/` in the path also 404s. The
report workflow also ran the organizer inside a bare `$(...)` under `set -e`,
so the shell threw the error line away before the step failed.

This guard checks the files in `KingVacua/pre-push-audit` that carry the
prevention rule: `scripts/organizer_hosts.py`, `.github/workflows/organizer-report.yml`
and `tests/test_repo_organizer.py`. It fails when:

- the host reads commits from `/commits/{branch}` instead of
  `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1`;
- the host does not URL-encode the branch name with
  `urllib.parse.quote(name, safe="")` before the commit lookup;
- the workflow captures the organizer command in a bare `$(...)` or drops the
  print of the captured output before exiting 2;
- the fake-transport test has no branch name with `/`, `#` and `+` or does
  not raise on unexpected URLs.

The guard also fails loud when it cannot read, parse or check one of those
files. Other repositories are skipped.

Usage:
    python3 scripts/check_organizer_commit_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P107 what is wrong and how to
fix it (K-102).`, then a count. Exit 1 when there are findings or the check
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

RULE = "P107"
CAUSE = "K-102"
CANONICAL_REPO = "KingVacua/pre-push-audit"
CONTRACT_REL = "contract/contract.json"
HOSTS_REL = "scripts/organizer_hosts.py"
WORKFLOW_REL = ".github/workflows/organizer-report.yml"
TEST_REL = "tests/test_repo_organizer.py"
COMMIT_QUERY = "/commits?sha=%s&per_page=1"
CAPTURE_RE = re.compile(
    r'^\s*if\s+!\s+(?P<var>[A-Za-z_][A-Za-z0-9_]*)="?\$\((?P<cmd>.*repo_organizer\.py.*)\)"?;\s*then\s*$'
)
PRINT_RE = re.compile(r"\b(?:printf|echo)\b.*\$\{?(?P<var>[A-Za-z_][A-Za-z0-9_]*)\b")
QUOTED_RE = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")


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
        "clean run. Read the log and fix scripts/check_organizer_commit_guard.py (%s)."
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


def _read_text(root, rel, what, repo_name, findings):
    path = os.path.join(root, *rel.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s is outside the checkout; its %s cannot be checked" % (rel, what),
                repo_name,
            )
        )
        return None
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s is missing; its %s cannot be checked" % (rel, what),
                repo_name,
            )
        )
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeError) as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s cannot be read (%s); its %s cannot be checked"
                % (rel, check_workflows.short_text(error, 120), what),
                repo_name,
            )
        )
        return None


def _call_name(node):
    if not isinstance(node, ast.Call):
        return ""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _is_safe_quote(node):
    if _call_name(node) != "quote":
        return False
    for keyword in node.keywords:
        if keyword.arg == "safe":
            return (
                isinstance(keyword.value, ast.Constant)
                and keyword.value.value == ""
            )
    return (
        len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == ""
    )


def _names_in(node):
    return {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}


def _source_text(node, text):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ast.get_source_segment(text, node) or ""
    return ""


def _host_findings(root, repo_name):
    rel = HOSTS_REL
    findings = []
    text = _read_text(root, rel, "organizer commit lookup", repo_name, findings)
    if text is None:
        return findings
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        return [
            finding_tuple(
                rel,
                getattr(error, "lineno", 1) or 1,
                "%s cannot be parsed (%s); its organizer commit lookup cannot be checked"
                % (rel, check_workflows.short_text(error, 120)),
                repo_name,
            )
        ]

    wrong_endpoint = False
    has_valid_query = False
    for node in ast.walk(tree):
        value = _source_text(node, text)
        if "/commits" not in value:
            continue
        if "/commits/" in value or "commits?sha=" not in value:
            wrong_endpoint = True
            findings.append(
                finding_tuple(
                    rel,
                    getattr(node, "lineno", 1) or 1,
                    "organizer host calls the commit endpoint with a path segment; read "
                    "branch commits from `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1`",
                    repo_name,
                )
            )
            continue
        if "per_page=1" in value:
            has_valid_query = True
    if not has_valid_query and not wrong_endpoint:
        findings.append(
            finding_tuple(
                rel,
                1,
                "organizer host has no `GET /repos/{owner}/{repo}/commits?sha=<branch>&per_page=1` "
                "branch commit list lookup",
                repo_name,
            )
        )

    quote_calls = [
        node for node in ast.walk(tree) if _call_name(node) == "quote"
    ]
    if not quote_calls:
        findings.append(
            finding_tuple(
                rel,
                1,
                "organizer host does not URL-encode the branch name with "
                '`urllib.parse.quote(name, safe="")`',
                repo_name,
            )
        )
    elif not any(_is_safe_quote(node) for node in quote_calls):
        findings.append(
            finding_tuple(
                rel,
                quote_calls[0].lineno,
                "organizer host URL-encodes the branch without `safe=\"\"`; use "
                '`urllib.parse.quote(name, safe="")`',
                repo_name,
            )
        )

    quoted_vars = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _is_safe_quote(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    quoted_vars.add(target.id)
        elif isinstance(node, ast.AnnAssign) and _is_safe_quote(node.value):
            if isinstance(node.target, ast.Name):
                quoted_vars.add(node.target.id)

    commit_calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or len(node.args) < 2:
            continue
        if any(
            isinstance(item, ast.Constant)
            and isinstance(item.value, str)
            and "/commits?sha=" in item.value
            for item in ast.walk(node.args[1])
        ):
            commit_calls.append(node)
    for call in commit_calls:
        url_node = call.args[1]
        safe_direct = any(
            _is_safe_quote(item) for item in ast.walk(url_node) if isinstance(item, ast.Call)
        )
        if _names_in(url_node) & quoted_vars or safe_direct:
            continue
        findings.append(
            finding_tuple(
                rel,
                getattr(call, "lineno", 1) or 1,
                "organizer host passes a raw branch name to the commit lookup; use the "
                "value from `urllib.parse.quote(name, safe=\"\")`",
                repo_name,
            )
        )
    return findings


def _workflow_findings(root, repo_name):
    rel = WORKFLOW_REL
    findings = []
    path = os.path.join(root, *rel.split("/"))
    if not _inside(root, path):
        return [
            finding_tuple(
                rel,
                1,
                "%s is outside the checkout; its organizer error print path cannot be checked"
                % rel,
                repo_name,
            )
        ]
    if not os.path.isfile(path):
        return [
            finding_tuple(
                rel,
                1,
                "%s is missing; its organizer error print path cannot be checked" % rel,
                repo_name,
            )
        ]
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow %s Its organizer error print path cannot be checked"
                % error,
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
                "workflow cannot be parsed (%s). Its organizer error print path cannot be checked"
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
                "%s. Its organizer error print path cannot be checked" % problem,
                repo_name,
            )
        ]

    jobs = doc.data.get("jobs") or {}
    saw_organizer = False
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or step.get("uses"):
                continue
            run = check_workflows.run_text(step)
            if not run or "repo_organizer.py" not in run:
                continue
            spath = ("jobs", job_name, "steps", index)
            start = _run_start_line(doc, spath)
            lines = run.splitlines()
            for offset, line in enumerate(lines):
                if "repo_organizer.py" not in line:
                    continue
                saw_organizer = True
                line_no = start + offset
                match = CAPTURE_RE.match(line)
                if not match:
                    if "$(" in line:
                        findings.append(
                            finding_tuple(
                                rel,
                                line_no,
                                "workflow runs `scripts/repo_organizer.py` in a bare `$(...)` under "
                                "`set -e`, which throws away its error line; capture it with "
                                "`if ! output=$(...); then printf '%s\\n' \"$output\"; exit 2; fi`",
                                repo_name,
                            )
                        )
                    else:
                        findings.append(
                            finding_tuple(
                                rel,
                                line_no,
                                "workflow does not capture `scripts/repo_organizer.py` with "
                                "`if ! output=$(...); then printf '%s\\n' \"$output\"; exit 2; fi`",
                                repo_name,
                            )
                        )
                    continue
                var = match.group("var")
                block = []
                for after in lines[offset + 1:]:
                    stripped = after.strip()
                    if stripped == "fi" or stripped.startswith("fi "):
                        break
                    block.append(after)
                print_index = None
                exit_index = None
                for block_index, after in enumerate(block):
                    print_match = PRINT_RE.search(after)
                    if (
                        print_index is None
                        and print_match
                        and print_match.group("var") == var
                    ):
                        print_index = block_index
                    if exit_index is None and re.match(r"^\s*exit\s+\d+\s*$", after):
                        exit_index = block_index
                if print_index is None or exit_index is None or exit_index < print_index:
                    findings.append(
                        finding_tuple(
                            rel,
                            line_no,
                            "workflow captures organizer output in `$%s` but drops the error print "
                            "path; print \"$%s\" before exiting 2" % (var, var),
                            repo_name,
                        )
                    )
    if not saw_organizer:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow does not run `scripts/repo_organizer.py`; the organizer report cannot "
                "show its error line",
                repo_name,
            )
        )
    return findings


def _test_findings(root, repo_name):
    rel = TEST_REL
    findings = []
    text = _read_text(root, rel, "fake-transport branch test", repo_name, findings)
    if text is None:
        return findings
    special_branch = None
    for line_no, line in enumerate(text.splitlines(), 1):
        for match in QUOTED_RE.finditer(line):
            value = match.group(1) if match.group(1) is not None else match.group(2)
            if "/" in value and "#" in value and "+" in value:
                special_branch = (line_no, value)
                break
        if special_branch:
            break
    if special_branch is None:
        findings.append(
            finding_tuple(
                rel,
                1,
                "fake-transport test has no branch name with `/`, `#` and `+`; add one such "
                "branch so a wrong endpoint or raw path segment fails in CI",
                repo_name,
            )
        )
    if "unexpected URL" not in text:
        findings.append(
            finding_tuple(
                rel,
                1,
                "fake-transport test must raise on unexpected URLs (include `unexpected URL`)",
                repo_name,
            )
        )
    if special_branch is not None and "%2B" not in text:
        findings.append(
            finding_tuple(
                rel,
                special_branch[0],
                "fake-transport test must assert the URL-encoded `+` as `%2B` for branch `%s`"
                % special_branch[1],
                repo_name,
            )
        )
    return findings


def check_findings(root, repo_name=""):
    """Return every P107 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root, repo_name):
        return []
    findings = []
    for checker in (_host_findings, _workflow_findings, _test_findings):
        try:
            findings.extend(checker(root, repo_name))
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
            findings.append(
                finding_tuple(
                    "checker",
                    1,
                    "%s failed (%s: %s); the organizer commit lookup cannot be checked"
                    % (
                        checker.__name__,
                        type(error).__name__,
                        check_workflows.short_text(error),
                    ),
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
        description="Check the organizer commit lookup and error print path (P107, K-102)."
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
