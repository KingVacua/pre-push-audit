#!/usr/bin/env python3
"""List the repositories the workflow checker must check.

The list comes from `contract/contract.json`. That file already says what every
repository must have, and `tests/test_contract.py` fails when a repository the
audit checks is missing from it. So the checker needs no token to find the
repositories.

GitHub is asked as well, without a token, for the public repositories of the
same owner. A repository that GitHub shows and the contract does not list is a
warning: it must be added to the contract before the checker covers it. A
network error is a warning too, because the check itself does not need GitHub.

Usage:
    python3 scripts/repo_list.py --contract contract/contract.json

Output: one `owner/name` per line, sorted. Warnings go to stderr.
Exit 0 when the contract could be read, 2 when it could not.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def contract_repos(path):
    """Every `owner/name` in the `repos` object of the contract, sorted."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    bad = sorted(name for name in repos if not NAME.match(str(name)))
    if bad:
        raise ValueError(
            "%s has a name that is not `owner/name`: %s" % (path, ", ".join(bad))
        )
    return sorted(str(name) for name in repos)


def public_repos(owner, opener=urllib.request.urlopen):
    """The public, non-archived, non-fork repositories of one owner."""
    request = urllib.request.Request(
        "https://api.github.com/users/%s/repos?per_page=100&type=owner&sort=full_name" % owner,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "pre-push-audit-workflow-checker",
        },
    )
    with opener(request, timeout=30) as response:
        data = json.loads(response.read())
    return sorted(
        item["full_name"]
        for item in data
        if isinstance(item, dict) and not item.get("fork") and not item.get("archived")
    )


def warnings_for(repos, listed):
    """What the checker must say about the difference between the two lists."""
    known, seen = set(repos), set(listed)
    out = []
    for name in sorted(seen - known):
        out.append(
            "`%s` is public on GitHub but not in the contract, so the checker does not cover "
            "it. Add it to contract/contract.json." % name
        )
    for name in sorted(known - seen):
        out.append(
            "`%s` is in the contract but GitHub does not show it as public. A private "
            "repository needs the `GH_TOKEN` secret." % name
        )
    return out


def main(argv=None, opener=urllib.request.urlopen):
    parser = argparse.ArgumentParser(description="List the repositories to check.")
    parser.add_argument("--contract", default=CONTRACT, help="path to contract.json")
    args = parser.parse_args(argv)

    try:
        repos = contract_repos(args.contract)
    except (OSError, ValueError) as error:
        print("::error::%s" % error, file=sys.stderr)
        return 2

    for name in repos:
        print(name)

    for owner in sorted({name.split("/")[0] for name in repos}):
        try:
            listed = public_repos(owner, opener=opener)
        except Exception as error:  # a network error must not stop the check
            print(
                "::warning::Could not list the public repositories of %s: %s. "
                "The contract list is used." % (owner, error),
                file=sys.stderr,
            )
            continue
        for line in warnings_for(repos, listed):
            print("::warning::%s" % line, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
