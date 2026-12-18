#!/usr/bin/env python3
"""Reject a Dependabot GitHub Actions config with no manifest to update (rule P51).

Dependabot's `github-actions` updater needs at least one workflow file
(`.github/workflows/*.yml` or `*.yaml`) or a root `action.yml` / `action.yaml`.
When `.github/dependabot.yml` (or `.github/dependabot.yaml`) enables the
`github-actions` ecosystem and the repository has no such file, the updater
fails with `dependency_file_not_found` (K-60).

The checker is narrow: it reads `.github/dependabot.yml` (or `.yaml`) when it
exists, looks only for an `updates:` entry whose `package-ecosystem` is
`github-actions`, and fails only when the repository has no workflow file and
no root action file. Repositories with no Dependabot config, or with a config
that does not list `github-actions`, pass. An unreadable or unparsable config
is skipped when it cannot be decided safely.

Usage:
    python3 scripts/check_dependabot_manifest.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_dependabot_manifest.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

import check_workflows

RULE = "P51"
CAUSE = "K-60"
CONTRACT = os.path.join("contract", "contract.json")
DEPENDABOT_NAMES = ("dependabot.yml", "dependabot.yaml")
ACTION_NAMES = ("action.yml", "action.yaml")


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
        "clean run. Read the log and fix scripts/check_dependabot_manifest.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


def _dependabot_path(root):
    folder = os.path.join(root, ".github")
    for name in DEPENDABOT_NAMES:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return None


def _github_actions_line(path):
    """Return the line of the github-actions entry, or None when absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return None
    try:
        doc = check_workflows.load_yaml(text)
    except Exception:  # noqa: BLE001 - an unreadable config cannot be decided safely
        return None
    data = doc.data if isinstance(doc.data, dict) else {}
    updates = data.get("updates")
    if not isinstance(updates, list):
        return None
    for index, entry in enumerate(updates):
        if not isinstance(entry, dict):
            continue
        ecosystem = entry.get("package-ecosystem")
        if isinstance(ecosystem, str) and ecosystem.strip().lower() == "github-actions":
            return doc.line(
                ("updates", index, "package-ecosystem"),
                default=doc.line(("updates", index), default=1),
            )
    return None


def _has_manifest(root):
    workflows = os.path.join(root, ".github", "workflows")
    if os.path.isdir(workflows):
        try:
            names = os.listdir(workflows)
        except OSError:
            names = []
        for name in names:
            if name.lower().endswith((".yml", ".yaml")):
                if os.path.isfile(os.path.join(workflows, name)):
                    return True
    for name in ACTION_NAMES:
        if os.path.isfile(os.path.join(root, name)):
            return True
    return False


def check_findings(root, repo_name=""):
    """Return every P51 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    path = _dependabot_path(root)
    if path is None:
        return []
    line = _github_actions_line(path)
    if line is None:
        return []
    if _has_manifest(root):
        return []
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    message = (
        "Dependabot enables the `github-actions` ecosystem, but the repository has "
        "no `.github/workflows/*.yml` or `*.yaml` file and no root `action.yml` or "
        "`action.yaml`; Dependabot's updater has no manifest and fails with "
        "`dependency_file_not_found`; add a workflow or action file, or remove the "
        "`github-actions` ecosystem from `.github/dependabot.yml`"
    )
    return [finding_tuple(rel, line, message, repo_name)]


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
    parser = argparse.ArgumentParser(
        description="Check that Dependabot's GitHub Actions config has a manifest (%s)." % RULE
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
    args = parser.parse_args(argv)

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
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        failed_finding = (
            "checker",
            1,
            RULE,
            "the check itself failed (%s: %s). A run that fails is not a clean run. "
            "Read the log and fix scripts/check_dependabot_manifest.py (%s)."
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
