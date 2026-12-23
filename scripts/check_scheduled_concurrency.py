#!/usr/bin/env python3
"""Find scheduled workflows whose concurrency group has no ref (rule P78, K-92).

A scheduled workflow that also has `workflow_dispatch` or `push` can run on a
branch as well as on the default branch. When its `concurrency.group` is a
fixed name with no ref such as `github.ref`, the branch run and the scheduled
run share one queue: GitHub keeps one run waiting behind the other, and a new
pending run replaces an older pending run. The safe key names the ref, for
example `${{ github.workflow }}-${{ github.ref }}`.

Rule P78 reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout.
For every workflow whose triggers include `schedule`, it reports a finding
when:

1. the workflow has a workflow-level `concurrency` block with a `group`; and
2. the group has no ref key such as `github.ref`, `github.ref_name`,
   `github.head_ref` or `github.base_ref`.

A workflow with no `concurrency:` block is left to P13. The exact group
`status-writers-main` is accepted because P29 requires it for scheduled
writers to `main`, and `.github/workflows/self-check.yml` is accepted because
P64 and the P22 template set its group. Malformed YAML is left to P43.

Usage:
    python3 scripts/check_scheduled_concurrency.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_scheduled_concurrency.py <repo-root> --clones clones

Output: one line per finding, `repo/file.yml:line: P78 workflow `schedule`
concurrency group line `group: ...` has no ref key and how to fix it (K-92).`,
then a count. Exit 1 when there are findings or the check itself fails, 0 when
clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P78"
CAUSE = "K-92"
CONTRACT = os.path.join("contract", "contract.json")
REF_KEY_RE = re.compile(r"\bgithub\.(?:ref|ref_name|head_ref|base_ref)\b")
EXEMPT_GROUPS = ("status-writers-main",)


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
        "clean run. Read the log and fix scripts/check_scheduled_concurrency.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _events(value):
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str)}
    if isinstance(value, dict):
        return {str(key) for key in value}
    return set()


def _group_text(node):
    if isinstance(node, dict):
        value = node.get("group")
    elif isinstance(node, str):
        value = node
    else:
        return ""
    return "" if value is None else str(value).strip()


def _is_self_check(rel):
    clean = rel.replace("\\", "/")
    return clean == ".github/workflows/self-check.yml" or clean.endswith(
        "/.github/workflows/self-check.yml"
    )


def _findings_for_workflow(doc, rel, repo_name):
    data = doc.data if isinstance(doc.data, dict) else {}
    if "schedule" not in _events(data.get("on")):
        return []
    concurrency = data.get("concurrency")
    if concurrency is None:
        return []
    group = _group_text(concurrency)
    if not group:
        return []
    if _is_self_check(rel) or group in EXEMPT_GROUPS:
        return []
    if REF_KEY_RE.search(group):
        return []
    line = doc.line(("concurrency", "group"), doc.line(("concurrency",), 1))
    message = (
        "workflow `schedule` concurrency group line `group: %s` has no ref key; "
        "add `${{ github.ref }}` so a branch dispatch or push does not share the "
        "scheduled run queue" % check_workflows.short_text(group, 160)
    )
    return [finding_tuple(rel, line, message, repo_name)]


def _check_workflow(path, rel, repo_name):
    text = check_workflows.read_workflow_file(path)
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception:
        # Malformed YAML is left to P43.
        return []
    return _findings_for_workflow(doc, rel, repo_name)


def check_findings(root, repo_name=""):
    """Return every P78 finding in one checkout as tuples for check_all.py."""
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
                "%s Scheduled concurrency cannot be checked" % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(path, rel, repo_name))
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s Scheduled concurrency cannot be checked" % error,
                    repo_name,
                )
            )
        except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Scheduled concurrency cannot be checked"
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
        description="Find scheduled workflows whose concurrency group has no ref (P78, K-92)."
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
                "Read the log and fix scripts/check_scheduled_concurrency.py."
                % (type(error).__name__, check_workflows.short_text(error)),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
