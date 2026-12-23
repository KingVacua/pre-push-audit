#!/usr/bin/env python3
"""Reject workflow-level write scopes in GitHub workflows (rule P37).

A workflow-level `permissions:` block applies to every job in the file. A
write scope at that level gives every job the same write access, including a
job that only reads. Keep top-level permissions empty or read-only and grant a
write scope on the job that needs it.

Passing forms:
    no top-level permissions block
    permissions: {}
    permissions: read-all
    permissions:
      contents: read
    job-level permissions with write scopes

Failing forms:
    permissions: write-all
    permissions: {contents: write}
    permissions:
      contents: write

Rule P79 (least privilege on workflow permissions, K-93) lives in this script
too and runs as its own check in `check_all.py`. P79 reads every workflow file
and reports one finding when:

1. the workflow has no top-level `permissions:` block;
2. the workflow or a job declares `permissions: write-all`; or
3. a top-level or job-level scope is `write`, the scope is not in the script's
explicit write allowlist (`P79_WRITE_ALLOWLIST`), or no step uses that write.

The evidence is the job's steps and the actions they call, using the P73 step
and script model plus page deploy actions and `statuses` and `deployments`
endpoints. A top-level write scope is judged against the steps of jobs that
inherit the top-level block. A job that sets `jobs.<id>.permissions` replaces
the top-level block, so the job level wins and that job's steps do not justify
a top-level write. A job-level write scope is judged against that job's steps.
The allowlist is a
constant in this script, not a list in any workflow. It starts with the scopes
the 18 contract repositories use or may need: actions, checks, contents,
deployments, issues, pages, pull-requests and statuses. A write scope outside
that list fails until it is added here with step evidence.

Usage:
    python3 scripts/check_workflow_permissions.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_permissions.py <repo-root> --rule P79
    python3 scripts/check_workflow_permissions.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR, so
one run covers this repo and every listed repo it can read.

Output: one line per finding, `repo/file.yml:line: P37 what to add`, then a
count. `--rule P79` prints P79 findings instead, and `--rule all` prints both.
Exit 1 when there are findings or the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import sys

import workflow_text as check_workflows

# Loaded by name so the P73 script tracer does not walk into the P73 checker's
# own pattern tables when it traces this file from a workflow step.
job_permissions = importlib.import_module("check_job_permissions")

RULE = "P37"
CAUSE = "K-13"
CONTRACT = os.path.join("contract", "contract.json")
ROOT_PERMISSIONS = re.compile(
    r"""^(?:permissions|"permissions"|'permissions')\s*:\s*(.*?)\s*$"""
)
P79_RULE = "P79"
P79_CAUSE = "K-93"
# Write scopes P79 can justify from step evidence. A write grant on any other
# scope fails until it is added here with step evidence, so no workflow needs
# a local exemption or allowlist.
P79_WRITE_ALLOWLIST = (
    "actions",
    "checks",
    "contents",
    "deployments",
    "issues",
    "pages",
    "pull-requests",
    "statuses",
)
PAGES_ACTION_RE = re.compile(
    r"^actions/(?:configure-pages|deploy-pages|upload-pages-artifact)@", re.I
)
STATUSES_PATH_RE = re.compile(r"""[/"'`}]statuses(?:[/?"'`]|$)""")
DEPLOYMENTS_PATH_RE = re.compile(r"""[/"'`}]deployments(?:[/?"'`]|$)""")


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
        "clean run. Read the log and fix scripts/check_workflow_permissions.py."
        % (RULE, type(error).__name__, error)
    )


def _strip_comment(text):
    """Drop a YAML comment, keeping `#` inside quotes."""
    return check_workflows._strip_comment(text)


def _unquote(value):
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        body = text[1:-1]
        return body.replace("''", "'") if text[0] == "'" else body.replace('\\"', '"')
    return text


def _flow_balanced(value, lineno):
    """Fail when a scalar that starts a flow collection is not balanced."""
    stack = []
    quote = None
    i = 0
    while i < len(value):
        ch = value[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(value) and value[i + 1] == "'":
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            stack.append(ch)
        elif ch in "]}":
            wanted = "[" if ch == "]" else "{"
            if not stack or stack[-1] != wanted:
                raise ValueError("unmatched `%s` at line %d" % (ch, lineno))
            stack.pop()
        i += 1
    if quote:
        raise ValueError("unclosed quote at line %d" % lineno)
    if stack:
        raise ValueError("unclosed flow collection at line %d" % lineno)


def _validate_scalar(value, lineno):
    """Fail on an unclosed quoted scalar or flow collection."""
    text = value.strip()
    if not text:
        return
    if text[0] in "[{":
        _flow_balanced(text, lineno)
    elif text[0] in "\"'":
        quote = text[0]
        i = 1
        while i < len(text):
            ch = text[i]
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(text) and text[i + 1] == "'":
                    i += 2
                    continue
                if text[i + 1:].strip():
                    raise ValueError("unexpected text after quoted value at line %d" % lineno)
                return
            i += 1
        raise ValueError("unclosed quoted value at line %d" % lineno)


def _map_line(body):
    """Return (key, value) for a mapping line, or None when malformed."""
    match = re.match(r"^([^:#]+):(?:\s+(.*))?$", body)
    if not match:
        return None
    key = match.group(1).strip()
    if not key:
        return None
    return key, (match.group(2) or "").strip()


def validate_yaml(text):
    """Reject the common YAML mistakes that the small workflow reader ignores.

    The workflow reader in check_workflows.py is deliberately small and does
    not raise on many malformed files. This pass catches tabs in indentation,
    bad indentation, unbalanced flow collections, unclosed quoted scalars and
    lines that are neither a mapping entry nor a list item. A bad file must
    fail the check, not pass as if it had no write scopes.
    """
    raw = text.replace("\r\n", "\n").split("\n")
    meaningful = []
    i = 0
    while i < len(raw):
        line = raw[i]
        lineno = i + 1
        lead = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in lead:
            raise ValueError("tab character in indentation at line %d" % lineno)
        cleaned = _strip_comment(line)
        if not cleaned.strip():
            i += 1
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        body = cleaned.strip()
        if re.search(
            r":\s*[|>](?:[+-]?[1-9]|[1-9][+-]?|[+-])?$", body
        ) or re.match(r"^-[ ]*[|>](?:[+-]?[1-9]|[1-9][+-]?|[+-])?$", body):
            meaningful.append((lineno, indent, body))
            j = i + 1
            while j < len(raw):
                nxt = raw[j]
                if not nxt.strip():
                    j += 1
                    continue
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                if nxt_indent <= indent:
                    break
                j += 1
            i = j
            continue
        if body.startswith("-"):
            rest = body[1:].strip()
            if rest.startswith(("{", "[")):
                _flow_balanced(rest, lineno)
            elif ":" in rest:
                part = _map_line(rest)
                if part is not None:
                    _validate_scalar(part[1], lineno)
        else:
            part = _map_line(body)
            if part is None:
                raise ValueError("expected `key: value` at line %d" % lineno)
            _validate_scalar(part[1], lineno)
        meaningful.append((lineno, indent, body))
        i += 1

    if not meaningful:
        return
    if meaningful[0][1] != 0:
        raise ValueError("first line must start at column 1")
    if meaningful[0][2].startswith("-"):
        raise ValueError("workflow root must be a mapping")

    stack = [0]
    may_open = False
    for index, (lineno, indent, body) in enumerate(meaningful):
        if index:
            if indent > stack[-1]:
                if not may_open:
                    raise ValueError("unexpected indentation at line %d" % lineno)
                stack.append(indent)
            elif indent < stack[-1]:
                while stack and stack[-1] > indent:
                    stack.pop()
                if not stack or stack[-1] != indent:
                    raise ValueError("unexpected indentation at line %d" % lineno)
        if body.startswith("-"):
            rest = body[1:].strip()
            may_open = bool(rest and ":" in rest)
            if re.search(r"[|>](?:[+-]?[1-9]|[1-9][+-]?|[+-])?$", body):
                may_open = False
        else:
            part = _map_line(body)
            may_open = part is not None and part[1] == ""


def _split_flow(text):
    """Split a flow mapping on commas outside quoted values."""
    return check_workflows._split_flow(text)


def _check_scope(scope, value, line, rel, repo_name, findings):
    """Add a finding when one permission scope grants write access."""
    scope = _unquote(scope)
    clean_value = _unquote(value).lower()
    if clean_value in ("write", "write-all"):
        findings.append(
            finding_tuple(
                rel,
                line,
                "workflow-level permissions grant write scope `%s`. Set top-level "
                "`permissions: {}` or read-only scopes and move write scopes to the job "
                "that needs them (%s)." % (scope, CAUSE),
                repo_name,
            )
        )
    elif clean_value not in ("read", "none"):
        raise ValueError(
            "invalid permissions value for `%s` at line %d: `%s`" % (scope, line, value)
        )


def _permission_findings(rel, text, repo_name):
    """Return findings for every workflow-level write scope in one file."""
    raw = text.replace("\r\n", "\n").split("\n")
    found = []
    seen_root = 0
    for index, raw_line in enumerate(raw):
        cleaned = _strip_comment(raw_line)
        if not cleaned.strip() or cleaned[:1].isspace():
            continue
        match = ROOT_PERMISSIONS.match(cleaned.strip())
        if not match:
            continue
        seen_root += 1
        lineno = index + 1
        if seen_root > 1:
            raise ValueError("duplicate top-level permissions key at line %d" % lineno)
        rest = match.group(1).strip()
        if rest == "":
            entries = []
            j = index + 1
            while j < len(raw):
                child = _strip_comment(raw[j])
                if not child.strip():
                    j += 1
                    continue
                if child[:1] not in (" ", "\t"):
                    break
                part = _map_line(child.strip())
                if part is None:
                    raise ValueError("expected a permission scope at line %d" % (j + 1))
                entries.append((j + 1, part[0], part[1]))
                j += 1
            for line, scope, value in entries:
                _check_scope(scope, value, line, rel, repo_name, found)
            continue
        value = _unquote(rest)
        lower = value.lower()
        if lower in ("read-all", "none", "null", "~"):
            continue
        if lower == "write-all":
            found.append(
                finding_tuple(
                    rel,
                    lineno,
                    "workflow-level permissions grant write scope `write-all`. Set top-level "
                    "`permissions: {}` or read-only scopes and move write scopes to the job "
                    "that needs them (%s)." % CAUSE,
                    repo_name,
                )
            )
            continue
        if value.startswith("{") and value.endswith("}"):
            inner = value[1:-1].strip()
            if not inner:
                continue
            for piece in _split_flow(inner):
                if ":" not in piece:
                    raise ValueError(
                        "expected `scope: access` in permissions mapping at line %d" % lineno
                    )
                scope, access = piece.split(":", 1)
                _check_scope(scope, access, lineno, rel, repo_name, found)
            continue
        raise ValueError(
            "invalid top-level permissions value at line %d: `%s`" % (lineno, rest)
        )
    return found


def p79_finding_tuple(rel, line, message, repo_name):
    """One P79 finding as the tuple that check_all.py uses."""
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), P79_RULE, "%s (%s)." % (text, P79_CAUSE))


def _p79_scope_line(raw, permissions_line, scope):
    """Return the line of one scope under a `permissions:` line, else that line."""
    start = max(0, int(permissions_line) - 1)
    if start >= len(raw):
        return int(permissions_line)
    base_indent = len(raw[start]) - len(raw[start].lstrip(" "))
    pattern = re.compile(r"^\s+%s\s*:" % re.escape(scope))
    for index in range(start + 1, len(raw)):
        line = raw[index]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= base_indent:
            break
        if pattern.match(line):
            return index + 1
    return int(permissions_line)


def _p79_job_needs(root, job, cache):
    """Return the scopes one job's steps and actions need as write or read."""
    needs = {}
    try:
        found = job_permissions._job_needs(root, job, cache)
    except Exception:  # noqa: BLE001 - keep the grant check safe on odd steps
        found = {}
    for scope, access in found.items():
        if scope == "_reasons":
            continue
        if needs.get(scope) != "write":
            if access == "write" or scope not in needs:
                needs[scope] = access
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    for step in steps:
        if not isinstance(step, dict):
            continue
        uses = str(step.get("uses") or "").strip()
        if PAGES_ACTION_RE.match(uses):
            needs["pages"] = "write"
        run = check_workflows.run_text(step)
        if not run:
            continue
        if STATUSES_PATH_RE.search(run) and job_permissions._has_write_marker(run):
            needs["statuses"] = "write"
        if DEPLOYMENTS_PATH_RE.search(run) and job_permissions._has_write_marker(run):
            needs["deployments"] = "write"
    return needs


def _p79_write_problem(scope, needs):
    """Return the reason a write grant fails, or None when evidence covers it."""
    if scope not in P79_WRITE_ALLOWLIST:
        return "allowlist"
    if needs.get(scope) == "write":
        return None
    if needs.get(scope) == "read":
        return "read-only"
    return "unused"


def _p79_problem_text(scope, problem, inherited=False):
    if problem == "allowlist":
        return (
            "`%s: write` is not in the P79 write allowlist; remove it or add `%s` "
            "to the script allowlist with step evidence" % (scope, scope)
        )
    if problem == "read-only":
        if inherited:
            return (
                "steps in jobs that inherit the top-level block only read `%s`; change "
                "`%s: write` to `%s: read` or remove it" % (scope, scope, scope)
            )
        return "steps only read `%s`; change `%s: write` to `%s: read` or remove it" % (
            scope,
            scope,
            scope,
        )
    if inherited:
        return (
            "no step in a job that inherits the top-level block uses a `%s` write; "
            "remove `%s: write` or change it to `%s: read`" % (scope, scope, scope)
        )
    return "no step uses a `%s` write; remove `%s: write` or change it to `%s: read`" % (
        scope,
        scope,
        scope,
    )


def _p79_override_text(scope, overrides):
    """Name the jobs whose job-level permissions replace a top-level scope."""
    parts = []
    for job_name, own in overrides:
        if own == "read-all":
            parts.append("job `%s` sets `permissions: read-all`" % job_name)
            continue
        if not isinstance(own, dict):
            continue
        access = own.get(scope)
        if access is None:
            parts.append(
                "job `%s` sets its own `permissions:` block without `%s` (effective `%s: none`)"
                % (job_name, scope, scope)
            )
        else:
            parts.append("job `%s` sets `%s: %s`" % (job_name, scope, access))
    return " and ".join(parts)


def _p79_workflow_findings(root, doc, rel, text, cache, repo_name):
    """Return every P79 finding in one workflow file."""
    data = doc.data if isinstance(doc.data, dict) else {}
    raw = text.replace("\r\n", "\n").split("\n")
    jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) else {}
    findings = []
    if "permissions" not in data:
        findings.append(
            p79_finding_tuple(
                rel,
                1,
                "workflow has no top-level `permissions:` block; add `permissions: {}` "
                "or the read-only scopes it needs so every job starts with no write scope",
                repo_name,
            )
        )
    else:
        top_line = doc.line(("permissions",), 1)
        top = job_permissions.parse_permissions(data.get("permissions"))
        if top == "write-all":
            findings.append(
                p79_finding_tuple(
                    rel,
                    top_line,
                    "workflow declares `permissions: write-all`; replace it with "
                    "`permissions: {}` and grant only the scopes each job uses under "
                    "job `permissions:` blocks",
                    repo_name,
                )
            )
        elif isinstance(top, dict):
            file_needs = {}
            overrides = []
            for job_name, job in sorted(jobs.items()):
                if not isinstance(job, dict):
                    continue
                own = (
                    job_permissions.parse_permissions(job.get("permissions"))
                    if "permissions" in job
                    else None
                )
                if own is not None:
                    overrides.append((job_name, own))
                    continue
                for scope, access in _p79_job_needs(root, job, cache).items():
                    if file_needs.get(scope) != "write":
                        if access == "write" or scope not in file_needs:
                            file_needs[scope] = access
            for scope, access in sorted(top.items()):
                if access != "write":
                    continue
                problem = _p79_write_problem(scope, file_needs)
                if problem is None:
                    continue
                line = _p79_scope_line(raw, top_line, scope)
                override_text = _p79_override_text(scope, overrides)
                base_text = _p79_problem_text(scope, problem, inherited=bool(override_text))
                if override_text:
                    message = (
                        "workflow grants `%s: write`; %s; job-level `permissions:` replaces "
                        "the top-level block, so the job level wins; %s"
                        % (scope, override_text, base_text)
                    )
                else:
                    message = "workflow grants `%s: write` but %s" % (scope, base_text)
                findings.append(p79_finding_tuple(rel, line, message, repo_name))
    for job_name, job in sorted(jobs.items()):
        if not isinstance(job, dict) or "permissions" not in job:
            continue
        job_line = doc.line(("jobs", job_name), 1)
        own_line = doc.line(("jobs", job_name, "permissions"), job_line)
        own = job_permissions.parse_permissions(job.get("permissions"))
        if own == "write-all":
            findings.append(
                p79_finding_tuple(
                    rel,
                    own_line,
                    "job `%s` declares `permissions: write-all`; grant only the scopes "
                    "its steps use under the job `permissions:` block" % job_name,
                    repo_name,
                )
            )
            continue
        if not isinstance(own, dict):
            continue
        needs = _p79_job_needs(root, job, cache)
        for scope, access in sorted(own.items()):
            if access != "write":
                continue
            problem = _p79_write_problem(scope, needs)
            if problem is None:
                continue
            line = _p79_scope_line(raw, own_line, scope)
            findings.append(
                p79_finding_tuple(
                    rel,
                    line,
                    "job `%s` grants `%s: write` but %s"
                    % (job_name, scope, _p79_problem_text(scope, problem)),
                    repo_name,
                )
            )
    return findings


def check_p79_findings(root, repo_name=""):
    """Return every P79 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            p79_finding_tuple(
                rel, 1, "%s Workflow permissions cannot be checked" % problem, repo_name
            )
        )
    cache = {}
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            text = check_workflows.read_workflow_file(path)
        except check_workflows.WorkflowReadError as error:
            findings.append(
                p79_finding_tuple(
                    rel,
                    1,
                    "workflow %s Workflow permissions cannot be checked" % error,
                    repo_name,
                )
            )
            continue
        is_flow_root, flow_problem = check_workflows.flow_root_state(text)
        if is_flow_root:
            if flow_problem is not None:
                findings.append(
                    p79_finding_tuple(
                        rel,
                        1,
                        "workflow cannot be parsed (%s). Workflow permissions cannot be checked"
                        % flow_problem,
                        repo_name,
                    )
                )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
            findings.extend(_p79_workflow_findings(root, doc, rel, text, cache, repo_name))
        except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
            findings.append(
                p79_finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Workflow permissions cannot be checked"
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


def check_p79(root, repo_name=""):
    """Return P79 finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_p79_findings(root, repo_name)
        if rule == P79_RULE
    ]


def check_findings(root, repo_name=""):
    """Return every P37 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Workflow permissions cannot be checked." % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            text = check_workflows.read_workflow_file(path)
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s Workflow permissions cannot be checked." % error,
                    repo_name,
                )
            )
            continue
        is_flow_root, flow_problem = check_workflows.flow_root_state(text)
        if is_flow_root:
            if flow_problem is not None:
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "workflow cannot be parsed (%s). Workflow permissions cannot be checked."
                        % flow_problem,
                        repo_name,
                    )
                )
            continue
        try:
            validate_yaml(text)
            doc = check_workflows.load_yaml(text, strict=True)
            findings.extend(_permission_findings(rel, text, repo_name))
            problem = check_workflows.workflow_structure_problem(doc)
            if problem:
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "%s. Workflow permissions cannot be checked." % problem,
                        repo_name,
                    )
                )
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Workflow permissions cannot be checked."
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
    """Return a list of finding lines in the format the checker uses."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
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
        description="Reject workflow-level write scopes in GitHub workflows."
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
    parser.add_argument(
        "--rule",
        choices=("P37", "P79", "all"),
        default="P37",
        help="findings to print: P37 (default), P79, or all",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1

    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))

    def selected(target, name):
        if args.rule == "P37":
            return check_findings(target, name)
        if args.rule == "P79":
            return check_p79_findings(target, name)
        return check_findings(target, name) + check_p79_findings(target, name)

    try:
        findings = selected(root, repo_name)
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
                findings.extend(selected(clone, listed))
        findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        rules = "P37 and P79" if args.rule == "all" else args.rule
        causes = {
            "P37": CAUSE,
            "P79": P79_CAUSE,
            "all": "%s and %s" % (CAUSE, P79_CAUSE),
        }[args.rule]
        findings = [
            (
                "checker",
                1,
                rules,
                "the check itself failed (%s: %s). A run that fails is not a clean run. "
                "Read the log and fix scripts/check_workflow_permissions.py (%s)."
                % (type(error).__name__, check_workflows.short_text(error), causes),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
