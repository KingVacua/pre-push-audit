#!/usr/bin/env python3
"""Catch an action pinned to different commit SHAs across a repo's canonical workflows.

Usage:
    python3 scripts/check_action_pin_agreement.py <repo-root> [--repo-name owner/name]

The rule is P24. Every action used in the repository's canonical
`.github/workflows/*.yml` or `.github/workflows/*.yaml` files must use one full
40-character lowercase commit SHA in every workflow where it appears. This holds
even when the root `ci-audit.yml` template does not use that action.

The first valid pin for an action, in sorted workflow path and line order, is
the reference. Every later pin for the same action with a different SHA is a
P24 finding that names the reference workflow and line. A moving ref, short SHA
or uppercase SHA is a P24 finding on its own line.

Local actions (`./path`), Docker images (`docker://...`) and values that use a
`${{ ... }}` expression are skipped, as in P23. When the repository has no
workflow files or a workflow cannot be read, the rule prints a P24 finding.
When the check itself fails, it prints a P24 finding too and the traceback to
stderr, because a run that fails must never look clean.

Exit 1 when a pin differs, a pin can move, a workflow is missing or unreadable,
or the check itself fails, 0 otherwise.
"""

import argparse
import os
import re
import sys
import traceback

WORKFLOW_DIR = os.path.join(".github", "workflows")
SHA = re.compile(r"^[0-9a-f]{40}$")
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(['\"]?)([^'\"\s#]+)\1(?:\s+#.*)?\s*$")


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    return "%s:%d: P24 %s" % (label_of(rel, repo_name), int(line), message)


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P24 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_action_pin_agreement.py." % (type(error).__name__, error)
    )
    return "checker:1: %s" % message


def uses_pins(text):
    """Return (line, action, ref) for every action `uses:` line in a workflow."""
    pins = []
    for number, raw in enumerate(text.splitlines(), 1):
        match = USES.match(raw)
        if not match:
            continue
        value = match.group(2).strip()
        if value.startswith("./") or value.startswith("docker://") or "${{ " in value or "${{ " in value:
            continue
        if "@" not in value:
            pins.append((number, value, ""))
            continue
        action, ref = value.rsplit("@", 1)
        pins.append((number, action.strip(), ref.strip()))
    return pins


def workflow_files(root):
    """Return the canonical workflow paths in a repo checkout."""
    base = os.path.join(root, WORKFLOW_DIR)
    if not os.path.isdir(base):
        return []
    return [
        os.path.join(base, name)
        for name in sorted(os.listdir(base))
        if name.endswith((".yml", ".yaml"))
    ]


def check(root, repo_name=""):
    """Return a list of finding lines in the format the checker uses."""
    workflows = workflow_files(root)
    if not workflows:
        return [
            finding(
                WORKFLOW_DIR.replace(os.sep, "/") + "/",
                1,
                "no workflow files exist in %s/, so the action pins cannot be checked. "
                "Add a workflow." % WORKFLOW_DIR.replace(os.sep, "/"),
                repo_name,
            )
        ]

    out = []
    seen = {}
    for path in workflows:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            out.append(
                finding(
                    rel,
                    1,
                    "%s cannot be read (%s). The action pins cannot be checked."
                    % (rel, error.strerror or error),
                    repo_name,
                )
            )
            continue
        for line, action, ref in uses_pins(text):
            if not ref or not SHA.fullmatch(ref):
                out.append(
                    finding(
                        rel,
                        line,
                        "action %s is pinned to '%s', not a full 40-character lowercase "
                        "commit SHA. Pin it to one commit SHA in all workflows."
                        % (action, ref or "(no ref)"),
                        repo_name,
                    )
                )
                continue
            first = seen.get(action)
            if first is None:
                seen[action] = (ref, rel, line)
                continue
            first_ref, first_rel, first_line = first
            if ref != first_ref:
                out.append(
                    finding(
                        rel,
                        line,
                        "%s uses %s@%s, but %s pins %s@%s (line %d). Use one commit SHA "
                        "for this action in all workflows."
                        % (rel, action, ref, first_rel, action, first_ref, first_line),
                        repo_name,
                    )
                )
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Catch an action pinned to different SHAs across the canonical workflows."
    )
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)

    try:
        findings = check(args.root, args.repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        findings = [failed(error)]
    for finding_line in findings:
        print(finding_line)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
