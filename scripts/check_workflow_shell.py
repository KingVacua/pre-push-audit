#!/usr/bin/env python3
"""Reject bash-only `pipefail` in a step that GitHub runs with sh (rule P44).

A job that sets `container:` runs shell steps with `sh -e {0}` unless the step
or job sets `shell: bash`. A `run:` block that starts with `set -o pipefail` or
`set -Eeuo pipefail` stops in sh with `Illegal option -o pipefail` before any
command runs (K-29). The same happens on any runner with an explicit
`shell: sh`.

The checker fails only when the effective shell is sh (step `shell: sh`, job
`defaults.run.shell: sh`, or a container job with no shell override) and the
run block has a `set` command with `pipefail`. Comments, echoes, bash steps,
bash invocations and steps without pipefail pass. Unclear cases are skipped.

Usage:
    python3 scripts/check_workflow_shell.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_shell.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P44 what is wrong and how to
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
from check_workflow_arguments import _run_start_line

RULE = "P44"
CAUSE = "K-29"
CONTRACT = os.path.join("contract", "contract.json")
PIPEFAIL_RE = re.compile(
    r"(?m)(?:^[ \t]*|(?:[;&|()]|\b(?:then|do|else)\b)\s*)set\s+[^\n#]*\bpipefail\b"
)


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
        "clean run. Read the log and fix scripts/check_workflow_shell.py."
        % (RULE, type(error).__name__, check_workflows.short_text(error))
    )


def _display(value, fallback, limit=80):
    return check_workflows.short_text(value, limit) or fallback


def _shell_family(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    first = os.path.basename(text.split(None, 1)[0]).lower()
    if first in ("sh", "dash", "ash"):
        return "sh"
    if first == "bash":
        return "bash"
    return "other"


def _job_default_shell(job):
    defaults = job.get("defaults")
    if isinstance(defaults, dict):
        run = defaults.get("run")
        if isinstance(run, dict):
            shell = run.get("shell")
            if isinstance(shell, str) and shell.strip():
                return shell.strip()
    return None


def _effective_shell(job, step):
    """Return (shell text, source) for a step, or (None, None)."""
    explicit = step.get("shell")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip(), "step `shell: %s`" % explicit.strip()
    default = _job_default_shell(job)
    if default is not None:
        return default, "job `defaults.run.shell: %s`" % default
    if job.get("container"):
        return "sh", "container job default shell (`sh -e {0}`)"
    return None, None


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
                "workflow %s Its shells cannot be checked." % error,
                repo_name,
            )
        ]
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
        return [
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). Its shells cannot be checked."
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
                "%s. Its shells cannot be checked." % problem,
                repo_name,
            )
        ]
    jobs = doc.data.get("jobs")
    for job_name, index, step, spath in check_workflows.steps_of(doc):
        job = jobs.get(job_name)
        if not isinstance(job, dict):
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        shell, source = _effective_shell(job, step)
        if _shell_family(shell) != "sh":
            continue
        start = _run_start_line(doc, spath)
        step_name = _display(step.get("name"), "unnamed step")
        job_label = _display(job_name, "unnamed job")
        for match in PIPEFAIL_RE.finditer(run):
            offset = run.count("\n", 0, match.start()) + 1
            matched = check_workflows.short_text(
                match.group(0).strip().lstrip(";&|() \t")
            )
            message = (
                "step `%s` in job `%s` runs under `%s` and uses `%s`, which is a "
                "bash option; sh stops with `Illegal option -o pipefail` before "
                "any command runs. Add `shell: bash` to the step (or job) or "
                "remove pipefail (%s)."
                % (step_name, job_label, source, matched, CAUSE)
            )
            findings.append(finding_tuple(rel, start + offset - 1, message, repo_name))
    return findings


def check_findings(root, repo_name=""):
    """Return every P44 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel, 1, "%s Its shells cannot be checked." % problem, repo_name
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
                    "workflow check failed (%s: %s). Its shells cannot be checked."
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
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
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
        description="Check that sh steps do not use the bash-only pipefail option."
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
        return 2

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
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(failed(error))
        print("1 findings")
        return 1
    findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
