#!/usr/bin/env python3
"""Check commands and paths in the main docs against the repository (rule P42).

The checker reads `README.md`, `docs/OPERATIONS.md` and
`docs/SERVICE-RUNBOOK.md` when they exist. It checks every concrete item the
docs name:

- every `scripts/<name>.py` exists;
- every `python3 scripts/<name>.py ...` example uses a script that accepts the
  flags shown (the script's `argparse` parser is read from source, so nothing
  is run against real data; `--help` is always accepted);
- every `docs/...`, `tests/...`, `plans/...` and `reports/...` path exists;
- every workflow file named exists in `.github/workflows/` (or at the repo
  root for a root template such as `ci-audit.yml`);
- every `KingVacua/<repo>` name exists in `uptime/repos.txt`.

A fenced block that contains placeholder text (`<site>`, `YYYY-MM`,
`your-email@example.com`, `{date}` and similar) is treated as an example:
only the script name and flags are checked, not the placeholder values. A
path on a line that says it is written `in the run` or is an `artifact`, or a
path used as the value of `--out`, `--out-dir` or `--markdown`, is an output
path and is not required to exist. A line that names another repository is
left alone for workflow and path checks. When a line is ambiguous, the checker
skips it silently instead of guessing.

Usage:
    python3 scripts/check_doc_commands.py [root] [--root PATH] [--repo-name owner/name]
    python3 scripts/check_doc_commands.py [root] --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR. It
prints one line per checkout with the finding count.

Output: one line per finding, `doc:line: P42 what is wrong and why`, then a
count. Exit 1 when there are findings or the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import sys
import traceback

import check_workflow_arguments

RULE = "P42"
DOCS = ("README.md", "docs/OPERATIONS.md", "docs/SERVICE-RUNBOOK.md")
SELF_REPO = "KingVacua/pre-push-audit"
CONTRACT = os.path.join("contract", "contract.json")
PLACEHOLDER_RE = re.compile(
    r"<[^>\n]+>|\{[^}\n]+\}|YYYY-MM|your-email@example\.com"
)
SCRIPT_RE = re.compile(
    r"(?<![\w/.-])(scripts/[A-Za-z0-9_./-]+\.py)"
)
PATH_RE = re.compile(
    r"(?<![\w/.-])((?:docs|tests|plans|reports)/[A-Za-z0-9_./{}<>-]+)"
)
WORKFLOW_PATH_RE = re.compile(
    r"(?<![\w/.-])(\.github/workflows/[A-Za-z0-9_.-]+\.(?:yml|yaml))"
)
BARE_WORKFLOW_RE = re.compile(
    r"(?<![\w/.-])([A-Za-z0-9_.-]+\.(?:yml|yaml))"
)
REPO_RE = re.compile(r"(?<![\w/.-])(KingVacua/[A-Za-z0-9_.-]+)")
COMMAND_RE = re.compile(
    r"python3\s+(scripts/[A-Za-z0-9_.-]+\.py)([^`\n;&]*)"
)
OUTPUT_FLAG_RE = re.compile(
    r"(?:--out|--out-dir|--markdown)(?:=|\s+)$"
)
NEGATIVE_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")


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
        "clean run. Read the log and fix scripts/check_doc_commands.py."
        % (RULE, type(error).__name__, error)
    )


def load_repos(root):
    """Return the repo names in uptime/repos.txt, or None when it is absent."""
    path = os.path.join(root, "uptime", "repos.txt")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return {
                line.strip()
                for line in handle
                if line.strip() and not line.strip().startswith("#")
            }
    except OSError:
        return None


def repo_short_names(repos):
    return {repo.split("/", 1)[-1] for repo in repos}


def line_mentions_other_repo(text, repos, self_repo):
    """True when a line names a repository other than this one."""
    if repos:
        for repo in repos:
            if repo == self_repo:
                continue
            short = repo.split("/", 1)[-1]
            if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(short), text):
                return True
    for match in REPO_RE.finditer(text):
        if match.group(1) != self_repo:
            return True
    return False


def fenced_lines(text):
    """Yield (line number, line, in fence, placeholder block) for each line."""
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.strip().startswith("```"):
            end = index + 1
            block = []
            while end < len(lines) and not lines[end].strip().startswith("```"):
                block.append(lines[end])
                end += 1
            placeholder = any(PLACEHOLDER_RE.search(item) for item in block)
            for offset, item in enumerate(block, start=index + 2):
                yield offset, item, True, placeholder
            index = end + 1
            continue
        yield index + 1, line, False, False
        index += 1


def collect_options(model):
    options = set(model.options)
    for submodel in model.subcommands.values():
        options |= collect_options(submodel)
    return options


def first_subcommand(model, args):
    """Return the first non-option token, skipping option values."""
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--":
            return None
        if token.startswith("-") and token != "-" and not NEGATIVE_NUMBER_RE.match(token):
            name = token.split("=", 1)[0]
            option = model.options.get(name)
            if option is not None and "=" not in token:
                mode = option.get("mode")
                if mode == "one":
                    index += 2
                    continue
                if mode == "optional":
                    if index + 1 < len(args) and not args[index + 1].startswith("-"):
                        index += 2
                    else:
                        index += 1
                    continue
                if mode == "fixed":
                    index += 1 + option.get("count", 1)
                    continue
                if mode == "many":
                    index += 1
                    while index < len(args) and not args[index].startswith("-"):
                        index += 1
                    continue
            index += 1
            continue
        return token
    return None


def validate_command(root, script_rel, args, command_text, placeholder):
    """Return findings for flags and subcommands in one doc command."""
    script_path = os.path.join(root, script_rel)
    if not os.path.isfile(script_path):
        return []
    model = check_workflow_arguments.load_model(script_path)
    if model is None:
        return []
    findings = []
    options = collect_options(model)
    for token in args:
        if not token.startswith("-") or token == "-":
            continue
        if NEGATIVE_NUMBER_RE.match(token):
            continue
        name = token.split("=", 1)[0]
        if name in ("-h", "--help"):
            continue
        if name not in options:
            findings.append(
                "command `%s` uses flag `%s`, which `%s` does not accept."
                % (command_text, name, script_rel)
            )
    if not placeholder and model.has_subparsers:
        subcommand = first_subcommand(model, args)
        if subcommand is None:
            if model.subparsers_required:
                findings.append(
                    "command `%s` is missing a subcommand for `%s`."
                    % (command_text, script_rel)
                )
        elif subcommand not in model.subcommands:
            findings.append(
                "command `%s` uses subcommand `%s`, which `%s` does not accept."
                % (command_text, subcommand, script_rel)
            )
    return findings


def is_output_path(line, start):
    return bool(OUTPUT_FLAG_RE.search(line[:start]))


def check_doc(root, rel, repos, self_repo):
    """Return findings for one doc file."""
    path = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        return [
            finding_tuple(
                rel,
                1,
                "cannot read doc: %s." % (error.strerror or error),
                "",
            )
        ]
    findings = []
    seen = set()

    def add(line, message):
        key = (line, message)
        if key in seen:
            return
        seen.add(key)
        findings.append(finding_tuple(rel, line, message, ""))

    lines = list(fenced_lines(text))
    for position, (line_no, line, _in_fence, placeholder_block) in enumerate(lines):
        context = "\n".join(
            item[1] for item in lines[max(0, position - 2):position + 1]
        )
        context_other_repo = line_mentions_other_repo(context, repos, self_repo)
        context_clones = "clones" in context.lower()

        for match in SCRIPT_RE.finditer(line):
            script_rel = match.group(1)
            if not os.path.isfile(os.path.join(root, script_rel)):
                add(line_no, "script `%s` does not exist." % script_rel)

        for match in COMMAND_RE.finditer(line):
            command_text = match.group(0).strip()
            placeholder = placeholder_block or bool(
                PLACEHOLDER_RE.search(command_text)
            )
            try:
                tokens = shlex.split(command_text, comments=True, posix=True)
            except ValueError:
                continue
            if len(tokens) < 2:
                continue
            script_rel = tokens[1]
            args = tokens[2:]
            for message in validate_command(
                root, script_rel, args, command_text, placeholder
            ):
                add(line_no, message)

        if placeholder_block:
            continue

        if not context_other_repo and "in the run" not in line.lower() and "artifact" not in line.lower():
            for match in PATH_RE.finditer(line):
                path_token = match.group(1).rstrip(".,;:)")
                if PLACEHOLDER_RE.search(path_token):
                    continue
                if is_output_path(line, match.start()):
                    continue
                if not os.path.exists(os.path.join(root, path_token)):
                    add(line_no, "path `%s` does not exist." % path_token)

        if not context_other_repo and not context_clones:
            for match in WORKFLOW_PATH_RE.finditer(line):
                workflow_rel = match.group(1)
                if not os.path.isfile(os.path.join(root, workflow_rel)):
                    add(
                        line_no,
                        "workflow `%s` does not exist." % workflow_rel,
                    )
            for match in BARE_WORKFLOW_RE.finditer(line):
                name = match.group(1)
                if os.path.isfile(os.path.join(root, ".github", "workflows", name)):
                    continue
                if os.path.isfile(os.path.join(root, name)):
                    continue
                add(line_no, "workflow `%s` does not exist." % name)

        if repos is not None:
            for match in REPO_RE.finditer(line):
                repo = match.group(1)
                if PLACEHOLDER_RE.search(repo):
                    continue
                if repo not in repos:
                    add(
                        line_no,
                        "repository `%s` is not in `uptime/repos.txt`." % repo,
                    )
    return findings


def check_findings(root, repo_name=""):
    """Return every P42 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    self_repo = repo_name or SELF_REPO
    repos = load_repos(root)
    findings = []
    for rel in DOCS:
        findings.extend(check_doc(root, rel, repos, self_repo))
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
        finding(rel, line, message, repo_name)
        for rel, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check commands and paths in the main docs against the repository."
    )
    parser.add_argument("root", nargs="?", default=None, help="repository root (default: .)")
    parser.add_argument("--root", dest="root_option", default=None, help="repository root (default: .)")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--clones",
        default=None,
        help="also check every repo in the contract that has a checkout in this folder",
    )
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root_option or args.root or ".")
    try:
        if not args.clones:
            findings = check_findings(root, args.repo_name)
        else:
            root_repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
            contract = os.path.join(root, CONTRACT)
            clones = os.path.abspath(args.clones)
            root_real = os.path.realpath(root)
            results = [(root_repo_name, check(root, root_repo_name))]
            for listed in check_workflow_arguments.contract_repos(contract):
                if listed == root_repo_name:
                    continue
                clone = check_workflow_arguments.find_clone(clones, listed)
                if clone is None or os.path.realpath(clone) == root_real:
                    continue
                results.append((listed, check(clone, listed)))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        print(failed(error))
        print("1 findings")
        return 1
    if not args.clones:
        for label, line, rule, message in findings:
            print("%s:%d: %s %s" % (label, line, rule, message))
        print("%d findings" % len(findings))
        return 1 if findings else 0
    total = 0
    for name, lines in results:
        print("%s: %d findings" % (name, len(lines)))
        total += len(lines)
    for _name, lines in results:
        for line in lines:
            print(line)
    print("%d findings" % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
