#!/usr/bin/env python3
"""Keep the flake ledger and its weekly workflow in place (rule P68, cause K-76).

K-76 was a red run followed by a green run of the same workflow on the same
commit. The code did not change, so the red run was a flake, not a break, and
the green run was not a fix. The fix records those groups in
`plans/knowledge/flakes.json` through `scripts/flake_ledger.py` and
`.github/workflows/flake-ledger.yml`.

Rule P68 guards that path in a checkout that carries `contract/contract.json`:

1. `scripts/flake_ledger.py` must exist and not be empty.
2. `plans/knowledge/flakes.json` must exist and be a JSON object with a
   `flakes` list of objects.
3. `.github/workflows/flake-ledger.yml` must exist and parse as a workflow.
4. The workflow must have an `on.schedule` trigger.
5. A workflow step must run `scripts/flake_ledger.py` with `--all-repos`.

Other checkouts without the canonical contract are skipped. Malformed workflow
YAML is left to P43.

Usage:
    python3 scripts/check_flake_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P68 what is wrong and how to fix
it (K-76).`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import sys

import workflow_text as check_workflows

RULE = "P68"
CAUSE = "K-76"
CONTRACT_REL = "contract/contract.json"
SCRIPT_REL = "scripts/flake_ledger.py"
LEDGER_REL = "plans/knowledge/flakes.json"
WORKFLOW_REL = ".github/workflows/flake-ledger.yml"
MAX_SCRIPT_BYTES = 2 * 1024 * 1024
MAX_LEDGER_BYTES = 4 * 1024 * 1024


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
        "clean run. Read the log and fix scripts/check_flake_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def applies(root):
    """True for a checkout that carries the canonical contract."""
    contract = os.path.join(root, CONTRACT_REL)
    return os.path.isfile(contract) and _inside(root, contract)


def _script_findings(root, repo_name):
    path = os.path.join(root, SCRIPT_REL)
    if not os.path.isfile(path) or not _inside(root, path):
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "flake ledger script is missing; same-commit flakes can no longer be "
                "recorded. Restore scripts/flake_ledger.py",
                repo_name,
            )
        ]
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    if size == 0:
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "flake ledger script is empty; same-commit flakes can no longer be "
                "recorded. Restore scripts/flake_ledger.py",
                repo_name,
            )
        ]
    if size > MAX_SCRIPT_BYTES:
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "flake ledger script is larger than the %d-byte limit"
                % MAX_SCRIPT_BYTES,
                repo_name,
            )
        ]
    return []


def _line_with(text, needle):
    for number, line in enumerate(str(text or "").splitlines(), 1):
        if needle in line:
            return number
    return 0


def _ledger_findings(root, repo_name):
    path = os.path.join(root, LEDGER_REL)
    if not os.path.isfile(path) or not _inside(root, path):
        return [
            finding_tuple(
                LEDGER_REL,
                1,
                "flake ledger is missing; same-commit flake history can no longer be "
                "recorded. Restore plans/knowledge/flakes.json",
                repo_name,
            )
        ]
    try:
        size = os.path.getsize(path)
        if size > MAX_LEDGER_BYTES:
            return [
                finding_tuple(
                    LEDGER_REL,
                    1,
                    "flake ledger is larger than the %d-byte limit"
                    % MAX_LEDGER_BYTES,
                    repo_name,
                )
            ]
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeError) as error:
        return [
            finding_tuple(
                LEDGER_REL,
                1,
                "flake ledger cannot be read: %s. Restore a valid JSON ledger"
                % check_workflows.short_text(error, 120),
                repo_name,
            )
        ]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        return [
            finding_tuple(
                LEDGER_REL,
                error.lineno,
                "flake ledger is not valid JSON: %s. Fix plans/knowledge/flakes.json"
                % check_workflows.short_text(error.msg, 120),
                repo_name,
            )
        ]
    if not isinstance(data, dict) or not isinstance(data.get("flakes"), list):
        return [
            finding_tuple(
                LEDGER_REL,
                _line_with(text, '"flakes"') or 1,
                "flake ledger must be a JSON object with a flakes list. Fix "
                "plans/knowledge/flakes.json",
                repo_name,
            )
        ]
    if any(not isinstance(row, dict) for row in data.get("flakes") or []):
        return [
            finding_tuple(
                LEDGER_REL,
                _line_with(text, '"flakes"') or 1,
                "flake ledger has a row that is not an object. Fix "
                "plans/knowledge/flakes.json",
                repo_name,
            )
        ]
    return []


def _workflow_findings(root, repo_name):
    path = os.path.join(root, WORKFLOW_REL)
    if not os.path.isfile(path) or not _inside(root, path):
        return [
            finding_tuple(
                WORKFLOW_REL,
                1,
                "flake ledger workflow is missing; same-commit flakes are no longer "
                "recorded weekly. Restore the scheduled workflow that runs "
                "scripts/flake_ledger.py --all-repos",
                repo_name,
            )
        ]
    try:
        text = check_workflows.read_workflow_file(path)
        doc = check_workflows.load_yaml(text)
    except Exception:  # noqa: BLE001 - P43 reports parse and read errors
        return []
    if check_workflows.workflow_structure_problem(doc):
        return []
    findings = []
    triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
    if not isinstance(triggers, dict) or "schedule" not in triggers:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                doc.line(("on",), 1),
                "flake ledger workflow has no schedule trigger; same-commit flakes are "
                "no longer recorded weekly. Restore the schedule trigger that runs "
                "scripts/flake_ledger.py --all-repos",
                repo_name,
            )
        )
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    invocation = None
    has_all_repos = False
    if isinstance(jobs, dict):
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for step in steps:
                if not isinstance(step, dict):
                    continue
                run = check_workflows.run_text(step)
                cleaned = "\n".join(
                    line for line in run.splitlines() if not line.lstrip().startswith("#")
                )
                if "flake_ledger.py" not in cleaned:
                    continue
                if invocation is None:
                    invocation = job_name
                if "--all-repos" in cleaned:
                    has_all_repos = True
    if invocation is None:
        line = doc.line(("jobs",), 1)
        if isinstance(jobs, dict) and jobs:
            first_job = next(iter(jobs))
            line = doc.line(("jobs", first_job), line)
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                line,
                "flake ledger workflow does not run scripts/flake_ledger.py; same-commit "
                "flakes are no longer recorded weekly. Run scripts/flake_ledger.py "
                "--all-repos in the scheduled job",
                repo_name,
            )
        )
    elif not has_all_repos:
        line = _line_with(text, "flake_ledger.py") or doc.line(
            ("jobs", invocation), doc.line(("jobs",), 1)
        )
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                line,
                "flake ledger workflow runs scripts/flake_ledger.py without --all-repos; "
                "it does not cover the contract repositories. Add --all-repos",
                repo_name,
            )
        )
    return findings


def check_findings(root, repo_name=""):
    """Return every P68 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root):
        return []
    findings = _script_findings(root, repo_name)
    findings.extend(_ledger_findings(root, repo_name))
    findings.extend(_workflow_findings(root, repo_name))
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
        "%s:%d: %s %s" % item for item in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Check the flake ledger and weekly flake workflow wiring (P68, K-76)."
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
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
