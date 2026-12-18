#!/usr/bin/env python3
"""Reject untrusted GitHub event input expanded directly in workflow shell (rule P36).

GitHub substitutes `${{ ... }}` expressions into a `run:` script before the
shell reads it. If the expression names event text that a stranger can write
(an issue title or body, a comment body, a pull request branch name and so on),
that text can inject shell commands. Pass the value through an `env:` variable
and use `"$VAR"` in the shell instead.

Usage:
    python3 scripts/check_workflow_commands.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_commands.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR, so
one run covers this repo and every listed repo it can read.

A true exception must be written in `.github/workflow-command-allowlist.txt`:

    .github/workflows/<file>.yml | <github event field> | <reason>

Blank lines and lines starting with `#` are ignored. An entry without all three
parts, or an entry that matches no untrusted expansion any more, is a finding.

Output: one line per finding, `repo/file.yml:line: P36 what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P36"
CAUSE = "K-25"
WORKFLOW_DIR = os.path.join(".github", "workflows")
ALLOWLIST_FILE = os.path.join(".github", "workflow-command-allowlist.txt")
CONTRACT = os.path.join("contract", "contract.json")
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)

# Event fields that a stranger can write and that shell must never receive as
# text expanded into a `run:` block. The patterns cover the token and bracket
# forms used in GitHub expressions, for example
# `github.event.commits[0].message`.
UNTRUSTED_FIELDS = (
    r"github\.event\.issue\.(?:title|body)",
    r"github\.event\.pull_request\.(?:title|body)",
    r"github\.event\.pull_request\.head\.(?:ref|label)",
    r"github\.event\.pull_request\.head\.repo\.default_branch",
    r"github\.event\.comment\.body",
    r"github\.event\.review\.body",
    r"github\.event\.review_comment\.body",
    r"github\.event\.discussion\.(?:title|body)",
    r"github\.event\.release\.(?:name|body)",
    r"github\.event\.pages(?:\[[^\]]+\]|\.[A-Za-z0-9_*]+)*\.page_name",
    r"github\.event\.commits(?:\[[^\]]+\]|\.[A-Za-z0-9_*]+)*\.(?:message|author\.(?:email|name))",
    r"github\.event\.head_commit\.(?:message|author\.(?:email|name))",
    r"github\.event\.workflow_run\.head_branch",
    r"github\.event\.workflow_run\.head_commit\.(?:message|author\.(?:email|name))",
    r"github\.event\.workflow_run\.pull_requests(?:\[[^\]]+\]|\.[A-Za-z0-9_*]+)*\.head\.ref",
    r"github\.head_ref",
)
UNTRUSTED = tuple(re.compile(pattern, re.IGNORECASE) for pattern in UNTRUSTED_FIELDS)


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    """One finding as the tuple that check_all.py uses."""
    return (label_of(rel, repo_name), int(line), RULE, message)


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    """Return one finding that says the check itself failed."""
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_workflow_commands.py."
        % (RULE, type(error).__name__, check_workflows.short_text(error))
    )


def fields_in(line):
    """Return each untrusted event field expanded on one line, in order."""
    found = []
    seen = set()
    for match in EXPRESSION.finditer(line):
        expression = match.group(1)
        for pattern in UNTRUSTED:
            for field in pattern.findall(expression):
                # findall returns a string when the pattern has no capture group
                # and a tuple when it has one; this pattern has none, but keep
                # both forms safe.
                value = field if isinstance(field, str) else field[0]
                if value.lower() in seen:
                    continue
                seen.add(value.lower())
                found.append(value)
    return found


def _run_start_line(doc, spath):
    path = spath + ("run",)
    if (path + ("#block",)) in doc.lines:
        return doc.lines[path + ("#block",)]
    return doc.line(path)


def _workflow_rels(root):
    paths, _problems = check_workflows.workflow_scan(root)
    return [os.path.relpath(path, root).replace(os.sep, "/") for path in paths]


def _normalize_allowlist_path(value):
    target = value.strip().replace("\\", "/")
    if target.startswith("./"):
        target = target[2:]
    if target and "/" not in target:
        target = ".github/workflows/" + target
    return target


def read_allowlist(root, repo_name):
    """Return (entries, findings) from `.github/workflow-command-allowlist.txt`."""
    path = os.path.join(root, ALLOWLIST_FILE)
    rel = ALLOWLIST_FILE.replace(os.sep, "/")
    entries = []
    findings = []
    if not os.path.exists(path):
        return entries, findings
    try:
        text = check_workflows.read_workflow_file(path)
        lines = text.splitlines()
    except check_workflows.WorkflowReadError as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "allowlist %s The exceptions cannot be checked." % error,
                repo_name,
            )
        )
        return entries, findings
    known = set(_workflow_rels(root))
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 3:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "allowlist line must be `<file> | <field> | <reason>`, so the "
                    "exception names the file, the field and the reason.",
                    repo_name,
                )
            )
            continue
        target = _normalize_allowlist_path(parts[0])
        field = parts[1]
        reason = parts[2]
        if not target or not field or not reason:
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "allowlist line must name the workflow, the GitHub event field and "
                    "the reason. Write `<file> | <field> | <reason>`.",
                    repo_name,
                )
            )
            continue
        if not field.lower().startswith("github."):
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    "allowlist field `%s` is not a GitHub context field. Name the field "
                    "as `github.event.issue.body`, `github.head_ref` and so on." % field,
                    repo_name,
                )
            )
            continue
        if target not in known:
            # Leave it as an entry; the stale-entry check below reports that it
            # matches nothing, which keeps that failure in one place.
            pass
        entries.append(
            {"file": target, "field": field, "reason": reason, "line": number}
        )
    return entries, findings


def _raw_expansions(root, path, rel, repo_name, findings):
    """Return untrusted expansions in one workflow, adding plain file findings."""
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow %s The shell commands cannot be checked." % error,
                repo_name,
            )
        )
        return []
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). The shell commands cannot be checked."
                % check_workflows.short_text(error),
                repo_name,
            )
        )
        return []
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s. The shell commands cannot be checked." % problem,
                repo_name,
            )
        )
        return []
    raw = []
    for _job, _index, step, spath in check_workflows.steps_of(doc):
        run = check_workflows.run_text(step)
        if not run:
            continue
        start = _run_start_line(doc, spath)
        for offset, shell_line in enumerate(run.split("\n")):
            for field in fields_in(shell_line):
                raw.append((rel, start + offset, field))
    return raw


def check_findings(root, repo_name=""):
    """Return every P36 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    raw = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s The shell commands cannot be checked." % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            raw.extend(_raw_expansions(root, path, rel, repo_name, findings))
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow check failed (%s: %s). The shell commands cannot be "
                    "checked."
                    % (type(error).__name__, check_workflows.short_text(error)),
                    repo_name,
                )
            )

    entries, allow_findings = read_allowlist(root, repo_name)
    findings.extend(allow_findings)
    allowed = {(entry["file"], entry["field"].lower()) for entry in entries}
    matched = set()
    for rel, line, field in raw:
        key = (rel, field.lower())
        if key in allowed:
            matched.add(key)
            continue
        findings.append(
            finding_tuple(
                rel,
                line,
                "untrusted GitHub event field `%s` is expanded inline in a run step. "
                "Put the value in an env: variable and use \"$VAR\" in the shell (%s)."
                % (field, CAUSE),
                repo_name,
            )
        )
    for entry in entries:
        key = (entry["file"], entry["field"].lower())
        if key in matched:
            continue
        findings.append(
            finding_tuple(
                ALLOWLIST_FILE,
                entry["line"],
                "allowlist entry for %s field `%s` matches nothing. Remove the stale "
                "entry." % (entry["file"], entry["field"]),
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
    """Return a list of finding lines in the format the checker uses."""
    return [
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def contract_repos(path):
    """Return the sorted `owner/name` list from a contract file."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    return sorted(str(name) for name in repos)


def find_clone(clones, repo_name):
    """Return the checkout path for one repo in a clones folder, or None."""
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
        description="Reject untrusted GitHub event input expanded inline in workflow shell."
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
        return 2

    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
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
        print(failed(error))
        print("1 findings")
        return 1
    findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
