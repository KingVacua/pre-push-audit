#!/usr/bin/env python3
"""Reject workflows and scripts that run tests with a missing tool (rule P41).

The checker reads every `.github/workflows/*.yml` file and every Python script
in the checkout. It fails only on clear, evidenced shapes:

- a step runs `pytest` or `ruff`, directly or through a Python script that
  imports `pytest`, and no earlier step in the same job installs that tool on a
  GitHub-hosted Ubuntu runner that does not ship it (K-3);
- a step runs the `hooks/pre-push-audit.sh` gate, the repo root tests import
  `pytest`, and no earlier step installs `pytest`; without it the hook falls
  back to another runner (K-3);
- a Python script catches an import error for `pytest` or `ruff` and its error
  path falls back to another test runner such as `unittest`, instead of failing
  loud with a line naming the missing tool (K-3).

Unclear cases are skipped: a tool installed by a composite or unknown action,
a job or step that never runs (`if: false`), a dynamic or non-Ubuntu runner, a
tool the runner image ships (`python3`, `unittest`, ...), a dynamic or unreadable
install, and scripts that are missing or cannot be parsed. The checker does not
guess.

Usage:
    python3 scripts/check_gate_tools.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_gate_tools.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, `repo/file.yml:line: P41 what is wrong and how to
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
    ENV_ASSIGN_RE,
    _logical_commands,
    _run_start_line,
    _strip_redirections,
)

RULE = "P41"
CAUSE = "K-3"
CONTRACT = os.path.join("contract", "contract.json")
PYTHON_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?$")
CHECKED_TOOLS = ("pytest", "ruff")
RUNNER_SHIPPED_TOOLS = {
    "cargo",
    "go",
    "node",
    "npm",
    "pip",
    "pip3",
    "python",
    "python3",
    "unittest",
}
SAFE_ACTION_PREFIXES = (
    "actions/cache@",
    "actions/checkout@",
    "actions/download-artifact@",
    "actions/setup-python@",
    "actions/upload-artifact@",
)
PIP_OPTIONS_WITH_VALUE = {
    "--abi",
    "--cache-dir",
    "--cert",
    "--client-cert",
    "--config-settings",
    "--constraint",
    "--exists-action",
    "--extra-index-url",
    "--find-links",
    "--global-option",
    "--implementation",
    "--index-url",
    "--install-option",
    "--log",
    "--no-binary",
    "--only-binary",
    "--platform",
    "--prefix",
    "--progress-bar",
    "--proxy",
    "--python",
    "--python-version",
    "--report",
    "--retries",
    "--root",
    "--src",
    "--target",
    "--timeout",
    "--trusted-host",
    "--upgrade-strategy",
    "-c",
    "-C",
    "-f",
    "-i",
    "-t",
}
FALLBACK_RUNNER_RE = re.compile(r"\b(?:unittest|nose2?|green)\b")
IMPORT_ERROR_NAMES = {"ImportError", "ModuleNotFoundError", "Exception"}
SKIP_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "venv",
}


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
        "clean run. Read the log and fix scripts/check_gate_tools.py."
        % (RULE, type(error).__name__, error)
    )


# --------------------------------------------------------------------------- #
# Read script shapes
# --------------------------------------------------------------------------- #


def _imported_tools(tree):
    """Return (tool, line) for each import of a checked tool."""
    found = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            root = name.split(".", 1)[0]
            if root in CHECKED_TOOLS:
                found.append((root, getattr(node, "lineno", 1)))
    return found


def _script_imports_pytest(path):
    try:
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
    except (OSError, SyntaxError, UnicodeError):
        return False
    return any(tool == "pytest" for tool, _line in _imported_tools(tree))


def _catches_import_error(node):
    if node is None:
        return True
    if isinstance(node, ast.Name):
        return node.id in IMPORT_ERROR_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr in IMPORT_ERROR_NAMES
    if isinstance(node, ast.Tuple):
        return any(_catches_import_error(item) for item in node.elts)
    return False


def _fallback_runner(handler):
    fallback_names = {"unittest", "nose", "nose2", "green"}
    for node in ast.walk(handler):
        if isinstance(node, ast.Name) and node.id in fallback_names:
            return node.id
        if isinstance(node, ast.Attribute) and node.attr in fallback_names:
            return node.attr
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in fallback_names:
                    return root
        if isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".", 1)[0]
            if root in fallback_names:
                return root
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            match = FALLBACK_RUNNER_RE.search(node.value)
            if match:
                return match.group(0)
    return None


def _import_fallbacks(path):
    """Return (line, tool, runner) for import fallbacks to another test runner."""
    try:
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
    except (OSError, SyntaxError, UnicodeError):
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        imports = []
        for statement in node.body:
            imports.extend(_imported_tools(statement))
        if not imports:
            continue
        for handler in node.handlers:
            if not _catches_import_error(handler.type):
                continue
            runner = _fallback_runner(handler)
            if not runner:
                continue
            tool, line = imports[0]
            found.append((line, tool, runner))
    return found


def _python_files(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.join(folder, name)


def _check_scripts(root, repo_name):
    findings = []
    for path in _python_files(root):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        for line, tool, runner in _import_fallbacks(path):
            message = (
                "script imports `%s` and on `%s` falls back to `%s` instead of "
                "failing loud with a line naming the missing `%s`. Print an error "
                "that names `%s` and exit non-zero; never try another test runner "
                "(%s)." % (tool, "ImportError", runner, tool, tool, CAUSE)
            )
            findings.append(finding_tuple(rel, line, message, repo_name))
    return findings


# --------------------------------------------------------------------------- #
# Read workflow shapes
# --------------------------------------------------------------------------- #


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


def _runs_on_ubuntu(job):
    value = job.get("runs-on")
    if not isinstance(value, str):
        return None
    text = value.strip()
    if "${{" in text or not text.startswith("ubuntu-"):
        return None
    return text


def _unsafe_action_before(job, target_index):
    steps = job.get("steps") or []
    for step in steps[:target_index]:
        if not isinstance(step, dict) or _never_runs(step.get("if")):
            continue
        uses = step.get("uses")
        if isinstance(uses, str) and not uses.strip().startswith(SAFE_ACTION_PREFIXES):
            return uses.strip()
    return ""


def _workdir_for(root, job, step):
    value = step.get("working-directory")
    if value is None:
        defaults = job.get("defaults")
        if isinstance(defaults, dict):
            run_defaults = defaults.get("run")
            if isinstance(run_defaults, dict):
                value = run_defaults.get("working-directory")
    if value is None:
        value = "."
    if not isinstance(value, str) or "${{" in value or "$" in value:
        return None
    root_real = os.path.realpath(root)
    path = os.path.realpath(os.path.join(root_real, value))
    if path != root_real and not path.startswith(root_real + os.sep):
        return None
    return path


def _strip_prefix(tokens):
    i = 0
    while i < len(tokens) and ENV_ASSIGN_RE.match(tokens[i]):
        i += 1
    if i < len(tokens) and tokens[i] == "env":
        i += 1
        while i < len(tokens) and (
            ENV_ASSIGN_RE.match(tokens[i]) or tokens[i] in ("-i", "-u")
        ):
            i += 1
    return tokens[i:]


def _split_command(command):
    try:
        tokens = shlex.split(command, comments=True, posix=True)
    except ValueError:
        return []
    return _strip_prefix(_strip_redirections(tokens))


def _normalize_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _project_tools(token, workdir, root):
    """Return tools a project install proves, or None when unclear."""
    path = token.split("[", 1)[0].strip()
    if path in ("", "."):
        folder = workdir
    elif os.path.isabs(path):
        folder = os.path.realpath(path)
    else:
        folder = os.path.realpath(os.path.join(workdir, path))
    root_real = os.path.realpath(root)
    if folder != root_real and not folder.startswith(root_real + os.sep):
        return None
    pyproject = os.path.join(folder, "pyproject.toml")
    if os.path.isfile(pyproject):
        try:
            with open(pyproject, encoding="utf-8") as handle:
                text = handle.read().lower()
        except (OSError, UnicodeError):
            return None
        found = set()
        for tool in CHECKED_TOOLS:
            if re.search(r"[\"']%s(?:[<>=!~;\[\s\"']|$)" % tool, text):
                found.add(tool)
        return found
    return None


def _requirement_file_tools(path, root, seen=None):
    """Return tools a requirement file proves, or None when unclear."""
    if seen is None:
        seen = set()
    real = os.path.realpath(path)
    root_real = os.path.realpath(root)
    if real in seen:
        return set()
    seen.add(real)
    if real != root_real and not real.startswith(root_real + os.sep):
        return None
    try:
        with open(real, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeError):
        return None
    found = set()
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(("-r ", "--requirement ")):
            nested = line.split(None, 1)[1].strip()
            result = _requirement_file_tools(
                os.path.join(os.path.dirname(real), nested), root, seen
            )
            if result is None:
                return None
            found |= result
            continue
        if line.startswith(("-e ", "--editable ")):
            target = line.split(None, 1)[1].strip()
            result = _project_tools(target, os.path.dirname(real), root)
            if result is None:
                return None
            found |= result
            continue
        if line.startswith("-"):
            continue
        if "$" in line or "*" in line:
            return None
        if line in (".", "..") or line.startswith(("./", "../")):
            result = _project_tools(line, os.path.dirname(real), root)
            if result is None:
                return None
            found |= result
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)", line)
        if match:
            name = _normalize_name(match.group(1))
            if name in CHECKED_TOOLS:
                found.add(name)
    return found


def _pip_install_args(tokens):
    if not tokens:
        return None
    command = os.path.basename(tokens[0])
    index = None
    if command in ("pip", "pip3"):
        index = 1
    elif PYTHON_RE.match(command):
        if len(tokens) >= 4 and tokens[1] == "-m" and tokens[2] == "pip":
            index = 3
        else:
            return None
    elif command == "uv":
        if len(tokens) >= 3 and tokens[1] == "pip":
            index = 2
        else:
            return None
    if index is None or index >= len(tokens) or tokens[index] != "install":
        return None
    return tokens[index + 1:]


def _install_tools(args, workdir, root):
    """Return (installed tools, unclear flag) for one pip install command."""
    installed = set()
    unclear = False
    i = 0
    while i < len(args):
        token = args[i]
        if token in ("-r", "--requirement"):
            if i + 1 >= len(args):
                unclear = True
                break
            result = _requirement_file_tools(
                os.path.join(workdir, args[i + 1]), root
            )
            if result is None:
                unclear = True
            else:
                installed |= result
            i += 2
            continue
        if token.startswith("--requirement="):
            result = _requirement_file_tools(
                os.path.join(workdir, token.split("=", 1)[1]), root
            )
            if result is None:
                unclear = True
            else:
                installed |= result
            i += 1
            continue
        if token in ("-e", "--editable"):
            if i + 1 >= len(args):
                unclear = True
                break
            result = _project_tools(args[i + 1], workdir, root)
            if result is None:
                unclear = True
            else:
                installed |= result
            i += 2
            continue
        if token in PIP_OPTIONS_WITH_VALUE:
            i += 2
            continue
        if token.startswith("-"):
            i += 1
            continue
        if "$" in token or "*" in token:
            unclear = True
            i += 1
            continue
        if (
            token in (".", "..")
            or token.startswith(("./", "../", "/"))
            or token.startswith(".[")
            or re.match(r"^[A-Za-z0-9_.-]+\[", token)
            or token.endswith((".whl", ".tar.gz", ".zip"))
        ):
            result = _project_tools(token, workdir, root)
            if result is None:
                unclear = True
            else:
                installed |= result
            i += 1
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)", token)
        if match and _normalize_name(match.group(1)) in CHECKED_TOOLS:
            installed.add(_normalize_name(match.group(1)))
        i += 1
    return installed, unclear


def _has_make_test(root):
    path = os.path.join(root, "Makefile")
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as handle:
            return bool(re.search(r"(?m)^test\s*:", handle.read()))
    except (OSError, UnicodeError):
        return False


def _root_tests_import_pytest(root):
    files = []
    for name in ("tests", "test"):
        folder = os.path.join(root, name)
        if not os.path.isdir(folder):
            continue
        for path in _python_files(folder):
            base = os.path.basename(path)
            if not (base.startswith("test_") or base.endswith("_test.py")):
                continue
            if _script_imports_pytest(path):
                files.append(os.path.relpath(path, root).replace(os.sep, "/"))
    return sorted(files)


def _gate_fallback_runner(root):
    if os.path.isfile(os.path.join(root, "package.json")):
        try:
            with open(os.path.join(root, "package.json"), encoding="utf-8") as handle:
                if '"test"' in handle.read():
                    return None
        except (OSError, UnicodeError):
            return None
    if _has_make_test(root):
        return None
    if os.path.isfile(os.path.join(root, "go.mod")):
        return "go test"
    if os.path.isfile(os.path.join(root, "Cargo.toml")):
        return "cargo test"
    return "`python3 -m unittest`"


def _command_tool(tokens, root, workdir):
    """Return (tool, target) for a test tool command, or (None, '')."""
    if not tokens:
        return None, ""
    command = os.path.basename(tokens[0])
    if command in CHECKED_TOOLS:
        return command, "command `%s`" % command
    if command in ("bash", "sh", "dash", "zsh"):
        for token in tokens[1:]:
            if token.startswith("-"):
                continue
            if (
                token.endswith("hooks/pre-push-audit.sh")
                or os.path.basename(token) == "pre-push-audit.sh"
                or "pre_push_audit" in token
            ):
                return "__gate__", "command `%s`" % " ".join(tokens[:2])
            break
        return None, ""
    if tokens[0].endswith(".py") and os.path.isfile(
        os.path.join(workdir, tokens[0].lstrip("./"))
    ):
        script = os.path.join(workdir, tokens[0].lstrip("./"))
        if _script_imports_pytest(script):
            return "pytest", "script `%s`" % tokens[0]
        return None, ""
    if not PYTHON_RE.match(command):
        return None, ""
    i = 1
    while i < len(tokens):
        token = tokens[i]
        if token == "-m":
            if i + 1 >= len(tokens):
                return None, ""
            module = tokens[i + 1]
            if module in CHECKED_TOOLS:
                return module, "command `python -m %s`" % module
            if module in RUNNER_SHIPPED_TOOLS:
                return module, "command `python -m %s`" % module
            return None, ""
        if token == "-c":
            if i + 1 < len(tokens) and re.search(
                r"\b(?:import|from)\s+pytest\b", tokens[i + 1]
            ):
                return "pytest", "inline Python code"
            return None, ""
        if token in ("-W", "-X"):
            i += 2
            continue
        if token.startswith("-"):
            i += 1
            continue
        if token.endswith(".py"):
            script = os.path.join(workdir, token.lstrip("./"))
            if not os.path.isfile(script):
                return None, ""
            if _script_imports_pytest(script):
                rel = os.path.relpath(script, root).replace(os.sep, "/")
                return "pytest", "script `%s`" % rel
        return None, ""
    return None, ""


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
                "workflow %s Its test tools cannot be checked." % error,
                repo_name,
            )
        ]
    is_flow_root, flow_problem = check_workflows.flow_root_state(text)
    if is_flow_root:
        if flow_problem is not None:
            return [
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its test tools cannot be checked."
                    % flow_problem,
                    repo_name,
                )
            ]
        return []
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
        return [
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). Its test tools cannot be checked."
                % check_workflows.short_text(error),
                repo_name,
            )
        ]
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        return [
            finding_tuple(
                rel,
                1,
                "%s. Its test tools cannot be checked." % problem,
                repo_name,
            )
        ]
    jobs = doc.data.get("jobs")
    root_tests = None
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        if job.get("uses") or _never_runs(job.get("if")) or job.get("container"):
            continue
        runner = _runs_on_ubuntu(job)
        if runner is None:
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        installed = set()
        unclear_install = False
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or _never_runs(step.get("if")):
                continue
            if step.get("uses"):
                continue
            run = check_workflows.run_text(step)
            if not run:
                continue
            workdir = _workdir_for(root, job, step)
            if workdir is None:
                continue
            unsafe = _unsafe_action_before(job, index)
            spath = ("jobs", job_name, "steps", index)
            start = _run_start_line(doc, spath)
            step_name = step.get("name") or "unnamed step"
            for line, command in _logical_commands(run, start):
                tokens = _split_command(command)
                if not tokens:
                    continue
                args = _pip_install_args(tokens)
                if args is not None:
                    tools, unclear = _install_tools(args, workdir, root)
                    installed |= tools
                    if unclear:
                        unclear_install = True
                    continue
                tool, target = _command_tool(tokens, root, workdir)
                if tool is None or tool in RUNNER_SHIPPED_TOOLS:
                    continue
                if tool == "__gate__":
                    if root_tests is None:
                        root_tests = _root_tests_import_pytest(root)
                    if not root_tests:
                        continue
                    fallback = _gate_fallback_runner(root)
                    if fallback is None:
                        continue
                    tool = "pytest"
                    reason = (
                        "step `%s` runs the audit gate %s and the repo root tests "
                        "import pytest (%s), but no earlier step in job `%s` installs "
                        "pytest; without it the hook falls back to %s"
                        % (
                            step_name,
                            target,
                            ", ".join(root_tests[:3]),
                            job_name,
                            fallback,
                        )
                    )
                else:
                    reason = (
                        "step `%s` runs %s, which needs `%s`, but no earlier step in "
                        "job `%s` installs `%s`"
                        % (step_name, target, tool, job_name, tool)
                    )
                if tool not in CHECKED_TOOLS or tool in installed:
                    continue
                if unsafe:
                    continue
                if unclear_install:
                    continue
                message = (
                    "%s and the %s runner image does not ship `%s`. Install `%s` "
                    "in an earlier step (for example `pip install %s`) so a missing "
                    "runner fails loud and never falls back to another test runner "
                    "(%s)." % (reason, runner, tool, tool, tool, CAUSE)
                )
                findings.append(finding_tuple(rel, line, message, repo_name))
    return findings


def check_findings(root, repo_name=""):
    """Return every P41 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    findings = _check_scripts(root, repo_name)
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its test tools cannot be checked." % problem,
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
                    "workflow check failed (%s: %s). Its test tools cannot be checked."
                    % (type(error).__name__, check_workflows.short_text(error)),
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
        description="Check that workflows install test tools before use."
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
                "Read the log and fix scripts/check_gate_tools.py."
                % (type(error).__name__, check_workflows.short_text(error)),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
