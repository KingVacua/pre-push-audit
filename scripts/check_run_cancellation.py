#!/usr/bin/env python3
"""Find workflow runs that can cancel each other on the same ref (rule P74, K-90).

K-90 was a merge commit that looked red after a duplicate push event cancelled
the older run: `concurrency.group` was keyed only on `github.ref`, and
`cancel-in-progress: true` let a duplicate run cancel the attempt that was
already running for that commit. A merge or healer that waits on the check sees
`cancelled`, not a real failure.

Rule P74 reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout.
For every workflow-level or job-level `concurrency` block it reports a finding
when:

1. `cancel-in-progress` is true (a boolean or the text `true`); and
2. `group` is keyed on a ref such as `github.ref`, `github.ref_name`,
   `github.head_ref` or `github.base_ref`; and
3. `group` has no commit id such as `github.sha`,
   `github.event.pull_request.head.sha` or `github.event.workflow_run.head_sha`.

A commit id in the key means a new commit never cancels a run for an older
commit, and only a duplicate run for the same commit can replace the older
attempt. A non-cancelling value (`false` or an expression) passes, as does a
group key that is not keyed on a ref or already carries a commit id. Malformed
YAML is left to P43.

Usage:
    python3 scripts/check_run_cancellation.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_run_cancellation.py <repo-root> --clones clones

Output: one line per finding, `repo/file.yml:line: P74 job or workflow, group
line and fix (K-90).`, then a count. Exit 1 when there are findings or the
check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P74"
CAUSE = "K-90"
CONTRACT = os.path.join("contract", "contract.json")

REF_KEY_RE = re.compile(r"\bgithub\.(?:ref|ref_name|head_ref|base_ref)\b")
COMMIT_TOKENS = (
    "github.sha",
    "github.event.after",
    "github.event.pull_request.head.sha",
    "github.event.pull_request.base.sha",
    "github.event.pull_request.merge_commit_sha",
    "github.event.workflow_run.head_sha",
    "github.event.workflow_run.head_commit.id",
    "github.event.head_commit.id",
)
COMMIT_ID_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(token) for token in COMMIT_TOKENS) + r")\b"
)
EXAMPLE_GROUP = "${{ github.workflow }}-${{ github.ref }}-${{ github.sha }}"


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
        "clean run. Read the log and fix scripts/check_run_cancellation.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _cancel_is_true(value):
    if value is True:
        return True
    if value is None:
        return False
    text = str(value).strip().strip("\"'").strip().lower()
    return text == "true"


def _group_text(value):
    return "" if value is None else str(value).strip()


def _findings_for_block(doc, rel, path, owner, block, repo_name):
    if not isinstance(block, dict):
        return []
    if not _cancel_is_true(block.get("cancel-in-progress")):
        return []
    group = _group_text(block.get("group"))
    if not group:
        return []
    if not REF_KEY_RE.search(group):
        return []
    if COMMIT_ID_RE.search(group):
        return []
    line = doc.line(tuple(path) + ("group",), doc.line(tuple(path), 1))
    message = (
        "%s concurrency group line `group: %s` uses a ref key with no commit id "
        "and cancel-in-progress: true; add the commit id to the key, for example "
        "`%s`" % (owner, check_workflows.short_text(group, 160), EXAMPLE_GROUP)
    )
    return [finding_tuple(rel, line, message, repo_name)]


def _check_workflow(root, path, rel, repo_name):
    text = check_workflows.read_workflow_file(path)
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception:
        # Malformed YAML is left to P43.
        return []
    data = doc.data if isinstance(doc.data, dict) else {}
    findings = []
    findings.extend(
        _findings_for_block(
            doc, rel, ("concurrency",), "workflow", data.get("concurrency"), repo_name
        )
    )
    jobs = data.get("jobs")
    if isinstance(jobs, dict):
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            findings.extend(
                _findings_for_block(
                    doc,
                    rel,
                    ("jobs", job_name, "concurrency"),
                    "job `%s`" % job_name,
                    job.get("concurrency"),
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P74 finding in one checkout as tuples for check_all.py."""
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
                "%s Run cancellation cannot be checked" % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(root, path, rel, repo_name))
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s Run cancellation cannot be checked" % error,
                    repo_name,
                )
            )
        except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Run cancellation cannot be checked"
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
    """Return finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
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
        description="Find concurrency blocks that cancel runs on a ref key (P74, K-90)."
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
        findings = [
            (
                "checker",
                1,
                RULE,
                "the check itself failed (%s: %s). A run that fails is not a clean run. "
                "Read the log and fix scripts/check_run_cancellation.py."
                % (type(error).__name__, check_workflows.short_text(error)),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
