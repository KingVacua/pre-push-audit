#!/usr/bin/env python3
"""Reject workflow files that GitHub cannot parse or will not start (rule P43).

The checker reads every `.github/workflows/*.yml` file and fails only on two
clear, evidenced shapes:

- a line at column 1 is not a `key:` pair, a comment, a blank line or a YAML
  document marker, so GitHub rejects the workflow with a YAML syntax error
  (K-28);
- the workflow has no `on:` trigger or no `jobs:` mapping with at least one
  job, so GitHub rejects it with `Required property is missing: jobs` or
  `Required property is missing: on` (K-28).

Flow-style root documents are skipped because the workflow reader does not
parse them. The checker does not guess.

Usage:
    python3 scripts/check_workflow_yaml.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_yaml.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P43 what is wrong and how to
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

RULE = "P43"
CAUSE = "K-28"
CONTRACT = os.path.join("contract", "contract.json")
TOP_LEVEL_KEY_RE = re.compile(
    r"""^(?:"[^"]+"|'[^']+'|[A-Za-z0-9_.-]+)\s*:(?:\s|$)"""
)
DOCUMENT_MARKERS = ("---", "...")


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
        "clean run. Read the log and fix scripts/check_workflow_yaml.py."
        % (RULE, type(error).__name__, error)
    )


def _top_level_problem(line):
    """Return the stray top-level text, or None when the line is valid."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if line[:1].isspace():
        return None
    if stripped in DOCUMENT_MARKERS or stripped.startswith(("%YAML", "%TAG")):
        return None
    if TOP_LEVEL_KEY_RE.match(stripped):
        return None
    return stripped


def _is_flow_root(lines):
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        return stripped.startswith(("{", "["))
    return False


def _flow_root_problem(text):
    """Return a plain problem when a flow-style root is malformed."""
    try:
        check_workflows._validate_flow(text.strip(), 1, True)
    except Exception as error:  # noqa: BLE001 - report the syntax problem plainly
        return str(error)
    if text.count("{") != text.count("}") or text.count("[") != text.count("]"):
        return "unbalanced flow-style root on line 1"
    return None


def _check_workflow(root, path, repo_name):
    findings = []
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow %s Its YAML structure cannot be checked (%s)."
                % (error, CAUSE),
                repo_name,
            )
        ]
    lines = text.replace("\r\n", "\n").split("\n")
    if _is_flow_root(lines):
        problem = _flow_root_problem("\n".join(lines))
        if problem:
            return [
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Fix the YAML before it reaches "
                    "main (%s)." % (problem, CAUSE),
                    repo_name,
                )
            ]
        return findings
    parse_lines = list(lines)
    for number, line in enumerate(lines, 1):
        stray = _top_level_problem(line)
        if stray is None:
            continue
        parse_lines[number - 1] = ""
        message = (
            "line %d starts at column 1 with `%s` instead of a `key:` pair; "
            "GitHub rejects the workflow with a YAML syntax error. Put a `#` in "
            "front of a comment or indent content under its key (%s)."
            % (number, check_workflows.short_text(stray, 80), CAUSE)
        )
        findings.append(finding_tuple(rel, number, message, repo_name))
    try:
        doc = check_workflows.load_yaml("\n".join(parse_lines), strict=True)
    except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). Fix the YAML before it reaches "
                "main (%s)." % (check_workflows.short_text(error), CAUSE),
                repo_name,
            )
        )
        return findings
    data = doc.data if isinstance(doc.data, dict) else {}
    if "on" not in data and True not in data:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow has no `on:` trigger; GitHub rejects it with "
                "`Required property is missing: on`. Add the trigger (%s)." % CAUSE,
                repo_name,
            )
        )
    jobs_line = doc.lines.get(("jobs",), 1)
    jobs = data.get("jobs")
    if "jobs" not in data:
        findings.append(
            finding_tuple(
                rel,
                jobs_line,
                "workflow has no `jobs:` mapping; GitHub rejects it with "
                "`Required property is missing: jobs`. Add at least one job (%s)."
                % CAUSE,
                repo_name,
            )
        )
    elif not isinstance(jobs, dict) or not jobs:
        findings.append(
            finding_tuple(
                rel,
                jobs_line,
                "workflow `jobs:` must be a non-empty mapping of job names; "
                "GitHub starts no job without one (%s)." % CAUSE,
                repo_name,
            )
        )
    else:
        problem = check_workflows.workflow_structure_problem(doc)
        if problem:
            findings.append(
                finding_tuple(
                    rel,
                    jobs_line,
                    "%s. Fix the YAML before it reaches main (%s)."
                    % (problem, CAUSE),
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P43 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its YAML structure cannot be checked (%s)." % (problem, CAUSE),
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(root, path, repo_name))
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow check failed (%s: %s). Its YAML structure cannot be "
                    "checked (%s)."
                    % (
                        type(error).__name__,
                        check_workflows.short_text(error),
                        CAUSE,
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
        finding(rel, line, message, repo_name)
        for rel, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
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
        description="Check that workflow YAML is parseable and has a trigger and jobs."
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
        findings = [failed(error)]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
