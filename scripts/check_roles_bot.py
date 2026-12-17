#!/usr/bin/env python3
"""Reject a Dependabot pull request whose actor is missing from roles.json (rule P49).

A repository that runs `scripts/roles_check.py` checks the pull request actor
(`github.event.pull_request.user.login || github.actor`) against `roles.json`.
Dependabot opens pull requests as `dependabot[bot]` and edits action pins in
`.github/workflows/`. When that bot is not a member with a role that grants `*`,
the role check fails on every Dependabot pull request (K-39). This checker reads
`roles.json` and requires the Dependabot member when the repository has both a
role check and `.github/dependabot.yml` (or `.github/dependabot.yaml`).

Usage:
    python3 scripts/check_roles_bot.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_roles_bot.py <repo-root> --clones clones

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

RULE = "P49"
CAUSE = "K-39"
CONTRACT = os.path.join("contract", "contract.json")
DEPENDABOT_NAMES = ("dependabot.yml", "dependabot.yaml")


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text, CAUSE))


def has_dependabot(root):
    folder = os.path.join(root, ".github")
    return any(os.path.isfile(os.path.join(folder, name)) for name in DEPENDABOT_NAMES)


def check_findings(root, repo_name=""):
    """Return findings as (label, line, rule, message) tuples."""
    root = os.fspath(root)
    if not os.path.isfile(os.path.join(root, "scripts", "roles_check.py")):
        return []
    if not has_dependabot(root):
        return []
    roles_rel = "roles.json"
    roles_path = os.path.join(root, roles_rel)
    if not os.path.isfile(roles_path):
        return []
    with open(roles_path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        return []
    members = data.get("members")
    roles = data.get("roles")
    if not isinstance(members, dict) or not isinstance(roles, dict):
        return []
    bot = "dependabot[bot]"
    info = members.get(bot)
    if not isinstance(info, dict):
        return [
            finding(
                roles_rel,
                1,
                "roles.json has no member '%s'; Dependabot opens pull requests that "
                "update .github/workflows action pins and the role check rejects its "
                "actor; add %s with a role that grants '*' on workflows (editor or "
                "founder)" % (bot, bot),
                repo_name,
            )
        ]
    role = info.get("role")
    role_info = roles.get(role)
    perms = role_info.get("perms") if isinstance(role_info, dict) else None
    if not isinstance(perms, list) or "*" not in perms:
        return [
            finding(
                roles_rel,
                1,
                "roles.json member '%s' has role '%s' without '*'; Dependabot edits "
                ".github/workflows action pins and the role check will reject the "
                "change; give it a role with '*'" % (bot, role),
                repo_name,
            )
        ]
    return []


def check(root, repo_name=""):
    """Return finding lines in the same format as the other checkers."""
    return [
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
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
        description="Check that Dependabot's actor is listed in roles.json (%s)." % RULE
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository")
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
    failed = None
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
        failed = (
            "checker",
            1,
            RULE,
            "the check itself failed (%s: %s). A run that fails is not a clean run. "
            "Read the log and fix scripts/check_roles_bot.py (%s)."
            % (type(error).__name__, error, CAUSE),
        )
    if failed is not None:
        findings = [failed]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
