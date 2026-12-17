#!/usr/bin/env python3
"""Check the VacuaInterval workflow registry and reviewed writers (rule P47).

This covers cause K-32.

- Every `.github/workflows/*.yml` or `*.yaml` file has one card in
  `ecosystem/registry.json`, and every card names a workflow file that exists.
- Each card has `kind`, `lane`, a valid `tier`, `reads` and `writes` lists, and
  valid `may_call` and `called_by` lists when present.
- Every direct local reusable call (`uses: ./.github/workflows/<file>`) is
  listed in the caller's `may_call`, every `may_call` names a real call, and
  every `called_by` entry matches the callers that actually call the workflow.
- A workflow with a write permission or a `git push` step has a non-empty
  `writes` list in its registry card.
- The reviewed `WRITERS` set in `ops/hosted-gate/checks/faults.py` equals the
  workflows that declare `contents: write` (or `write-all`) or run `git push`.

Repositories without either policy file are skipped. Plain Python 3, no
third-party packages.

Usage:
    python3 scripts/check_vacuainterval_registry.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_vacuainterval_registry.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_workflows

RULE = "P47"
CAUSE = "K-32"
CONTRACT = os.path.join("contract", "contract.json")
REGISTRY_REL = "ecosystem/registry.json"
FAULTS_REL = "ops/hosted-gate/checks/faults.py"
WORKFLOWS_REL = ".github/workflows"

VALID_TIERS = ("self-serve", "auto-fix-review", "owner-only")
LOCAL_USES_RE = re.compile(r"^\./\.github/workflows/([A-Za-z0-9_.-]+)$")
GIT_PUSH_RE = re.compile(r"(?<![\w-])git\s+push\b")
WRITE_SCOPE_RE = re.compile(r"^\s+([a-z-]+):\s*write\s*$")
WRITE_ALL_RE = re.compile(r"^\s*permissions:\s*write-all\s*$")
FLOW_PERM_RE = re.compile(r"permissions:\s*\{([^}]*)\}")
FLOW_WRITE_RE = re.compile(r"([a-z-]+):\s*write\b")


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


def _line_of_key(text, key):
    pattern = re.compile(r'"%s"\s*:' % re.escape(key))
    for number, line in enumerate(text.splitlines(), 1):
        if pattern.search(line):
            return number
    return 1


def _workflow_names(root):
    base = os.path.join(root, *WORKFLOWS_REL.split("/"))
    if not os.path.isdir(base):
        return []
    return sorted(
        name
        for name in os.listdir(base)
        if name.endswith((".yml", ".yaml"))
        and os.path.isfile(os.path.join(base, name))
    )


def _write_lines(text):
    """Return (lines with any write scope, lines with contents/write-all)."""
    writes, contents = [], []
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        scopes = []
        match = WRITE_SCOPE_RE.match(line)
        if match:
            scopes = [match.group(1)]
        elif WRITE_ALL_RE.match(line):
            scopes = ["write-all"]
        else:
            flow = FLOW_PERM_RE.search(line)
            if flow:
                scopes = FLOW_WRITE_RE.findall(flow.group(1))
        for scope in scopes:
            writes.append(number)
            if scope in ("contents", "write-all"):
                contents.append(number)
    return sorted(set(writes)), sorted(set(contents))


def _push_lines(text):
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        if GIT_PUSH_RE.search(line):
            lines.append(number)
    return lines


def _local_calls(doc, rel, repo_name):
    """Return (calls, finding tuples) where calls maps target to line."""
    calls = {}
    findings = []
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    if not isinstance(jobs, dict):
        return calls, findings
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        uses = job.get("uses")
        if not isinstance(uses, str):
            continue
        match = LOCAL_USES_RE.match(uses.strip())
        if not match:
            continue
        target = match.group(1)
        line = doc.line(("jobs", job_name, "uses"), default=1)
        calls.setdefault(target, line)
        if not target.endswith((".yml", ".yaml")):
            findings.append(
                finding_tuple(
                    rel,
                    line,
                    "job `%s` calls `%s`, which is not a workflow file name"
                    % (job_name, uses),
                    repo_name,
                )
            )
    return calls, findings


def _parse_writers(text):
    """Return (writers, line, problem). A missing WRITERS set has writers None."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return None, 1, "faults.py cannot be parsed (%s); the reviewed WRITERS set cannot be read" % error
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value_node = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value_node = [node.target], node.value
        else:
            continue
        if not any(isinstance(target, ast.Name) and target.id == "WRITERS" for target in targets):
            continue
        try:
            value = ast.literal_eval(value_node)
        except (ValueError, TypeError, SyntaxError) as error:
            return None, node.lineno, "WRITERS is not a literal set of workflow file names (%s)" % error
        if isinstance(value, (set, frozenset, list, tuple)) and all(
            isinstance(item, str) for item in value
        ):
            return set(value), node.lineno, None
        return None, node.lineno, "WRITERS must be a set of workflow file names"
    return None, 1, "faults.py has no top-level WRITERS set; add the reviewed writer list"


def _check_card(name, card, line, repo_name, findings):
    """Validate one registry card's shape."""
    if not isinstance(card, dict):
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                line,
                "registry card for `%s` is not a JSON object" % name,
                repo_name,
            )
        )
        return False
    ok = True
    for field in ("kind", "lane"):
        value = card.get(field)
        if not isinstance(value, str) or not value.strip():
            findings.append(
                finding_tuple(
                    REGISTRY_REL,
                    line,
                    "registry card for `%s` needs a non-empty `%s`" % (name, field),
                    repo_name,
                )
            )
            ok = False
    if card.get("tier") not in VALID_TIERS:
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                line,
                "registry card for `%s` has tier `%s`; use one of %s"
                % (name, card.get("tier"), ", ".join(VALID_TIERS)),
                repo_name,
            )
        )
        ok = False
    for field in ("reads", "writes", "may_call", "called_by"):
        if field not in card:
            if field in ("reads", "writes"):
                findings.append(
                    finding_tuple(
                        REGISTRY_REL,
                        line,
                        "registry card for `%s` is missing the `%s` list" % (name, field),
                        repo_name,
                    )
                )
                ok = False
            continue
        value = card.get(field)
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            findings.append(
                finding_tuple(
                    REGISTRY_REL,
                    line,
                    "registry card for `%s` has a `%s` value that is not a list of names"
                    % (name, field),
                    repo_name,
                )
            )
            ok = False
    return ok


def _check_registry(
    root,
    repo_name,
    workflows,
    workflow_names,
    findings,
):
    registry_path = os.path.join(root, *REGISTRY_REL.split("/"))
    try:
        with open(registry_path, encoding="utf-8") as handle:
            registry_text = handle.read()
    except OSError as error:
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                1,
                "registry cannot be read (%s); every workflow needs a registry card"
                % (error.strerror or error),
                repo_name,
            )
        )
        return None
    try:
        data = json.loads(registry_text)
    except json.JSONDecodeError as error:
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                error.lineno or 1,
                "registry is not valid JSON (%s); fix the syntax before the guard can check it"
                % error.msg,
                repo_name,
            )
        )
        return None
    workflows_map = data.get("workflows") if isinstance(data, dict) else None
    if not isinstance(workflows_map, dict):
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                _line_of_key(registry_text, "workflows"),
                "registry needs a `workflows` object with one card per workflow file",
                repo_name,
            )
        )
        return None

    cards_ok = {}
    for name in sorted(workflows_map):
        line = _line_of_key(registry_text, name)
        cards_ok[name] = _check_card(name, workflows_map[name], line, repo_name, findings)

    actual = set(workflow_names)
    listed = set(workflows_map)
    for name in sorted(actual - listed):
        rel = "%s/%s" % (WORKFLOWS_REL, name)
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow file has no card in ecosystem/registry.json; read the workflow and add its reads, writes and tier",
                repo_name,
            )
        )
    for name in sorted(listed - actual):
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                _line_of_key(registry_text, name),
                "registry card names `%s`, but .github/workflows/%s does not exist; remove the card or fix the file name"
                % (name, name),
                repo_name,
            )
        )

    # Every workflow that declares a write permission or runs git push must say
    # what it writes in its card.
    for name, info in sorted(workflows.items()):
        if not (info["write_lines"] or info["push_lines"]):
            continue
        card = workflows_map.get(name)
        if not isinstance(card, dict) or not cards_ok.get(name):
            continue
        writes = card.get("writes")
        if isinstance(writes, list) and not any(str(item).strip() for item in writes):
            findings.append(
                finding_tuple(
                    REGISTRY_REL,
                    _line_of_key(registry_text, name),
                    "workflow `%s` declares a write permission or runs git push, but its registry card lists no writes; record what it writes"
                    % name,
                    repo_name,
                )
            )

    actual_callers = {}
    calls_by = {}
    for name, info in workflows.items():
        calls_by[name] = info["local_calls"]
        for target in info["local_calls"]:
            actual_callers.setdefault(target, set()).add(name)

    for caller, info in sorted(workflows.items()):
        card = workflows_map.get(caller)
        if not isinstance(card, dict) or not cards_ok.get(caller):
            continue
        card_line = _line_of_key(registry_text, caller)
        calls = info["local_calls"]
        may_call = card.get("may_call", [])
        may = set(may_call) if isinstance(may_call, list) else set()
        for target in sorted(set(calls) - may):
            rel = "%s/%s" % (WORKFLOWS_REL, caller)
            findings.append(
                finding_tuple(
                    rel,
                    calls[target],
                    "workflow calls ./.github/workflows/%s, but its registry card may_call does not list `%s`; add it to may_call"
                    % (target, target),
                    repo_name,
                )
            )
        for target in sorted(may - set(calls)):
            if target not in actual:
                message = (
                    "registry card may_call lists `%s`, but no workflow file named `%s` exists; fix may_call"
                    % (target, target)
                )
            else:
                message = (
                    "registry card may_call lists `%s`, but the workflow does not call ./.github/workflows/%s; fix may_call or the call"
                    % (target, target)
                )
            findings.append(finding_tuple(REGISTRY_REL, card_line, message, repo_name))

    for target in sorted(set(workflows_map) | set(actual_callers)):
        card = workflows_map.get(target)
        if not isinstance(card, dict) or not cards_ok.get(target):
            continue
        if "called_by" not in card and target not in actual_callers:
            continue
        listed_callers = card.get("called_by", [])
        listed_set = set(listed_callers) if isinstance(listed_callers, list) else set()
        actual_set = actual_callers.get(target, set())
        card_line = _line_of_key(registry_text, target)
        for caller in sorted(actual_set - listed_set):
            findings.append(
                finding_tuple(
                    REGISTRY_REL,
                    card_line,
                    "registry card for `%s` is missing direct caller `%s` in called_by; add it to called_by"
                    % (target, caller),
                    repo_name,
                )
            )
        for caller in sorted(listed_set - actual_set):
            findings.append(
                finding_tuple(
                    REGISTRY_REL,
                    card_line,
                    "registry card for `%s` lists `%s` in called_by, but that workflow does not call ./.github/workflows/%s; fix called_by"
                    % (target, caller, target),
                    repo_name,
                )
            )
    return workflows_map


def _check_writers(root, repo_name, workflows, findings):
    faults_path = os.path.join(root, *FAULTS_REL.split("/"))
    try:
        with open(faults_path, encoding="utf-8") as handle:
            faults_text = handle.read()
    except OSError as error:
        findings.append(
            finding_tuple(
                FAULTS_REL,
                1,
                "faults.py cannot be read (%s); the reviewed WRITERS set cannot be checked"
                % (error.strerror or error),
                repo_name,
            )
        )
        return
    writers, writers_line, problem = _parse_writers(faults_text)
    if problem:
        findings.append(finding_tuple(FAULTS_REL, writers_line, problem, repo_name))
        return
    expected = {
        name
        for name, info in workflows.items()
        if info["content_write_lines"] or info["push_lines"]
    }
    for name in sorted(expected - writers):
        info = workflows[name]
        lines = info["content_write_lines"] or info["push_lines"]
        rel = "%s/%s" % (WORKFLOWS_REL, name)
        findings.append(
            finding_tuple(
                rel,
                lines[0] if lines else 1,
                "workflow declares contents: write or runs git push, but is not in reviewed WRITERS in ops/hosted-gate/checks/faults.py; review its writes and add it to WRITERS with a comment",
                repo_name,
            )
        )
    for name in sorted(writers - expected):
        if name not in workflows:
            detail = "no workflow file with that name exists"
        else:
            detail = "the workflow declares no contents: write and runs no git push"
        findings.append(
            finding_tuple(
                FAULTS_REL,
                writers_line,
                "reviewed WRITERS lists `%s`, but %s; fix WRITERS or the workflow name"
                % (name, detail),
                repo_name,
            )
        )


def _check_repo(root, repo_name):
    findings = []
    registry_exists = os.path.isfile(os.path.join(root, *REGISTRY_REL.split("/")))
    faults_exists = os.path.isfile(os.path.join(root, *FAULTS_REL.split("/")))
    if not (registry_exists or faults_exists):
        return findings
    if not registry_exists:
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                1,
                "ecosystem/registry.json is missing; every workflow needs a registry card",
                repo_name,
            )
        )
    if not faults_exists:
        findings.append(
            finding_tuple(
                FAULTS_REL,
                1,
                "ops/hosted-gate/checks/faults.py is missing; the reviewed WRITERS list cannot be checked",
                repo_name,
            )
        )

    workflows = {}
    workflow_names = _workflow_names(root)
    for name in workflow_names:
        rel = "%s/%s" % (WORKFLOWS_REL, name)
        path = os.path.join(root, *rel.split("/"))
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be read (%s); its registry card and writes cannot be checked"
                    % (error.strerror or error),
                    repo_name,
                )
            )
            workflows[name] = {
                "rel": rel,
                "write_lines": [],
                "content_write_lines": [],
                "push_lines": [],
                "local_calls": {},
            }
            continue
        try:
            doc = check_workflows.load_yaml(text)
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s); its registry card and calls cannot be checked"
                    % error,
                    repo_name,
                )
            )
            doc = check_workflows.Doc({}, {})
        write_lines, content_lines = _write_lines(text)
        push_lines = _push_lines(text)
        calls, call_findings = _local_calls(doc, rel, repo_name)
        findings.extend(call_findings)
        workflows[name] = {
            "rel": rel,
            "write_lines": write_lines,
            "content_write_lines": content_lines,
            "push_lines": push_lines,
            "local_calls": calls,
        }

    if registry_exists:
        _check_registry(root, repo_name, workflows, workflow_names, findings)
    if faults_exists:
        _check_writers(root, repo_name, workflows, findings)
    return findings


def check_findings(root, repo_name=""):
    """Return every P47 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = _check_repo(root, repo_name)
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
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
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
        description="Check the VacuaInterval workflow registry and reviewed writers (%s)."
        % RULE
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
            "Read the log and fix scripts/check_vacuainterval_registry.py (%s)."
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
