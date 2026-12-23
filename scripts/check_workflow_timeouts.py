#!/usr/bin/env python3
"""Find workflow jobs with no timeout-minutes or a value above 60 (rule P83, K-95).

A job with no `timeout-minutes` runs on GitHub's 360-minute default. One hung
step can then use the daily quota and hide the real break. Every job that runs
steps must cap itself at 60 minutes or less.

Rule P83 reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout
and reports every job that has steps and either:

1. has no `timeout-minutes` value; or
2. sets `timeout-minutes` to a value other than a plain integer from 1 to 60,
   including 0, a negative number, a decimal, a quoted or non-numeric string,
   an expression or a value above 60.

Two kinds of job are skipped:

- a reusable workflow call job (`uses:` and no steps of its own), because its
  jobs are checked in the called workflow file;
- a job guarded with `if: false` (also `if: False`, `if: 'false'`, `if: 0` or
  `if: ${{ false }}`), because it does not run.

A workflow with no jobs has nothing to report. Malformed YAML is left to P43.
The finding names the line of the job id:

    <repo>/.github/workflows/<file>.yml:<line>: P83 job "<job id>" has no timeout-minutes (or is above 60)

Usage:
    python3 scripts/check_workflow_timeouts.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_timeouts.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P83"
CAUSE = "K-95"
CONTRACT = os.path.join("contract", "contract.json")
MAX_TIMEOUT_MINUTES = 60
MESSAGE = 'job "%s" has no timeout-minutes (or is above 60)'
TIMEOUT_LINE_RE = re.compile(
    r"""^(?:"timeout-minutes"|'timeout-minutes'|timeout-minutes)\s*:\s*(.*)$"""
)
DIGITS_RE = re.compile(r"\d+")


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    """One finding as the tuple that check_all.py uses."""
    return (label_of(rel, repo_name), int(line), RULE, message)


def failed(error):
    """One plain line that says the check itself failed."""
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_workflow_timeouts.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _is_disabled(if_value):
    """True when a job `if:` value disables the job."""
    if if_value is False:
        return True
    if if_value is None or if_value is True:
        return False
    text = str(if_value).strip().lower()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    return text in ("false", "0")


def _raw_timeout_value(raw_lines, doc, job_name):
    """Return the plain text after `timeout-minutes:` for one job, or None."""
    path = ("jobs", job_name, "timeout-minutes")
    line = doc.lines.get(path)
    if not line or not (0 < line <= len(raw_lines)):
        return None
    text = check_workflows._strip_comment(raw_lines[line - 1]).strip()
    match = TIMEOUT_LINE_RE.match(text)
    if not match:
        return None
    return match.group(1).strip()


def _timeout_ok(token):
    """True only for a plain integer token from 1 to 60 inclusive."""
    if token is None or not DIGITS_RE.fullmatch(token):
        return False
    return 1 <= int(token) <= MAX_TIMEOUT_MINUTES


def _findings_for_workflow(text, rel, repo_name):
    """Return P83 findings for one workflow file's text."""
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
        if _is_disabled(job.get("if")):
            continue
        uses = job.get("uses")
        if isinstance(uses, str) and uses.strip() and not job.get("steps"):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list) or not steps:
            continue
        if _timeout_ok(_raw_timeout_value(raw_lines, doc, job_name)):
            continue
        line = doc.line(("jobs", job_name), 1)
        findings.append(finding_tuple(rel, line, MESSAGE % job_name, repo_name))
    return findings


def _check_workflow(path, rel, repo_name):
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow %s Its job timeouts cannot be checked" % error,
                repo_name,
            )
        ]
    return _findings_for_workflow(text, rel, repo_name)


def check_findings(root, repo_name=""):
    """Return every P83 finding in one checkout as tuples for check_all.py."""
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
                "%s Job timeouts cannot be checked" % problem,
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
                    "workflow cannot be parsed (%s). Its job timeouts cannot be checked"
                    % check_workflows.short_text(error),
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
    """Return P83 finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def contract_repos(path):
    """Return the sorted `owner/name` list from a contract file."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    return sorted(str(name) for name in repos)


def find_clone(clones, repo_name):
    """Return the checkout path for one repo in a clones folder, or None."""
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
        description="Find workflow jobs with no timeout-minutes or a value above 60 (P83, K-95)."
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
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
