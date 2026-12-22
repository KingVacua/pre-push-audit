#!/usr/bin/env python3
"""Keep the pre-merge canonical preflight guard in place (rule P67, cause K-78).

K-78 was a schedule clash that reached `main` after a green pull request. The
canonical checker only ran on `main` after merge. The fix is the scheduled
pull request preflight: `.github/workflows/pr-preflight.yml` runs
`scripts/pr_preflight.py --all-repos` against every open PR in all contract
repositories before merge.

Rule P67 guards that path in `KingVacua/pre-push-audit`:

1. `scripts/pr_preflight.py` must exist and not be empty.
2. `.github/workflows/pr-preflight.yml` must exist and parse as a workflow.
3. The workflow must have an `on.schedule` trigger, so it runs without a
   manual start.
4. A workflow step must run `scripts/pr_preflight.py` with `--all-repos`, so it
   scans every contract repository. Without `--all-repos` the script exits 2
   and checks no pull request.

Other repositories, and checkouts without the canonical contract, are skipped
because the preflight runs from this repository for all of them. Malformed
workflow YAML is left to P43.

Usage:
    python3 scripts/check_preflight_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P67 what is wrong and how to fix
it (K-78).`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import sys

import workflow_text as check_workflows

RULE = "P67"
CAUSE = "K-78"
CANONICAL_REPO = "KingVacua/pre-push-audit"
SCRIPT_REL = "scripts/pr_preflight.py"
WORKFLOW_REL = ".github/workflows/pr-preflight.yml"
CONTRACT_REL = "contract/contract.json"
MAX_SCRIPT_BYTES = 2 * 1024 * 1024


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
        "clean run. Read the log and fix scripts/check_preflight_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def applies(root, repo_name):
    """True for the canonical repository that owns the cross-repo preflight."""
    if repo_name == CANONICAL_REPO:
        return True
    contract = os.path.join(root, CONTRACT_REL)
    return os.path.isfile(contract) and _inside(root, contract)


def _script_findings(root, repo_name):
    path = os.path.join(root, SCRIPT_REL)
    if not os.path.isfile(path) or not _inside(root, path):
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "pre-merge preflight script is missing; open pull requests no longer "
                "get the canonical checker before merge. Restore scripts/pr_preflight.py",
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
                "pre-merge preflight script is empty; open pull requests no longer get "
                "the canonical checker before merge. Restore scripts/pr_preflight.py",
                repo_name,
            )
        ]
    if size > MAX_SCRIPT_BYTES:
        return [
            finding_tuple(
                SCRIPT_REL,
                1,
                "pre-merge preflight script is larger than the %d-byte limit"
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


def _workflow_findings(root, repo_name):
    path = os.path.join(root, WORKFLOW_REL)
    if not os.path.isfile(path) or not _inside(root, path):
        return [
            finding_tuple(
                WORKFLOW_REL,
                1,
                "pre-merge preflight workflow is missing; open pull requests no longer "
                "get the canonical checker before merge. Restore the scheduled workflow "
                "that runs scripts/pr_preflight.py --all-repos",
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
                "pre-merge preflight workflow has no schedule trigger; open pull "
                "requests no longer get a regular canonical check before merge. Restore "
                "the schedule trigger that runs scripts/pr_preflight.py --all-repos",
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
                if "pr_preflight.py" not in cleaned:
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
                "pre-merge preflight workflow does not run scripts/pr_preflight.py; open "
                "pull requests no longer get the canonical checker before merge. Run "
                "scripts/pr_preflight.py --all-repos in the scheduled job",
                repo_name,
            )
        )
    elif not has_all_repos:
        line = _line_with(text, "pr_preflight.py") or doc.line(
            ("jobs", invocation), doc.line(("jobs",), 1)
        )
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                line,
                "pre-merge preflight workflow runs scripts/pr_preflight.py without "
                "--all-repos; it cannot scan open pull requests. Add --all-repos",
                repo_name,
            )
        )
    return findings


def check_findings(root, repo_name=""):
    """Return every P67 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root, repo_name):
        return []
    findings = _script_findings(root, repo_name)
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
        description="Check that the pre-merge PR preflight stays scheduled and wired (P67, K-78)."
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
