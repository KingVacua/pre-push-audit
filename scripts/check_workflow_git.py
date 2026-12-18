#!/usr/bin/env python3
"""Check git auth, commit staging and git identity in workflow steps (rule P45).

This covers causes K-35, K-36 and K-37 in one small checker.

- K-35: in this repository and in every repository's `self-check.yml`, a step
  that runs `git push` after a checkout with `persist-credentials: false` must
  set the local auth header with
  `git config --local http.https://github.com/.extraheader` before the push and
  unset it after the push. It must not pass auth through `GIT_CONFIG_*` env.
- K-36: a step that runs `git commit` must run `git add` earlier in the same
  step (after the previous commit, if there is one).
- K-37: a step that runs `git commit`, `git rebase` or `git pull --rebase`
  must have all four git identity env keys (`GIT_AUTHOR_NAME`,
  `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL`) in
  workflow, job or step env, or set `git config user.name` and
  `git config user.email` earlier in the step.

Comments and echoed lines are skipped. Plain Python 3, no third-party packages.

Usage:
    python3 scripts/check_workflow_git.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_git.py <repo-root> --clones clones
    python3 scripts/check_workflow_git.py FILES...

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P45 what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import workflow_text as check_workflows
from check_workflow_arguments import _run_start_line

RULE = "P45"
CAUSE = "K-35, K-36 and K-37"
CONTRACT = os.path.join("contract", "contract.json")

IDENTITY_KEYS = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
)

GIT_ADD_RE = re.compile(r"(?<![\w-])git\s+add\b")
GIT_PUSH_RE = re.compile(r"(?<![\w-])git\s+push\b")
GIT_COMMIT_RE = re.compile(r"(?<![\w-])git\s+commit\b")
GIT_ID_RE = re.compile(
    r"(?<![\w-])git\s+(?:commit\b|rebase\b|pull\b[^\n]*--rebase\b)"
)
LOCAL_HEADER_RE = re.compile(
    r"git\s+config\s+--local\s+http\.https://github\.com/\.extraheader(?:\s|$)"
)
LOCAL_UNSET_RE = re.compile(
    r"git\s+config\s+--local\s+--unset\s+http\.https://github\.com/\.extraheader(?:\s|$)"
)
INLINE_NAME_RE = re.compile(r"git\s+config\s+(?:--local\s+)?user\.name\b")
INLINE_EMAIL_RE = re.compile(r"git\s+config\s+(?:--local\s+)?user\.email\b")
GIT_CONFIG_ENV_RE = re.compile(r"\bGIT_CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+)\b")


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    return (label_of(rel, repo_name), int(line), RULE, message)


def finding(rel, line, message, repo_name):
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_workflow_git.py."
        % (RULE, type(error).__name__, check_workflows.short_text(error))
    )


def _display(value, fallback, limit=80):
    return check_workflows.short_text(value, limit) or fallback


def _blank_segment(chars, start, end):
    for position in range(start, end):
        if chars[position] != "\n":
            chars[position] = " "


def _clean_line(raw):
    """Blank comment and echo/printf command segments on one line."""
    if raw.strip().startswith("#"):
        return ""
    chars = list(raw)
    segment_start = 0
    quote = None
    index = 0

    def finish(end):
        segment = raw[segment_start:end]
        stripped = segment.lstrip()
        if stripped.startswith("#") or re.match(r"^(?:echo|printf)\b", stripped):
            _blank_segment(chars, segment_start, end)

    while index < len(raw):
        ch = raw[index]
        if quote == '"':
            if ch == "\\" and index + 1 < len(raw):
                index += 2
                continue
            if ch == '"':
                quote = None
            index += 1
            continue
        if quote == "'":
            if ch == "'":
                if index + 1 < len(raw) and raw[index + 1] == "'":
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in "\"'":
            quote = ch
            index += 1
            continue
        if raw.startswith("&&", index) or raw.startswith("||", index):
            finish(index)
            index += 2
            segment_start = index
            continue
        if ch in ";|":
            finish(index)
            index += 1
            segment_start = index
            continue
        index += 1
    finish(len(raw))
    return "".join(chars)


def _clean_run(run):
    """Blank comment and echo lines while keeping line numbers."""
    return "\n".join(_clean_line(raw) for raw in run.split("\n"))


def _effective_env(doc, job, step):
    merged = {}
    for container in (doc.data.get("env"), job.get("env"), step.get("env")):
        if isinstance(container, dict):
            for key, value in container.items():
                merged[str(key)] = value
    return merged


def _checkout_disables_credentials(job):
    steps = job.get("steps") or []
    if not isinstance(steps, list):
        return False
    for step in steps:
        if not isinstance(step, dict):
            continue
        uses = str(step.get("uses") or "")
        if not uses.startswith("actions/checkout"):
            continue
        with_block = step.get("with")
        if not isinstance(with_block, dict):
            continue
        value = with_block.get("persist-credentials")
        if value is False or str(value).strip().lower() == "false":
            return True
    return False


def _auth_checked(root, rel):
    """K-35 applies to this repository and to every self-check workflow."""
    if os.path.basename(rel) == "self-check.yml":
        return True
    return os.path.isfile(os.path.join(root, "scripts", "self_check.py"))


def _check_workflow(root, path, repo_name):
    findings = []
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        return [
            finding_tuple(
                rel,
                1,
                "workflow %s Its git steps cannot be checked (%s)."
                % (error, CAUSE),
                repo_name,
            )
        ]
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
        return [
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). Its git steps cannot be checked (%s)."
                % (check_workflows.short_text(error), CAUSE),
                repo_name,
            )
        ]
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        return [
            finding_tuple(
                rel,
                1,
                "%s. Its git steps cannot be checked (%s)." % (problem, CAUSE),
                repo_name,
            )
        ]
    jobs = doc.data.get("jobs")

    check_auth = _auth_checked(root, rel)
    for job_name, index, step, spath in check_workflows.steps_of(doc):
        job = jobs.get(job_name)
        if not isinstance(job, dict):
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        cleaned = _clean_run(run)
        start = _run_start_line(doc, spath)
        step_name = _display(step.get("name"), "unnamed step")
        job_label = _display(job_name, "unnamed job")
        reported = set()

        def add(key, offset, message):
            if key in reported:
                return
            reported.add(key)
            line = start + cleaned.count("\n", 0, offset)
            findings.append(
                finding_tuple(
                    rel,
                    line,
                    "step `%s` in job `%s` %s (%s)." % (step_name, job_label, message, CAUSE),
                    repo_name,
                )
            )

        pushes = list(GIT_PUSH_RE.finditer(cleaned))
        if pushes and check_auth and _checkout_disables_credentials(job):
            env = _effective_env(doc, job, step)
            env_auth = any(str(key).startswith("GIT_CONFIG_") for key in env) or bool(
                GIT_CONFIG_ENV_RE.search(cleaned)
            )
            if env_auth:
                add(
                    "K-35-env",
                    pushes[0].start(),
                    "uses GIT_CONFIG_* env for git push; set git config --local "
                    "http.https://github.com/.extraheader before the push and unset it "
                    "after the push (K-35)",
                )
            if LOCAL_HEADER_RE.search(cleaned, 0, pushes[0].start()) is None:
                add(
                    "K-35-header",
                    pushes[0].start(),
                    "runs git push with persist-credentials: false but sets no local "
                    "http.https://github.com/.extraheader before the push (K-35)",
                )
            if LOCAL_UNSET_RE.search(cleaned, pushes[-1].end()) is None:
                add(
                    "K-35-unset",
                    pushes[-1].start(),
                    "does not unset the local auth header after the last push with "
                    "git config --local --unset http.https://github.com/.extraheader (K-35)",
                )

        previous_commit_end = 0
        for match in GIT_COMMIT_RE.finditer(cleaned):
            if GIT_ADD_RE.search(cleaned, previous_commit_end, match.start()) is None:
                add(
                    "K-36",
                    match.start(),
                    "runs git commit without git add earlier in the same step (K-36)",
                )
            previous_commit_end = match.end()

        identity_commands = list(GIT_ID_RE.finditer(cleaned))
        if identity_commands:
            env = _effective_env(doc, job, step)
            missing = [
                key for key in IDENTITY_KEYS if not str(env.get(key, "")).strip()
            ]
            if missing:
                prefix = cleaned[: identity_commands[0].start()]
                inline = INLINE_NAME_RE.search(prefix) and INLINE_EMAIL_RE.search(prefix)
                if not inline:
                    add(
                        "K-37",
                        identity_commands[0].start(),
                        "runs git commit/rebase without full git identity; set %s in "
                        "workflow, job or step env, or set git config user.name and "
                        "user.email before the command (K-37)"
                        % ", ".join(IDENTITY_KEYS),
                    )
    return findings


def check_findings(root, repo_name=""):
    """Return every P45 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its git steps cannot be checked (%s)." % (problem, CAUSE),
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(root, path, repo_name))
        except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow check failed (%s: %s). Its git steps cannot be checked "
                    "(%s)."
                    % (
                        type(error).__name__,
                        check_workflows.short_text(error),
                        CAUSE,
                    ),
                    repo_name,
                )
            )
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
    parser = check_workflows.PlainArgumentParser(
        description="Check workflow git auth, staging and identity (%s)." % RULE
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
