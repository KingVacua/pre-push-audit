#!/usr/bin/env python3
"""Reject secret guards and docs that make an optional secret required (rule P39).

The checker reads every `.github/workflows/*.yml` file and the scripts under
`scripts/` that the workflow calls with `python3`. It fails only on two
concrete, evidence-backed shapes:

- a step has a required guard on a secret env var (`if [ -z ... ]; then ...
  exit 1; fi`), but every script it calls either needs no token and works on
  public data, or treats the token as optional. The step stops on a missing
  secret it does not need (K-9);
- a workflow comment marks a secret as required (`# Requires: GH_TOKEN`,
  `# Needs: GH_TOKEN`), but every script the workflow calls treats the token
  as optional or needs no token, and the workflow does not write.

Scripts whose token use cannot be read safely are left alone. Guards that only
warn, optional guards (`if [ -n ... ]`), steps that write (`git push`, ...),
and the built-in `GITHUB_TOKEN` secret are never findings. The checker does
not guess.

Usage:
    python3 scripts/check_workflow_secrets.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_workflow_secrets.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P39 what is wrong and how to
fix it`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import sys

import workflow_text as check_workflows
from check_workflow_arguments import (
    _logical_commands,
    _python_command,
    _run_start_line,
    _strip_redirections,
)
from hardening_rules import WRITE_MARKERS, secret_env

RULE = "P39"
CAUSE = "K-9"
CONTRACT = os.path.join("contract", "contract.json")
BUILTIN_SECRETS = {"GITHUB_TOKEN"}
TOKEN_WORDS = ("TOKEN", "SECRET", "KEY")

PUBLIC_MARKERS = re.compile(
    r"\b(?:needs? no (?:token|secret)|no (?:token|secret) is needed|"
    r"without a (?:token|secret)|no token\b|no secret\b|"
    r"works? on public data|only reads public data|public repositories?)",
    re.I,
)
OPTIONAL_MARKERS = re.compile(
    r"\b(?:optional|token[^.\n]{0,80}if set|if set[^.\n]{0,80}token|"
    r"when it is absent|is not set;? (?:the )?api check skipped|"
    r"skip[^\n]{0,60}not set|no (?:new )?(?:token|secret) is needed|"
    r"without a (?:token|secret))",
    re.I,
)
REQUIREMENT_LINE_RE = re.compile(
    r"^\s*#\s*(?:Requires?|Needs?|Required\s+secrets?|Required\s+tokens?)\s*:\s*(?P<value>.+?)\s*$",
    re.I,
)
ENV_LOOKUP_RE = re.compile(r"secrets\.([A-Za-z0-9_]+)")
EXTRA_WRITE_MARKERS = (
    "gh api",
    "curl -x post",
    "curl -x put",
    "curl -x patch",
    "curl -x delete",
    "curl --request post",
    "curl --request put",
    "curl --request patch",
    "curl --request delete",
    "npm publish",
    "twine upload",
    "docker push",
)
WRITE_WORDS = tuple(WRITE_MARKERS) + EXTRA_WRITE_MARKERS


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
        "clean run. Read the log and fix scripts/check_workflow_secrets.py."
        % (RULE, type(error).__name__, error)
    )


# --------------------------------------------------------------------------- #
# Read script token behavior
# --------------------------------------------------------------------------- #


def _mentions_token(node, token_names, extra_names):
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and item.id in extra_names:
            return True
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            if item.value in token_names:
                return True
    return False


def _target_names(target):
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        out = set()
        for item in target.elts:
            out |= _target_names(item)
        return out
    return set()


def _token_variables(tree, token_names):
    """Names that hold the token env name or the token value read from env."""
    names = {"token"}
    nodes = list(ast.walk(tree))
    for _round in range(3):
        before = set(names)
        for node in nodes:
            value, targets = None, []
            if isinstance(node, ast.Assign):
                value, targets = node.value, node.targets
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                value, targets = node.value, [node.target]
            elif isinstance(node, ast.NamedExpr):
                value, targets = node.value, [node.target]
            if value is None:
                continue
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                if value.value not in token_names:
                    continue
            elif not _mentions_token(value, token_names, names):
                continue
            for target in targets:
                names |= _target_names(target)
        if names == before:
            break
    return names


def _test_checks_token(test, token_names, token_vars):
    return _mentions_token(test, token_names, token_vars)


def _falsy_test(test):
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return True
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        if isinstance(test.ops[0], (ast.Eq, ast.Is)):
            right = test.comparators[0]
            if isinstance(right, ast.Constant) and right.value in ("", None):
                return True
    return False


def _call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return (base + "." + node.attr) if base else node.attr
    return ""


def _branch_fails(body):
    """True when a branch returns/raises/exits with a nonzero status."""
    for statement in body:
        for node in ast.walk(statement):
            if isinstance(node, ast.Raise):
                return True
            if isinstance(node, ast.Return) and node.value is not None:
                if isinstance(node.value, ast.Constant):
                    if isinstance(node.value.value, int) and node.value.value != 0:
                        return True
            if isinstance(node, ast.Call):
                name = _call_name(node.func)
                if name in ("sys.exit", "exit", "quit") and node.args:
                    first = node.args[0]
                    if isinstance(first, ast.Constant):
                        if isinstance(first.value, int) and first.value == 0:
                            continue
                        return True
    return False


def _requires_token(tree, token_names):
    token_vars = _token_variables(tree, token_names)
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            if not _falsy_test(node.test):
                continue
            if not _test_checks_token(node.test, token_names, token_vars):
                continue
            if _branch_fails(node.body):
                return True
        elif isinstance(node, ast.Assert):
            if _test_checks_token(node.test, token_names, token_vars):
                return True
    return False


def _profile_script(path, token_names):
    """Return 'public', 'optional', 'required', or None when unclear."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        tree = ast.parse(text, filename=path)
    except (OSError, SyntaxError, ValueError):
        return None

    constants = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    token_ref = bool(constants & set(token_names))
    required = _requires_token(tree, token_names) if token_ref else False
    if required:
        return "required"
    if token_ref:
        return "optional" if OPTIONAL_MARKERS.search(text) else None
    if PUBLIC_MARKERS.search(text):
        return "public"
    return None


def _token_names(names):
    result = {name for name in names if name}
    if result & {"GH_TOKEN", "GITHUB_TOKEN"}:
        result |= {"GH_TOKEN", "GITHUB_TOKEN"}
    return result


# --------------------------------------------------------------------------- #
# Read workflow shapes
# --------------------------------------------------------------------------- #


def _scripts_in_run(run, start_line):
    scripts = []
    for line, command in _logical_commands(run, start_line):
        try:
            tokens = shlex.split(command, comments=True, posix=True)
        except ValueError:
            continue
        tokens = _strip_redirections(tokens)
        found = _python_command(tokens)
        if found is None:
            continue
        scripts.append((found[0], line))
    return scripts


def _has_write_marker(text):
    lower = text.lower()
    return any(marker in lower for marker in WRITE_WORDS)


def _needs_other_step(doc, job_name, skip_step, root, token_names, profile_cache):
    """Name scripts in other steps of the same job that need this token."""
    needed = []
    for other_job, _index, other_step, other_path in check_workflows.steps_of(doc):
        if other_job != job_name or other_step is skip_step:
            continue
        run = check_workflows.run_text(other_step)
        if not run:
            continue
        start = _run_start_line(doc, other_path)
        for rel, _line in _scripts_in_run(run, start):
            key = (rel, tuple(sorted(token_names)))
            if key not in profile_cache:
                path = os.path.join(root, *rel.split("/"))
                profile_cache[key] = _profile_script(path, token_names)
            if profile_cache[key] == "required" and rel not in needed:
                needed.append(rel)
    return needed


def _required_guard_lines(run, key):
    """Return line numbers (1-based in the run block) of required guards on key."""
    lines = run.split("\n")
    var = re.escape(key)
    negative = re.compile(r'(?:-z\s+["\']?\$\{?%s\b|!\s*-n\s+["\']?\$\{?%s\b)' % (var, var))
    positive_or = re.compile(r'\[\[\s+-n\s+["\']?\$\{?%s\b[^\]]*\]\]\s*\|\|' % var)
    nonzero_exit = re.compile(r'(?:^|[\s;&|({])(?:exit|return)\s+["\']?([1-9]\d*)')
    found = []
    for index, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        if not (negative.search(line) or positive_or.search(line)):
            continue
        window = [line]
        if "then" in line or "||" in line or line.rstrip().endswith(";"):
            for next_line in lines[index + 1 : index + 16]:
                if re.search(r"\b(?:else|elif)\b", next_line):
                    break
                window.append(next_line)
                if re.search(r"\bfi\b", next_line):
                    break
        if any(nonzero_exit.search(item) for item in window):
            found.append(index + 1)
    return found


def _requirement_names(value, mapped_env_names):
    names = set(ENV_LOOKUP_RE.findall(value))
    for token in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", value):
        if token in mapped_env_names or any(word in token for word in TOKEN_WORDS):
            names.add(token)
    return names - BUILTIN_SECRETS


def _secret_mappings(doc):
    pairs = []

    def walk(node):
        if isinstance(node, dict):
            env = node.get("env")
            if isinstance(env, dict):
                for key, value in env.items():
                    if not isinstance(value, str):
                        continue
                    for name in ENV_LOOKUP_RE.findall(value):
                        pairs.append((str(key), name))
            for key, value in node.items():
                if key != "env":
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(getattr(doc, "data", None))
    return pairs


def _workflow_run_texts(doc):
    return [
        check_workflows.run_text(step)
        for _job, _index, step, _path in check_workflows.steps_of(doc)
        if check_workflows.run_text(step)
    ]


def check_findings(root, repo_name=""):
    """Return every P39 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = []
    profile_cache = {}

    def profile_for(rel, token_names):
        key = (rel, tuple(sorted(token_names)))
        if key not in profile_cache:
            path = os.path.join(root, *rel.split("/"))
            profile_cache[key] = _profile_script(path, token_names) if os.path.isfile(path) else None
        return profile_cache[key]

    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its secret guards cannot be checked." % problem,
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
                    "workflow %s Its secret guards cannot be checked." % error,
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
                        "workflow cannot be parsed (%s). Its secret guards cannot be checked."
                        % flow_problem,
                        repo_name,
                    )
                )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its secret guards cannot be checked."
                    % check_workflows.short_text(error),
                    repo_name,
                )
            )
            continue
        problem = check_workflows.workflow_structure_problem(doc)
        if problem:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "%s. Its secret guards cannot be checked." % problem,
                    repo_name,
                )
            )
            continue

        for job_name, _index, step, spath in check_workflows.steps_of(doc):
            run = check_workflows.run_text(step)
            if not run or "scripts/" not in run:
                continue
            if _has_write_marker(run):
                continue
            start = _run_start_line(doc, spath)
            scripts = _scripts_in_run(run, start)
            if not scripts:
                continue
            env_map = {
                key: name
                for key, name in secret_env(doc, job_name, step).items()
                if name not in BUILTIN_SECRETS
            }
            if not env_map:
                continue
            step_name = step.get("name") or "unnamed step"
            for key, secret_name in sorted(env_map.items()):
                token_names = _token_names({key, secret_name})
                profiles = {script: profile_for(script, token_names) for script, _ in scripts}
                if any(value is None or value == "required" for value in profiles.values()):
                    continue
                guard_lines = _required_guard_lines(run, key)
                if not guard_lines:
                    continue
                described = ", ".join(
                    "%s (%s)"
                    % (
                        script,
                        "needs no token and works on public data"
                        if value == "public"
                        else "treats the token as optional",
                    )
                    for script, value in sorted(profiles.items())
                )
                needed = _needs_other_step(
                    doc, job_name, step, root, token_names, profile_cache
                )
                extra = ""
                if needed:
                    extra = (
                        " Another step in job `%s` calls %s, which needs the token; "
                        "keep the required guard only on that step."
                        % (job_name, ", ".join(sorted(set(needed))))
                    )
                guard_line = run.split("\n")[guard_lines[0] - 1].strip()
                message = (
                    "step `%s` stops when `%s` (`secrets.%s`) is missing (`%s`), "
                    "but %s. Keep `%s` optional (`if [ -n ... ]`) or remove the guard; "
                    "put a required secret only on the step that truly needs it.%s (K-9)"
                    % (step_name, key, secret_name, guard_line, described, key, extra)
                )
                findings.append(
                    finding_tuple(rel, start + guard_lines[0] - 1, message, repo_name)
                )

        scripts_all = sorted(
            {
                script
                for _job, _index, step, spath in check_workflows.steps_of(doc)
                for script, _line in _scripts_in_run(
                    check_workflows.run_text(step) or "", _run_start_line(doc, spath)
                )
            }
        )
        runs = _workflow_run_texts(doc)
        if not scripts_all or any(_has_write_marker(run) for run in runs):
            continue
        mapping = _secret_mappings(doc)
        mapped_env_names = {key for key, _name in mapping}
        for line_number, line in enumerate(text.split("\n"), 1):
            match = REQUIREMENT_LINE_RE.match(line)
            if not match:
                continue
            names = _requirement_names(match.group("value"), mapped_env_names)
            if not names:
                continue
            env_names = set(names)
            for key, secret_name in mapping:
                if key in names or secret_name in names:
                    env_names |= {key, secret_name}
            token_names = _token_names(env_names)
            profiles = {script: profile_for(script, token_names) for script in scripts_all}
            if any(value is None or value == "required" for value in profiles.values()):
                continue
            described = ", ".join(
                "%s (%s)"
                % (
                    script,
                    "needs no token and works on public data"
                    if value == "public"
                    else "treats the token as optional",
                )
                for script, value in sorted(profiles.items())
            )
            message = (
                "workflow docs mark %s as required (`%s`), but %s. Remove the "
                "required marker or make the script require the token only where it "
                "truly needs it (K-9)."
                % (", ".join("`%s`" % name for name in sorted(names)), line.strip(), described)
            )
            findings.append(finding_tuple(rel, line_number, message, repo_name))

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
        description="Reject required guards and docs for optional secrets."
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
        findings = [
            (
                "checker",
                1,
                RULE,
                "the check itself failed (%s: %s). A run that fails is not a clean run. "
                "Read the log and fix scripts/check_workflow_secrets.py."
                % (type(error).__name__, check_workflows.short_text(error)),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
