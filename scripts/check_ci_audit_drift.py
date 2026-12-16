#!/usr/bin/env python3
"""Catch action pins in the root ci-audit.yml template that drifted from the canonical workflows.

Usage:
    python3 scripts/check_ci_audit_drift.py <repo-root> [--repo-name owner/name]

The rule is P23. The root `ci-audit.yml` is a copy-and-go template. Dependabot
updates the actions in `.github/workflows`, but it does not update this root
template, so its pins can go stale. This check reads every `uses:` action in
the root template and compares its full 40-character commit SHA with the pins
for the same action in the repository's `.github/workflows/*.yml` files. A
repository without the root template is skipped, so the rule reports drift only.

Each pin in the template must be a full 40-character commit SHA, and every
action it uses must be pinned by at least one canonical workflow. When a
canonical workflow pins the same action to a different SHA, the rule prints a
P23 finding for the template line and names the workflow that has the newer pin.

When the template or a canonical workflow cannot be read, or the repository has
the template but no workflow files, the rule prints a P23 finding. When the
check itself fails, it prints a P23 finding too and the traceback to stderr,
because a run that fails must never look clean.

Exit 1 when a pin differs, a pin can move, a file is missing or unreadable, or
the check itself fails, 0 otherwise.
"""

import argparse
import os
import re
import sys
import traceback

TEMPLATE = "ci-audit.yml"
WORKFLOW_DIR = os.path.join(".github", "workflows")
SHA = re.compile(r"^[0-9a-f]{40}$")
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(['\"]?)([^'\"\s#]+)\1(?:\s+#.*)?\s*$")

def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    return "%s:%d: P23 %s" % (label_of(rel, repo_name), int(line), message)


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P23 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_ci_audit_drift.py." % (type(error).__name__, error)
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
        if value.startswith("./") or value.startswith("docker://") or '${{' in value:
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
    template_path = os.path.join(root, TEMPLATE)
    if not os.path.isfile(template_path):
        return []
    try:
        with open(template_path, encoding="utf-8") as handle:
            template_text = handle.read()
    except OSError as error:
        return [
            finding(
                TEMPLATE,
                1,
                "%s cannot be read (%s). The action pins cannot be checked."
                % (TEMPLATE, error.strerror or error),
                repo_name,
            )
        ]

    template_pins = uses_pins(template_text)
    if not template_pins:
        return []

    out = []
    workflows = workflow_files(root)
    if not workflows:
        return [
            finding(
                TEMPLATE,
                1,
                "no workflow files exist in %s, so the action pins in %s cannot be checked. "
                "Add a canonical workflow." % (WORKFLOW_DIR.replace(os.sep, "/") + "/", TEMPLATE),
                repo_name,
            )
        ]

    canonical = {}
    read_errors = False
    for path in workflows:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            read_errors = True
            out.append(
                finding(
                    rel,
                    1,
                    "%s cannot be read (%s). The action pins in %s cannot be compared with it."
                    % (label_of(rel, ""), error.strerror or error, TEMPLATE),
                    repo_name,
                )
            )
            continue
        for line, action, ref in uses_pins(text):
            canonical.setdefault(action, []).append((ref, rel, line))

    for line, action, ref in template_pins:
        if not ref or not SHA.fullmatch(ref):
            out.append(
                finding(
                    TEMPLATE,
                    line,
                    "action %s is pinned to '%s', which can move. Pin it to the full 40-character "
                    "commit SHA." % (action, ref or "(no ref)"),
                    repo_name,
                )
            )
            continue
        matches = canonical.get(action)
        if not matches:
            if read_errors:
                continue
            out.append(
                finding(
                    TEMPLATE,
                    line,
                    "%s uses action %s, but no workflow in %s pins that action. Copy the canonical "
                    "pin or remove the action from %s."
                    % (TEMPLATE, action, WORKFLOW_DIR.replace(os.sep, "/") + "/", TEMPLATE),
                    repo_name,
                )
            )
            continue
        other = next((item for item in matches if item[0] != ref), None)
        if other is not None:
            other_ref, other_rel, other_line = other
            out.append(
                finding(
                    TEMPLATE,
                    line,
                    "%s uses %s@%s, but %s pins %s@%s (line %d). Update the template pin to match "
                    "the canonical workflow."
                    % (TEMPLATE, action, ref, other_rel, action, other_ref, other_line),
                    repo_name,
                )
            )
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Catch action pins in the root ci-audit.yml template that drifted from the workflows."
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
