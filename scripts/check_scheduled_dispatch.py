#!/usr/bin/env python3
"""Require workflow_dispatch on every scheduled workflow (rule P116, K-175).

A scheduled workflow with no `workflow_dispatch` trigger cannot be started by
hand or by the repository self-check when GitHub's scheduler stops ticking.
Rule P116 reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout
and reports a finding when a workflow has an `on: schedule:` trigger and no
`workflow_dispatch` trigger.  Malformed YAML is left to P43.

Usage:
    python3 scripts/check_scheduled_dispatch.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file.yml:line: P116 what is wrong and how
to fix it (K-175).`, then a count. Exit 1 on findings or a failed read, 0 when
clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import sys

import workflow_text as check_workflows

RULE = "P116"
CAUSE = "K-175"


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
        "clean run. Read the log and fix scripts/check_scheduled_dispatch.py (%s)."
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


def _findings_for_workflow(doc, rel, repo_name):
    data = doc.data if isinstance(doc.data, dict) else {}
    events = _events(data.get("on"))
    if "schedule" not in events or "workflow_dispatch" in events:
        return []
    line = doc.line(("on", "schedule"), doc.line(("on",), 1))
    message = (
        "scheduled workflow has no workflow_dispatch trigger; add "
        "`workflow_dispatch:` under `on:` so a person or the self-check can start it"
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
    """Return every P116 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(rel, 1, "%s Scheduled dispatch cannot be checked" % problem, repo_name)
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(path, rel, repo_name))
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel, 1, "workflow %s Scheduled dispatch cannot be checked" % error, repo_name
                )
            )
        except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Scheduled dispatch cannot be checked"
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


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Require workflow_dispatch on every scheduled workflow (P116, K-175)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        findings = [("checker", 1, RULE, failed(error).split(": ", 1)[1])]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
