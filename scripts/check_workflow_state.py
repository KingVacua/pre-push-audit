#!/usr/bin/env python3
"""Require every workflow to state its purpose and lifecycle state (rule P25).

Usage:
    python3 scripts/check_workflow_state.py <repo-root> [--repo-name owner/name]

Every canonical `.github/workflows/*.yml` or `.github/workflows/*.yaml` file
must declare two comment lines in its own file:

    # Purpose: <one line that says what this workflow does>
    # State: live | gated | parked

The state must be backed up in the same file:

    live      has a trigger that is not only workflow_dispatch.
    gated     has a `# Gate: <name>` line that names the switch or secret it
              waits on, such as `vars.CI_POLLING_ENABLED` or
              `secrets.PROPOSAL_TOKEN`.
    parked    has a `# Bring back: <reason>` line that names what would make
              the workflow useful again.

A real exception can be listed in `.github/workflow-state-exemptions.txt`, one
line per workflow:

    .github/workflows/name.yml | <why this workflow is exempt>

Blank lines and lines starting with `#` are ignored. An exemption line without
a reason, or for a workflow that does not exist, is a finding too. An exempted
workflow passes this rule.

Exit 1 when a workflow has no purpose, no state, a state it does not back up,
or is marked live with only a workflow_dispatch trigger; also when a workflow
cannot be read or the check itself fails. Exit 0 when clean.
"""

from __future__ import annotations

import os
import re
import sys
import traceback

import workflow_text as check_workflows

WORKFLOW_DIR = os.path.join(".github", "workflows")
EXEMPTION_FILE = os.path.join(".github", "workflow-state-exemptions.txt")
STATES = ("live", "gated", "parked")

PURPOSE = re.compile(r"^\s*#\s*Purpose\s*:\s*(.*?)\s*$", re.IGNORECASE)
STATE = re.compile(r"^\s*#\s*State\s*:\s*(.*?)\s*$", re.IGNORECASE)
GATE = re.compile(r"^\s*#\s*Gate\s*:\s*(.*?)\s*$", re.IGNORECASE)
BRING_BACK = re.compile(r"^\s*#\s*Bring\s+back\s*:\s*(.*?)\s*$", re.IGNORECASE)
SWITCH_NAME = re.compile(
    r"(?:\b(?:vars|secrets)\.[A-Za-z_][A-Za-z0-9_]*\b|\b[A-Z][A-Z0-9_]{2,}\b)"
)


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    """One finding as the tuple that check_all.py uses."""
    return (label_of(rel, repo_name), int(line), "P25", message)


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    """Return one finding that says the check itself failed."""
    return (
        "checker:1: P25 the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_workflow_state.py."
        % (type(error).__name__, error)
    )


def workflow_files(root):
    """Return the canonical workflow paths in a repo checkout."""
    paths, _problems = check_workflows.workflow_scan(root)
    return paths


def _trigger_events(triggers):
    """Return the event names under `on:`."""
    if isinstance(triggers, list):
        return {e for e in triggers if isinstance(e, str)}
    if isinstance(triggers, str):
        return {triggers} if triggers.strip() else set()
    if isinstance(triggers, dict):
        return set(triggers)
    return set()


def _has_other_trigger(triggers):
    """True when `on:` has an event other than workflow_dispatch."""
    return bool(_trigger_events(triggers) - {"workflow_dispatch"})


def _status_lines(text, pattern):
    """Return (line number, value) for each matching metadata comment line."""
    out = []
    for number, raw in enumerate(text.splitlines(), 1):
        match = pattern.match(raw)
        if match:
            out.append((number, match.group(1).strip()))
    return out


def read_exemptions(root, workflows, repo_name):
    """Return the workflow paths listed in the exemption file, plus findings."""
    path = os.path.join(root, EXEMPTION_FILE)
    rel = EXEMPTION_FILE.replace(os.sep, "/")
    exempt = set()
    findings = []
    if not os.path.exists(path):
        return exempt, findings
    try:
        lines = check_workflows.read_workflow_file(path).splitlines()
    except check_workflows.WorkflowReadError as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "exemption file %s The exemptions cannot be checked." % error,
                repo_name,
            )
        )
        return exempt, findings
    known = {os.path.relpath(p, root).replace(os.sep, "/") for p in workflows}
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "|" not in line:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "exemption line must be `<workflow path> | <reason>`, so the "
                    "exception is visible and explained.",
                    repo_name,
                )
            )
            continue
        target, reason = line.split("|", 1)
        target = target.strip().replace("\\", "/")
        reason = reason.strip()
        if target.startswith("./"):
            target = target[2:]
        if target and "/" not in target:
            target = ".github/workflows/" + target
        if not target or not reason:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "exemption line must name both the workflow and the reason. "
                    "Write `<workflow path> | <reason>`.",
                    repo_name,
                )
            )
            continue
        if target not in known:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "exemption names %s, but no such workflow exists. Remove the stale "
                    "exemption." % target,
                    repo_name,
                )
            )
            continue
        exempt.add(target)
    return exempt, findings


def _state_findings(rel, text, line_number, state, repo_name):
    """Findings for one workflow whose state line is valid."""
    findings = []
    if state == "gated":
        gates = _status_lines(text, GATE)
        if not gates:
            findings.append(
                finding_tuple(
                    rel,
                    line_number,
                    "is marked gated but does not name the switch or secret it waits on. "
                    "Add `# Gate: vars.NAME` or `# Gate: secrets.NAME`.",
                    repo_name,
                )
            )
        elif not any(SWITCH_NAME.search(value) for _line, value in gates):
            findings.append(
                finding_tuple(
                    rel,
                    gates[0][0],
                    "is marked gated but its `# Gate:` line does not name the switch or "
                    "secret it waits on. Name it as `vars.NAME` or `secrets.NAME`.",
                    repo_name,
                )
            )
    elif state == "parked":
        bring_back = _status_lines(text, BRING_BACK)
        if not bring_back or not any(value for _line, value in bring_back):
            findings.append(
                finding_tuple(
                    rel,
                    bring_back[0][0] if bring_back else line_number,
                    "is marked parked but does not name what would bring it back. Add "
                    "`# Bring back: <the condition that would make it useful again>`.",
                    repo_name,
                )
            )
    elif state == "live":
        try:
            doc = check_workflows.load_yaml(text, strict=True)
            triggers = doc.data.get("on")
            line = doc.line(("on",), line_number)
        except Exception:  # noqa: BLE001 - a bad workflow must still get a finding
            doc = None
            triggers = None
            line = line_number
        if not _has_other_trigger(triggers):
            findings.append(
                finding_tuple(
                    rel,
                    line,
                    "is marked live but has no trigger other than workflow_dispatch. Add "
                    "a push, pull_request, schedule or workflow_call trigger, or change "
                    "the state to gated or parked.",
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P25 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    workflows, problems = check_workflows.workflow_scan(root)
    out = []
    for rel, problem in problems:
        out.append(
            finding_tuple(
                rel,
                1,
                "%s The workflow state cannot be checked." % problem,
                repo_name,
            )
        )
    if not workflows and not problems:
        return [
            finding_tuple(
                WORKFLOW_DIR.replace(os.sep, "/") + "/",
                1,
                "no workflow files exist in .github/workflows/, so the workflow states "
                "cannot be checked. Add a workflow or remove the empty folder.",
                repo_name,
            )
        ]

    exempt, exemption_findings = read_exemptions(root, workflows, repo_name)
    out.extend(exemption_findings)
    for path in workflows:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            text = check_workflows.read_workflow_file(path)
        except check_workflows.WorkflowReadError as error:
            out.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s The workflow state cannot be checked." % error,
                    repo_name,
                )
            )
            continue
        is_flow_root, flow_problem = check_workflows.flow_root_state(text)
        if is_flow_root:
            if flow_problem is not None:
                out.append(
                    finding_tuple(
                        rel,
                        1,
                        "workflow cannot be parsed (%s). The workflow state cannot be checked."
                        % flow_problem,
                        repo_name,
                    )
                )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            out.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). The workflow state cannot be checked."
                    % check_workflows.short_text(error),
                    repo_name,
                )
            )
            continue
        problem = check_workflows.workflow_structure_problem(doc)
        if problem:
            out.append(
                finding_tuple(
                    rel,
                    1,
                    "%s. The workflow state cannot be checked." % problem,
                    repo_name,
                )
            )
            continue
        if rel in exempt:
            continue

        purpose = _status_lines(text, PURPOSE)
        if not any(value for _line, value in purpose):
            number = purpose[0][0] if purpose else 1
            out.append(
                finding_tuple(
                    rel,
                    number,
                    "has no one-line purpose. Add `# Purpose: <what this workflow does>` "
                    "in the workflow file.",
                    repo_name,
                )
            )

        states = _status_lines(text, STATE)
        if not states:
            out.append(
                finding_tuple(
                    rel,
                    1,
                    "has no state. Add `# State: live`, `# State: gated` or "
                    "`# State: parked` in the workflow file.",
                    repo_name,
                )
            )
            continue
        if len(states) > 1:
            out.append(
                finding_tuple(
                    rel,
                    states[1][0],
                    "has more than one state line. Keep one state: live, gated or parked.",
                    repo_name,
                )
            )
            continue
        line_number, raw_state = states[0]
        state = raw_state.lower()
        if state not in STATES:
            out.append(
                finding_tuple(
                    rel,
                    line_number,
                    "has state '%s', which is not one of live, gated or parked."
                    % (raw_state or "(empty)"),
                    repo_name,
                )
            )
            continue
        out.extend(_state_findings(rel, text, line_number, state, repo_name))
    unique, seen = [], set()
    for item in out:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return a list of finding lines in the format the checker uses."""
    out = []
    for label, line, rule, message in check_findings(root, repo_name):
        out.append("%s:%d: %s %s" % (label, line, rule, message))
    return out


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Require every workflow to declare a purpose and a state."
    )
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1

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
