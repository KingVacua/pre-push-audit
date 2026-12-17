#!/usr/bin/env python3
"""Check VacuaInterval privileged writers stay owner-only and manual (rule P48).

This covers cause K-32.

A workflow is a privileged writer when its registry card records an
environment secret (`environment-secret`), a branch write (`branch`), a write
to `main` through the GitHub API (a main/ref write tag or a note saying so), or
when the workflow file itself contains a secret write or a GitHub API update to
`main` (even without those registry marks).

For each privileged writer P48 requires:

1. The privileged write path runs only on `workflow_dispatch`. The workflow may
   keep read-only check jobs on `push` or `pull_request` only when every job
   that can perform a privileged write has an `if:` condition that requires
   `github.event_name == 'workflow_dispatch'`. Schedule, workflow_run and other
   triggers fail.
2. The registry tier is `owner-only`.
3. The workflow has an explicit plain review note, in the registry card
   `note` field or a `# Review note:` workflow comment, that says what it
   writes and names the token or secret it uses.

When the declared permissions block is narrower than the recorded writes, the
finding includes the permissions block as evidence so the mismatch stays
visible (for example an environment-secret writer that only declares
`contents: read`).

Repositories without `ecosystem/registry.json` or
`ops/hosted-gate/checks/faults.py` are skipped. Plain Python 3, no third-party
packages.

Usage:
    python3 scripts/check_privileged_writers.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_privileged_writers.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_workflows

RULE = "P48"
CAUSE = "K-32"
CONTRACT = os.path.join("contract", "contract.json")
REGISTRY_REL = "ecosystem/registry.json"
FAULTS_REL = "ops/hosted-gate/checks/faults.py"
WORKFLOWS_REL = ".github/workflows"

GATE_RE = re.compile(r"github\.event_name\s*==\s*['\"]workflow_dispatch['\"]")
SECRET_WRITE_RE = re.compile(
    r"(?i)(?:\bgh\s+secret\s+(?:set|delete)\b|\bsetup_tool\.py\s+secret\b|"
    r"/actions/secrets\b|/environments/[^/\s]+/secrets\b)"
)
MAIN_API_RE = re.compile(
    r"(?i)(?:\bgit/refs/heads/main\b|/git/refs/heads/main\b|"
    r"api\.github\.com[^\n]{0,120}\bmain\b|"
    r"\bPATCH\b[^\n]{0,120}\brefs/heads/main\b|"
    r"\brefs/heads/main\b[^\n]{0,120}\bPATCH\b)"
)
MAIN_NOTE_RE = re.compile(
    r"(?i)\bmain\b.{0,120}\b(?:github\s+api|api)\b|"
    r"\b(?:github\s+api|api)\b.{0,120}\bmain\b"
)
WRITE_VERB_RE = re.compile(
    r"(?i)\b(?:write|writes|store|stores|set|sets|update|updates|apply|applies|"
    r"patch|push|pushes|commit|commits|delete|deletes|replace|replaces|upload|"
    r"uploads|create|creates|modify|modifies)\b"
)
ENV_WRITE_WORD_RE = re.compile(r"(?i)\b(?:environment|secret|secrets|actions)\b")
NAMED_TARGET_RE = re.compile(r"\b[A-Z][A-Z0-9_]{3,}\b")
BRANCH_WRITE_WORD_RE = re.compile(r"(?i)\b(?:main|branch|ref|refs|repository|api)\b")
REVIEW_COMMENT_RE = re.compile(r"(?im)^\s*#\s*review note:\s*(.+?)\s*$")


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


def _code_text(text):
    """Blank comment lines while keeping line numbers."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("#"):
            out.append("\n" if line.endswith("\n") else "")
        else:
            out.append(line)
    return "".join(out)


def _line_at(text, offset):
    return text.count("\n", 0, offset) + 1


def _token_candidates(text):
    candidates = set()
    for match in re.finditer(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_]*)", text):
        candidates.add(match.group(1))
    if re.search(r"\bgithub\.token\b", text):
        candidates.update(("github.token", "GITHUB_TOKEN"))
    for line in text.splitlines():
        match = re.match(
            r"^\s*([A-Z][A-Z0-9_]*(?:TOKEN|SECRET|KEY|PASSWORD))\s*:", line
        )
        if match:
            candidates.add(match.group(1))
    if not candidates:
        candidates.update(("github.token", "GITHUB_TOKEN"))
    return candidates


def _trigger_names(doc):
    value = doc.data.get("on")
    if isinstance(value, str):
        return {value.strip()}
    if isinstance(value, list):
        return {str(item).strip() for item in value if isinstance(item, str)}
    if isinstance(value, dict):
        return {str(key).strip() for key in value}
    return set()


def _permissions_info(text):
    """Return (blocks, write_scopes, write_all).

    blocks is a list of (start_line, end_line, one_line_text).
    """
    blocks = []
    write_scopes = set()
    write_all = False
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        raw = lines[index]
        if raw.lstrip().startswith("#"):
            index += 1
            continue
        match = re.match(r"^(\s*)permissions:\s*(.*)$", raw)
        if not match:
            index += 1
            continue
        indent = len(match.group(1))
        rest = match.group(2).strip()
        start = index + 1
        end = start
        pieces = [raw.strip()]
        if rest.startswith("{"):
            for scope, level in re.findall(r"([a-z-]+):\s*(read|write|none)", rest):
                if level == "write":
                    write_scopes.add(scope)
        elif rest in ("write-all", "read-all"):
            if rest == "write-all":
                write_all = True
        elif rest == "":
            cursor = index + 1
            while cursor < len(lines):
                nxt = lines[cursor]
                if nxt.strip() == "":
                    break
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                if nxt_indent <= indent:
                    break
                pieces.append(nxt.strip())
                end = cursor + 1
                scope_match = re.match(
                    r"^([a-z-]+):\s*(read|write|none)\s*$", nxt.strip()
                )
                if scope_match and scope_match.group(2) == "write":
                    write_scopes.add(scope_match.group(1))
                cursor += 1
            index = cursor
            blocks.append((start, end, " ".join(pieces)))
            continue
        blocks.append((start, end, " ".join(pieces)))
        index += 1
    return blocks, write_scopes, write_all


def _narrow_permissions(flags, write_scopes, write_all):
    missing = []
    if flags & {"branch", "main-api"}:
        if not (write_all or "contents" in write_scopes):
            missing.append("contents: write")
    if "environment-secret" in flags:
        if not (
            write_all
            or "actions" in write_scopes
            or "secrets" in write_scopes
        ):
            missing.append("actions: write (or a custom secret token outside permissions)")
    return missing


def _permissions_evidence(blocks, missing):
    if not blocks:
        return (
            "declared permissions are narrower than recorded writes (missing %s); "
            "permissions block: none declared"
            % ", ".join(missing)
        )
    rendered = []
    for start, end, block in blocks:
        where = "lines %d-%d" % (start, end) if end > start else "line %d" % start
        rendered.append("%s: %s" % (where, block))
    return (
        "declared permissions are narrower than recorded writes (missing %s); "
        "permissions block %s"
        % (", ".join(missing), "; ".join(rendered))
    )


def _job_is_writer(job):
    perms = job.get("permissions")
    if isinstance(perms, str) and perms.strip() == "write-all":
        return True
    if isinstance(perms, dict) and any(
        str(level).strip().lower() == "write" for level in perms.values()
    ):
        return True
    text = json.dumps(job, sort_keys=True)
    return bool(SECRET_WRITE_RE.search(text) or MAIN_API_RE.search(text))


def _job_dispatch_gated(job):
    condition = job.get("if")
    return isinstance(condition, str) and bool(GATE_RE.search(condition))


def _privilege_reasons(card, text, code):
    flags = set()
    reasons = []

    def add(kind, reason):
        flags.add(kind)
        if reason not in reasons:
            reasons.append(reason)

    if isinstance(card, dict):
        writes = card.get("writes")
        if isinstance(writes, list):
            for item in writes:
                tag = str(item).strip()
                norm = tag.lower()
                if (
                    "environment" in norm
                    and "secret" in norm
                    or norm in ("env-secret", "actions-secret", "repository-secret")
                ):
                    add("environment-secret", "registry writes include `%s`" % tag)
                elif "branch" in norm:
                    add("branch", "registry writes include `%s`" % tag)
                elif "main" in norm or norm in ("repository-content", "git-ref", "refs"):
                    add("main-api", "registry writes include `%s`" % tag)
        note = card.get("note")
        if isinstance(note, str) and MAIN_NOTE_RE.search(note):
            add("main-api", "registry note records an update to `main` through the GitHub API")
        if isinstance(note, str) and re.search(r"(?i)\benvironment[- ]secrets?\b", note):
            add("environment-secret", "registry note records an environment secret write")

    secret_match = SECRET_WRITE_RE.search(code)
    if secret_match:
        snippet = secret_match.group(0)
        add(
            "environment-secret",
            "workflow contains a secret write near line %d (`%s`)"
            % (_line_at(code, secret_match.start()), snippet),
        )
    main_match = MAIN_API_RE.search(code)
    if main_match:
        snippet = main_match.group(0)
        add(
            "main-api",
            "workflow contains a GitHub API update to `main` near line %d (`%s`)"
            % (_line_at(code, main_match.start()), snippet),
        )
    return flags, reasons


def _review_note(card, text, card_line, workflow_rel):
    """Return (note_text, source_rel, source_line)."""
    card_note = ""
    if isinstance(card, dict) and isinstance(card.get("note"), str):
        card_note = card["note"].strip()
    comments = []
    first_comment_line = 1
    for match in REVIEW_COMMENT_RE.finditer(text):
        comments.append(match.group(1).strip())
        if len(comments) == 1:
            first_comment_line = _line_at(text, match.start())
    if card_note and comments:
        return " ".join([card_note, *comments]), REGISTRY_REL, card_line
    if card_note:
        return card_note, REGISTRY_REL, card_line
    if comments:
        return " ".join(comments), workflow_rel, first_comment_line
    if isinstance(card, dict):
        return "", REGISTRY_REL, card_line
    return "", workflow_rel, 1


def _check_workflow(root, name, card, registry_text, repo_name):
    findings = []
    rel = "%s/%s" % (WORKFLOWS_REL, name)
    path = os.path.join(root, *rel.split("/"))
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow cannot be read (%s); its privileged writes cannot be checked"
                % (error.strerror or error),
                repo_name,
            )
        ]
    try:
        doc = check_workflows.load_yaml(text)
    except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
        return [
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s); its privileged writes cannot be checked"
                % error,
                repo_name,
            )
        ]
    code = _code_text(text)
    flags, reasons = _privilege_reasons(card, text, code)
    if not flags:
        return []
    reason_text = "; ".join(reasons)
    blocks, write_scopes, write_all = _permissions_info(text)
    missing_scopes = _narrow_permissions(flags, write_scopes, write_all)
    evidence = _permissions_evidence(blocks, missing_scopes) if missing_scopes else ""

    def add(target_rel, line, message):
        if evidence:
            message = "%s. Evidence: %s" % (message.rstrip("."), evidence)
        findings.append(finding_tuple(target_rel, line, message, repo_name))

    # 1. Trigger: privileged writes only from workflow_dispatch.
    triggers = _trigger_names(doc)
    on_line = doc.line(("on",), default=1)
    if triggers != {"workflow_dispatch"}:
        if "workflow_dispatch" not in triggers:
            add(
                rel,
                on_line,
                "privileged writer workflow `%s` must run its write path only on workflow_dispatch; triggers are %s"
                % (name, ", ".join(sorted(triggers)) or "(none)"),
            )
        else:
            wrong_triggers = sorted(triggers - {"push", "pull_request", "workflow_dispatch"})
            if wrong_triggers:
                add(
                    rel,
                    on_line,
                    "privileged writer workflow `%s` includes trigger `%s`; only workflow_dispatch is allowed for privileged writes (read-only push/pull_request jobs may stay only when every privileged job is dispatch-gated)"
                    % (name, "`, `".join(wrong_triggers)),
                )
            extras = sorted(triggers - {"workflow_dispatch"})
            if extras:
                jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
                jobs = jobs if isinstance(jobs, dict) else {}
                writer_jobs = [
                    job_name
                    for job_name, job in jobs.items()
                    if isinstance(job, dict) and _job_is_writer(job)
                ]
                if not writer_jobs:
                    writer_jobs = [job_name for job_name, job in jobs.items() if isinstance(job, dict)]
                ungated = [
                    job_name for job_name in writer_jobs if not _job_dispatch_gated(jobs[job_name])
                ]
                if ungated:
                    first = ungated[0]
                    line = doc.line(
                        ("jobs", first, "if"), default=doc.line(("jobs", first), default=on_line)
                    )
                    add(
                        rel,
                        line,
                        "privileged writer workflow `%s` can run job `%s` on triggers `%s` without `if: github.event_name == 'workflow_dispatch'`; each job that can perform a privileged write must be dispatch-only"
                        % (name, "`, `".join(ungated), "`, `".join(extras)),
                    )

    # 2. Registry tier must be owner-only.
    if not isinstance(card, dict):
        add(
            rel,
            1,
            "privileged writer workflow `%s` has no registry card (%s); add an owner-only registry card with a plain review note"
            % (name, reason_text),
        )
        card_line = 1
    else:
        card_line = _line_of_key(registry_text, name)
        tier = card.get("tier")
        if tier != "owner-only":
            add(
                REGISTRY_REL,
                card_line,
                "privileged writer workflow `%s` is recorded as %s, but its registry tier is `%s`; set the tier to owner-only"
                % (name, reason_text, tier),
            )

    # 3. Explicit plain review note naming what it writes and which token/secret.
    note_text, note_rel, note_line = _review_note(card, text, card_line, rel)
    if not note_text:
        add(
            note_rel,
            note_line,
            "privileged writer workflow `%s` (%s) has no plain review note; add a registry card `note` or `# Review note:` comment naming what it writes and which token or secret it uses"
            % (name, reason_text),
        )
    else:
        note_problems = []
        if not WRITE_VERB_RE.search(note_text):
            note_problems.append("does not state what it writes")
        candidates = _token_candidates(code)
        without_tokens = note_text
        for candidate in sorted(candidates, key=len, reverse=True):
            without_tokens = re.sub(re.escape(candidate), " ", without_tokens, flags=re.I)
        if "environment-secret" in flags and not (
            ENV_WRITE_WORD_RE.search(without_tokens)
            or NAMED_TARGET_RE.search(without_tokens)
        ):
            note_problems.append("does not name the environment secret it writes")
        if flags & {"branch", "main-api"} and not BRANCH_WRITE_WORD_RE.search(without_tokens):
            note_problems.append("does not name the branch, main ref or API target it writes")
        if not any(candidate.lower() in note_text.lower() for candidate in candidates):
            note_problems.append(
                "does not name the token or secret it uses (workflow uses %s)"
                % ", ".join(sorted(candidates))
            )
        if note_problems:
            add(
                note_rel,
                note_line,
                "privileged writer workflow `%s` review note %s"
                % (name, "; ".join(note_problems)),
            )
    return findings


def _check_repo(root, repo_name):
    findings = []
    registry_path = os.path.join(root, *REGISTRY_REL.split("/"))
    faults_path = os.path.join(root, *FAULTS_REL.split("/"))
    registry_exists = os.path.isfile(registry_path)
    faults_exists = os.path.isfile(faults_path)
    if not (registry_exists or faults_exists):
        return findings
    if not registry_exists:
        findings.append(
            finding_tuple(
                REGISTRY_REL,
                1,
                "ecosystem/registry.json is missing; privileged writers cannot be checked",
                repo_name,
            )
        )
        return findings
    try:
        with open(registry_path, encoding="utf-8") as handle:
            registry_text = handle.read()
    except OSError as error:
        return [
            finding_tuple(
                REGISTRY_REL,
                1,
                "registry cannot be read (%s); privileged writers cannot be checked"
                % (error.strerror or error),
                repo_name,
            )
        ]
    try:
        data = json.loads(registry_text)
    except json.JSONDecodeError as error:
        return [
            finding_tuple(
                REGISTRY_REL,
                error.lineno or 1,
                "registry is not valid JSON (%s); privileged writers cannot be checked"
                % error.msg,
                repo_name,
            )
        ]
    cards = data.get("workflows") if isinstance(data, dict) else None
    if not isinstance(cards, dict):
        return [
            finding_tuple(
                REGISTRY_REL,
                _line_of_key(registry_text, "workflows"),
                "registry needs a `workflows` object; privileged writers cannot be checked",
                repo_name,
            )
        ]
    for name in _workflow_names(root):
        findings.extend(
            _check_workflow(root, name, cards.get(name), registry_text, repo_name)
        )
    return findings


def check_findings(root, repo_name=""):
    """Return every P48 finding in one checkout as tuples for check_all.py."""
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
        description="Check VacuaInterval privileged writers stay manual and owner-only (%s)."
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
            "Read the log and fix scripts/check_privileged_writers.py (%s)."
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
