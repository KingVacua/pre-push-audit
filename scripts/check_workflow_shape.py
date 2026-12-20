#!/usr/bin/env python3
"""Reject workflow-shape traps that waste CI time or skip code checks.

Rule P54: a workflow that runs a checker or test suite must not limit its
`push` or `pull_request` `paths:` filter to files under `.github/` while the
repository has code outside `.github/`. A code change would then start no
check.

Rule P55: one job must not run the same script with the same arguments, the
same test or checker command, or the same step command more than once. A job
that repeats checks wastes minutes and can hit its timeout.

The rules are narrow so clean repositories do not fail. P54 looks only at
`push` and `pull_request` `paths:` lists where every positive pattern is under
`.github/`, and only when the checkout has code outside `.github/`. P55 skips
heredoc bodies, comments, shell control lines, mutually exclusive `if:` steps,
and calls to the same script with different arguments so multi-mode scripts
pass. Jobs that call reusable workflows with `uses:` and literal `if: false`
steps are skipped. A file that cannot be parsed is skipped here; rule P43
reports the parse problem.

Usage:
    python3 scripts/check_workflow_shape.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_shape.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P54 or P55 what is wrong and
how to fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import re
import sys

import workflow_text as check_workflows

RULE_PATH = "P54"
RULE_DUPLICATE = "P55"
RULE_SELF_CHECK = "P64"
CAUSE = "K-71"
CAUSE_SELF_CHECK = "K-83"
CONTRACT = os.path.join("contract", "contract.json")
CODE_SUFFIXES = (
    ".py",
    ".sh",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rs",
    ".gd",
    ".sol",
    ".rb",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".cs",
    ".php",
    ".swift",
    ".kt",
    ".lua",
    ".sql",
)
SKIP_DIRS = {
    ".git",
    ".github",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}
INTERPRETERS = r"python(?:\d+(?:\.\d+)?)?|bash|sh|dash|zsh|node|ruby|perl|php"
SCRIPT_RE = re.compile(
    r"^(?:sudo\s+)?(?:" + INTERPRETERS + r")\s+"
    r"(?P<script>(?:\./)?[A-Za-z0-9_.@+/-]+\.(?:py|sh|js|mjs|cjs|ts|rb|pl|php|gd))"
    r"(?P<args>(?:\s+.*)?)$"
)
RUNNER_RE = re.compile(
    r"^(?:"
    r"python(?:\d+(?:\.\d+)?)?\s+-m\s+(?:pytest|unittest|tox|nox)"
    r"|pytest|tox|nox|ruff|mypy|eslint|shellcheck|bats"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test"
    r"|go\s+test|cargo\s+test|make\s+(?:test|check)"
    r")\b"
)
TEST_WORD_RE = re.compile(
    r"(?i)\b(?:pytest|unittest|tox|nox|bats|jest|vitest|mocha|karma|rspec)\b"
    r"|\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test\b"
    r"|\b(?:go|cargo)\s+test\b|\bmake\s+(?:test|check)\b"
)
CHECK_SCRIPT_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9_.@+/-]+/)?"
    r"([A-Za-z0-9_.-]*(?:check|checks|checker|test|tests|audit|lint)[A-Za-z0-9_.-]*)"
    r"\.(?:py|sh|js|ts|mjs|cjs|gd)\b"
)
ENV_ASSIGN_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)+")
HEREDOC_RE = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, rule, message, repo_name, cause=CAUSE):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (
        label_of(rel, repo_name),
        int(line),
        rule,
        "%s (%s)." % (text, cause),
    )


def finding(rel, line, rule, message, repo_name, cause=CAUSE):
    label, number, rule_name, text = finding_tuple(rel, line, rule, message, repo_name, cause)
    return "%s:%d: %s %s" % (label, number, rule_name, text)


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_workflow_shape.py (%s)."
        % (RULE_PATH, type(error).__name__, error, CAUSE)
    )


def _rel(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _never_runs(value):
    if value is False:
        return True
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in ("false", "0", "no"):
            return True
        if re.fullmatch(r"\$\{\{\s*false\s*\}\}", text, re.I):
            return True
    return False


def _strip_inline_comment(command):
    out = []
    quote = None
    index = 0
    while index < len(command):
        char = command[index]
        if quote:
            out.append(char)
            if quote == "'":
                if char == "'":
                    quote = None
            else:
                if char == "\\" and index + 1 < len(command):
                    out.append(command[index + 1])
                    index += 2
                    continue
                if char == '"':
                    quote = None
            index += 1
            continue
        if char in "'\"":
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            out.append(char)
            out.append(command[index + 1])
            index += 2
            continue
        if char == "#" and (index == 0 or command[index - 1] in " \t;|&()"):
            break
        out.append(char)
        index += 1
    return "".join(out)


def _clean_script_path(value):
    text = str(value or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _normalize_command(value):
    return " ".join(value.strip().split())


def _strip_env_prefix(command):
    previous = None
    while previous != command:
        previous = command
        command = ENV_ASSIGN_RE.sub("", command)
        if command.startswith("env "):
            command = command[4:].lstrip()
    return command


def _split_segments(text):
    """Split one shell line at command separators outside quotes."""
    segments = []
    buf = []
    quote = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            buf.append(char)
            if quote == "'":
                if char == "'":
                    quote = None
            else:
                if char == "\\" and index + 1 < len(text):
                    buf.append(text[index + 1])
                    index += 2
                    continue
                if char == '"':
                    quote = None
            index += 1
            continue
        if char in "'\"":
            quote = char
            buf.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(text):
            buf.append(char)
            buf.append(text[index + 1])
            index += 2
            continue
        if char == "&" and index + 1 < len(text) and text[index + 1] == "&":
            segments.append("".join(buf))
            buf = []
            index += 2
            continue
        if char == "|" and index + 1 < len(text) and text[index + 1] == "|":
            segments.append("".join(buf))
            buf = []
            index += 2
            continue
        if char in ";|":
            segments.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    segments.append("".join(buf))
    return segments


def _logical_lines(run):
    """Yield (start_index, raw_line, logical_line) for a run block, skipping heredocs."""
    lines = run.split("\n")
    out = []
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        match = HEREDOC_RE.search(stripped)
        if match:
            terminator = match.group(1)
            index += 1
            while index < len(lines):
                if lines[index].strip().lstrip("\t") == terminator:
                    index += 1
                    break
                index += 1
            continue
        logical = raw.rstrip()
        start_index = index
        start_raw = raw
        index += 1
        while logical.rstrip().endswith("\\") and index < len(lines):
            logical = logical.rstrip()[:-1].rstrip() + " " + lines[index].strip()
            index += 1
        out.append((start_index, start_raw, logical))
    return out


def _run_line(doc, spath, raw_line=None):
    path = spath + ("run",)
    if raw_line:
        return check_workflows.line_in_block(doc, path, raw_line.strip())
    if (path + ("#block",)) in doc.lines:
        return doc.lines[path + ("#block",)]
    return doc.line(path)


def _command_key(segment):
    text = _normalize_command(segment)
    if not text:
        return None
    text = _strip_inline_comment(text).strip()
    if not text:
        return None
    text = _strip_env_prefix(text)
    for prefix in ("then ", "else ", "do ", "! "):
        if text.startswith(prefix):
            text = text[len(prefix):].lstrip()
    if not text:
        return None
    match = SCRIPT_RE.match(text)
    if match:
        script = _clean_script_path(match.group("script"))
        args = _normalize_command(match.group("args") or "")
        return ("script", script, args)
    if RUNNER_RE.match(text):
        return ("command", text)
    return None


def _has_code_outside_github(root):
    root_real = os.path.realpath(root)
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        base_real = os.path.realpath(base)
        try:
            if os.path.commonpath([root_real, base_real]) != root_real:
                dirs[:] = []
                continue
        except ValueError:
            dirs[:] = []
            continue
        rel_base = os.path.relpath(base, root)
        if rel_base == "." or not rel_base.startswith(".."):
            if rel_base.split(os.sep)[0] == ".github":
                continue
        else:
            continue
        for name in files:
            if name.lower().endswith(CODE_SUFFIXES):
                return True
    return False


def _workflow_jobs_running_checks(doc):
    jobs = []
    for job_name, _index, step, _spath in check_workflows.steps_of(doc):
        if _never_runs(step.get("if")):
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        for _offset, _raw, logical in _logical_lines(run):
            for segment in _split_segments(logical):
                text = _strip_inline_comment(segment).strip()
                if not text:
                    continue
                if TEST_WORD_RE.search(text) or CHECK_SCRIPT_RE.search(text):
                    if job_name not in jobs:
                        jobs.append(job_name)
                    break
            if job_name in jobs:
                break
    return jobs


def _p54_findings(doc, rel, repo_name, has_code):
    if not has_code:
        return []
    triggers = doc.data.get("on")
    if not isinstance(triggers, dict):
        return []
    offenders = []
    for event in ("push", "pull_request"):
        node = triggers.get(event)
        if not isinstance(node, dict):
            continue
        paths = node.get("paths")
        if not isinstance(paths, list) or not paths:
            continue
        positive = [
            str(pattern).strip()
            for pattern in paths
            if isinstance(pattern, str) and not pattern.strip().startswith("!")
        ]
        if not positive:
            continue
        if all(_clean_script_path(pattern).startswith(".github/") for pattern in positive):
            offenders.append((event, positive, doc.line(("on", event, "paths"))))
    if not offenders:
        return []
    jobs = _workflow_jobs_running_checks(doc)
    if not jobs:
        return []
    event, patterns, line = offenders[0]
    if len(jobs) == 1:
        job_text = "job '%s'" % jobs[0]
    else:
        job_text = "jobs " + ", ".join("'%s'" % name for name in jobs)
    shown = ", ".join(patterns)
    return [
        finding_tuple(
            rel,
            line,
            RULE_PATH,
            "%s runs a checker or test suite but trigger '%s' paths match only "
            ".github paths (%s); add the code paths the check covers, or remove "
            "the filter" % (job_text, event, shown),
            repo_name,
        )
    ]


def _p55_job_findings(doc, rel, job_name, repo_name):
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    job = jobs.get(job_name) if isinstance(jobs, dict) else None
    if not isinstance(job, dict):
        return []
    steps = job.get("steps")
    if not isinstance(steps, list):
        return []
    occurrences = {}
    step_runs = {}
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        if step.get("uses") and not step.get("run"):
            continue
        if _never_runs(step.get("if")):
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        spath = ("jobs", job_name, "steps", index)
        condition = step.get("if")
        condition_text = str(condition).strip() if condition is not None else ""
        step_runs[index] = (spath, run, condition_text)
        for offset, raw, logical in _logical_lines(run):
            for segment in _split_segments(logical):
                key = _command_key(segment)
                if key is None:
                    continue
                occurrences.setdefault(key, []).append(
                    (index, spath, raw, condition_text)
                )
    findings = []
    reported_steps = set()
    for key in sorted(occurrences, key=lambda item: tuple(item)):
        entries = occurrences[key]
        step_ids = []
        for index, _spath, _raw, _condition in entries:
            if index not in step_ids:
                step_ids.append(index)
        if len(step_ids) < 2:
            continue
        conditions = {entry[3] for entry in entries if entry[3]}
        if len(conditions) >= 2 and all(entry[3] for entry in entries):
            continue
        first_index = step_ids[0]
        second_index = step_ids[1]
        second = next(entry for entry in entries if entry[0] == second_index)
        first = next(entry for entry in entries if entry[0] == first_index)
        _index, spath, raw, _condition = second
        line = _run_line(doc, spath, raw)
        if key[0] == "script":
            script = key[1]
            detail = "runs script '%s'" % script
            if key[2]:
                detail += " with arguments '%s'" % key[2]
        else:
            detail = "repeats the command '%s'" % check_workflows.short_text(key[1], 100)
        first_name = steps[first_index].get("name") if isinstance(steps[first_index], dict) else ""
        first_note = " (first in step '%s')" % check_workflows.short_text(first_name, 60) if first_name else ""
        findings.append(
            finding_tuple(
                rel,
                line,
                RULE_DUPLICATE,
                "job '%s' %s more than once in one job%s. Keep one step"
                % (job_name, detail, first_note),
                repo_name,
            )
        )
        reported_steps.update({first_index, second_index})

    # Catch two steps with the same complete run block even when the command is
    # not a script or a named test tool.
    blocks = {}
    for index, (spath, run, condition_text) in step_runs.items():
        lines = []
        for line in run.splitlines():
            cleaned = _strip_inline_comment(line).strip()
            if not cleaned:
                continue
            lines.append(_normalize_command(cleaned))
        if not lines:
            continue
        normalized = "\n".join(lines)
        blocks.setdefault(normalized, []).append((index, spath, condition_text))
    for normalized, entries in sorted(blocks.items()):
        step_ids = [entry[0] for entry in entries]
        if len(step_ids) < 2:
            continue
        if set(step_ids).issubset(reported_steps):
            continue
        conditions = {entry[2] for entry in entries if entry[2]}
        if len(conditions) >= 2 and all(entry[2] for entry in entries):
            continue
        index, spath, _condition = entries[1]
        line = _run_line(doc, spath)
        findings.append(
            finding_tuple(
                rel,
                line,
                RULE_DUPLICATE,
                "job '%s' repeats the same step command '%s' more than once in "
                "one job. Keep one step"
                % (job_name, check_workflows.short_text(normalized, 100)),
                repo_name,
            )
        )
    return findings


def _p55_findings(doc, rel, repo_name):
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    if not isinstance(jobs, dict):
        return []
    findings = []
    for job_name in jobs:
        findings.extend(_p55_job_findings(doc, rel, job_name, repo_name))
    return findings


def _is_self_check_workflow(rel):
    clean = rel.replace("\\", "/")
    return clean == ".github/workflows/self-check.yml" or clean.endswith("/.github/workflows/self-check.yml")


def _job_runs_on_dispatch(job):
    raw = job.get("if")
    if raw is None or not str(raw).strip():
        return True
    if _never_runs(raw):
        return False
    text = str(raw)
    if "workflow_dispatch" in text:
        if re.search(r"!=\s*['\"]workflow_dispatch['\"]", text) and "==" not in text:
            return False
        return True
    if "github.event.schedule" in text:
        return False
    return True


def _p64_findings(doc, rel, repo_name):
    if not _is_self_check_workflow(rel):
        return []
    data = doc.data if isinstance(doc.data, dict) else {}
    findings = []

    def check_concurrency(block, path, owner):
        if not isinstance(block, dict):
            return
        cancel = block.get("cancel-in-progress")
        if cancel is not None and not _never_runs(cancel):
            findings.append(
                finding_tuple(
                    rel,
                    doc.line(tuple(path) + ("cancel-in-progress",)),
                    RULE_SELF_CHECK,
                    "self-check.yml concurrency on %s sets cancel-in-progress to %r; "
                    "a cancelling concurrency setting can cancel a healer dispatch. "
                    "Set cancel-in-progress: false" % (owner, cancel),
                    repo_name,
                    CAUSE_SELF_CHECK,
                )
            )

    check_concurrency(data.get("concurrency"), ("concurrency",), "workflow")
    jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) else {}
    groups = {}
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        block = job.get("concurrency")
        check_concurrency(block, ("jobs", job_name, "concurrency"), "job '%s'" % job_name)
        if isinstance(block, dict) and block.get("group") is not None:
            group = str(block.get("group")).strip()
            groups.setdefault(group, []).append(
                (
                    job_name,
                    _job_runs_on_dispatch(job),
                    doc.line(("jobs", job_name, "concurrency", "group")),
                )
            )
    for group, entries in groups.items():
        dispatch_jobs = [entry for entry in entries if entry[1]]
        if len(dispatch_jobs) < 2:
            continue
        names = ", ".join("'%s'" % entry[0] for entry in dispatch_jobs)
        findings.append(
            finding_tuple(
                rel,
                dispatch_jobs[1][2],
                RULE_SELF_CHECK,
                "jobs %s share concurrency group '%s' and both can run on "
                "workflow_dispatch; GitHub cancels one pending job and marks the run "
                "cancelled. Gate all but one job to its schedule event or use a "
                "separate group" % (names, group),
                repo_name,
                CAUSE_SELF_CHECK,
            )
        )
    return findings


def _workflow_findings(root, repo_name):
    root = os.path.abspath(root)
    findings = []
    has_code = _has_code_outside_github(root)
    paths, _problems = check_workflows.workflow_scan(root)
    for path in paths:
        rel = _rel(root, path)
        try:
            text = check_workflows.read_workflow_file(path)
            doc = check_workflows.load_yaml(text, strict=True)
        except (check_workflows.WorkflowReadError, check_workflows.WorkflowParseError):
            continue
        try:
            findings.extend(_p54_findings(doc, rel, repo_name, has_code))
            findings.extend(_p55_findings(doc, rel, repo_name))
            findings.extend(_p64_findings(doc, rel, repo_name))
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    RULE_PATH,
                    "workflow check failed (%s: %s). Its workflow shape cannot be "
                    "checked" % (type(error).__name__, check_workflows.short_text(error)),
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P54, P55 and P64 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    findings = _workflow_findings(root, repo_name)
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
        finding(rel, line, rule, message, repo_name)
        for rel, line, rule, message in check_findings(root, repo_name)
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
    parser = check_workflows.PlainArgumentParser(
        description="Check workflow path filters, repeated commands and self-check concurrency (P54, P55, P64)."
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
        return 1

    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    findings = []
    failed_finding = None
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
        findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        failed_finding = (
            "checker",
            1,
            RULE_PATH,
            "the check itself failed (%s: %s). A run that fails is not a clean run. "
            "Read the log and fix scripts/check_workflow_shape.py (%s)."
            % (type(error).__name__, error, CAUSE),
        )
    if failed_finding is not None:
        findings = [failed_finding]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
