#!/usr/bin/env python3
"""Reject new temporary apply/import workflow names on the default branch (rule P56).

A `.github/workflows/*.yml` or `*.yaml` file whose name starts with `apply-`,
`__apply-`, `import-` or `__red_runs_import` is a temporary apply/import helper
and must not sit on the default branch. The rule fails it unless
`.github/workflow-name-allowlist.txt` lists the workflow with a one-line
reason. The allowlist is for a live workflow that must keep a matching name;
spent helpers are listed in `docs/WORKFLOW-INVENTORY.md`, not allowlisted.

The allowlist format is one line per exception:

    .github/workflows/<file>.yml | <one-line reason>

Blank lines and lines starting with `#` are ignored. A stale entry that matches
no workflow, an entry with no reason, an entry for a workflow whose name does
not need an exception, and a duplicate entry all fail P56 (K-72).

Usage:
    python3 scripts/check_workflow_names.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_names.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P56 what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import sys

import workflow_text as check_workflows

RULE = "P56"
CAUSE = "K-72"
ALLOWLIST_FILE = ".github/workflow-name-allowlist.txt"
WORKFLOW_DIR = ".github/workflows"
TEMP_PREFIXES = ("__red_runs_import", "__apply-", "apply-", "import-")
INVENTORY = "docs/WORKFLOW-INVENTORY.md"
CONTRACT = os.path.join("contract", "contract.json")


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
        "clean run. Read the log and fix scripts/check_workflow_names.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


def _prefix_for(name):
    lowered = name.lower()
    for prefix in TEMP_PREFIXES:
        if lowered.startswith(prefix):
            return prefix
    return None


def _normalize_target(raw):
    target = raw.strip().replace("\\", "/")
    if not target:
        return None
    if target.startswith(WORKFLOW_DIR + "/"):
        rel = target
    elif "/" not in target:
        rel = WORKFLOW_DIR + "/" + target
    else:
        return None
    rel = os.path.normpath(rel).replace(os.sep, "/")
    if not rel.startswith(WORKFLOW_DIR + "/") or rel.count("/") != 2:
        return None
    if not rel.endswith((".yml", ".yaml")):
        return None
    name = rel.rsplit("/", 1)[-1]
    if not name or name.startswith("."):
        return None
    return rel


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def read_allowlist(root, repo_name):
    """Read the P56 allowlist and return (entries, findings)."""
    rel = ALLOWLIST_FILE
    path = os.path.join(root, *ALLOWLIST_FILE.split("/"))
    if not os.path.lexists(path):
        return [], []
    if not _inside(root, path):
        return [], [
            finding_tuple(
                rel,
                1,
                "allowlist is a symlink or resolves outside the repository; refusing "
                "to read it",
                repo_name,
            )
        ]
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [], [
            finding_tuple(
                rel,
                1,
                "allowlist %s Its entries cannot be checked" % error,
                repo_name,
            )
        ]
    entries = []
    findings = []
    seen = set()
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 2:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "allowlist line must be `<file> | <one-line reason>`, so the "
                    "exception names the workflow and the reason",
                    repo_name,
                )
            )
            continue
        target = _normalize_target(parts[0])
        reason = parts[1]
        if not target or not reason:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "allowlist line must name a workflow under `.github/workflows/` "
                    "and give a one-line reason. Write `<file> | <reason>`",
                    repo_name,
                )
            )
            continue
        if target in seen:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "allowlist entry for %s is a duplicate. Keep one line per workflow"
                    % target,
                    repo_name,
                )
            )
            continue
        seen.add(target)
        entries.append({"file": target, "reason": reason, "line": number})
    return entries, findings


def check_findings(root, repo_name=""):
    """Return every P56 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow %s Its name cannot be checked" % problem.rstrip("."),
                repo_name,
            )
        )
    known = {}
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        known[rel] = os.path.basename(path)

    entries, allow_findings = read_allowlist(root, repo_name)
    findings.extend(allow_findings)
    allowed = set()
    for entry in entries:
        target = entry["file"]
        if target not in known:
            findings.append(
                finding_tuple(
                    ALLOWLIST_FILE,
                    entry["line"],
                    "allowlist entry for %s matches no workflow file. Remove the stale "
                    "entry" % target,
                    repo_name,
                )
            )
            continue
        prefix = _prefix_for(known[target])
        if prefix is None:
            findings.append(
                finding_tuple(
                    ALLOWLIST_FILE,
                    entry["line"],
                    "allowlist entry for %s is not needed because the name has no "
                    "temporary apply/import prefix. Remove it" % target,
                    repo_name,
                )
            )
            continue
        allowed.add(target)

    for rel in sorted(known):
        prefix = _prefix_for(known[rel])
        if prefix is None or rel in allowed:
            continue
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow file name starts with `%s`; temporary apply and import "
                "workflows must not be added to the default branch. Remove or rename "
                "the file; add it to `%s` with a one-line reason only when a live "
                "workflow must keep the name. See `%s`"
                % (prefix, ALLOWLIST_FILE, INVENTORY),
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
        description="Check that workflow names do not add temporary apply/import helpers (%s)."
        % RULE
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
            "Read the log and fix scripts/check_workflow_names.py (%s)."
            % (type(error).__name__, error, CAUSE),
        )
    if failed_finding is not None:
        findings = [failed_finding]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
