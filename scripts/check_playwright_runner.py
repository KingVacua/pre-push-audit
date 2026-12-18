#!/usr/bin/env python3
"""Reject Playwright browser installs on unpinned GitHub runner images (rule P50).

A job that installs Playwright browsers on `ubuntu-latest` (or another unpinned
runner) can break when GitHub moves the image to a new Ubuntu release (K-46).
Playwright 1.61.0 is the first release with Ubuntu 26.04 builds, so a job on
`ubuntu-latest` is only allowed when the workflow or repository pins Playwright
1.61.0 or later. A job that pins a runner image such as `ubuntu-24.04` passes.

The checker is narrow: it reads every workflow in a checkout, looks only at jobs
whose steps install Playwright browsers (`npx playwright install`, `playwright
install-deps`, `python -m playwright install`, or a Playwright install action),
and skips jobs that do not install a browser. Literal `if: false` jobs and
steps, reusable workflow jobs and container jobs are skipped, and an unreadable
or dynamic runner or version is skipped when it cannot be decided safely.

Usage:
    python3 scripts/check_playwright_runner.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_playwright_runner.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import traceback

import check_workflows
from check_workflow_arguments import _logical_commands, _run_start_line

RULE = "P50"
CAUSE = "K-46"
CONTRACT = os.path.join("contract", "contract.json")

# Playwright 1.61.0 is the first release that ships Ubuntu 26.04 builds.
# GitHub's ubuntu-latest image moved to Ubuntu 26.04 in November 2026 (K-46).
LATEST_MIN_SUPPORT = {"ubuntu-latest": (1, 61, 0)}

SPEC_RE = re.compile(
    r"(?i)(?:@playwright/test|playwright)(?:\[[^\]]+\])?\s*"
    r"(?:(===|==|~=|>=|<=|>|<|!=|=|@|\^|~)\s*)?"
    r"v?(\d+\.\d+(?:\.\d+)?)"
)
TOML_SPEC_RE = re.compile(
    r"(?im)^\s*[\"']?(?:@playwright/test|playwright)[\"']?\s*=\s*[\"']([^\"']+)[\"']"
)
UNPINNED_RUNNER_RE = re.compile(r"(?:^|-)latest$", re.IGNORECASE)
NON_COMMANDS = {"echo", "printf", "true", ":", "grep", "egrep", "fgrep", "rg"}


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


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_playwright_runner.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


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


def _flatten_labels(value):
    if isinstance(value, str):
        return [value.strip()]
    if isinstance(value, list):
        labels = []
        for item in value:
            labels.extend(_flatten_labels(item))
        return labels
    if isinstance(value, dict):
        return _flatten_labels(value.get("labels"))
    return []


def _matrix_values(job, key):
    strategy = job.get("strategy")
    matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
    if not isinstance(matrix, dict):
        return []
    values = []
    direct = matrix.get(key)
    if isinstance(direct, list):
        values.extend(item for item in direct if isinstance(item, str))
    includes = matrix.get("include")
    if isinstance(includes, list):
        for item in includes:
            if isinstance(item, dict) and isinstance(item.get(key), str):
                values.append(item[key])
    return values


def _runner_labels(job):
    value = job.get("runs-on")
    labels = []
    if isinstance(value, str):
        match = re.fullmatch(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}", value.strip())
        if match:
            labels.extend(_matrix_values(job, match.group(1)))
        elif "${{" not in value:
            labels.append(value.strip())
    else:
        for label in _flatten_labels(value):
            if "${{" in label:
                match = re.fullmatch(
                    r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}", label.strip()
                )
                if match:
                    labels.extend(_matrix_values(job, match.group(1)))
            else:
                labels.append(label)
    return [label for label in labels if label]


def _unpinned_labels(labels):
    unpinned = []
    for label in labels:
        text = label.strip().lower()
        if text in ("ubuntu", "ubuntu-rolling") or UNPINNED_RUNNER_RE.search(text):
            unpinned.append(label.strip())
    return unpinned


def _is_install_command(command):
    text = str(command or "").strip()
    if not text or text.startswith("#"):
        return False
    try:
        tokens = shlex.split(text, comments=True, posix=True)
    except ValueError:
        tokens = text.split()
    if not tokens:
        return False
    index = 0
    while index < len(tokens) and (
        re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[index])
        or tokens[index] in ("env", "sudo")
    ):
        index += 1
    if index < len(tokens):
        first = os.path.basename(tokens[index]).lower()
        if first in NON_COMMANDS:
            return False
    for position, token in enumerate(tokens):
        base = os.path.basename(token).lower()
        if not (base == "playwright" or base.startswith("playwright@")):
            continue
        if position + 1 >= len(tokens):
            continue
        following = tokens[position + 1].lower()
        if following in ("install", "install-deps") or following.startswith("install-"):
            return True
    return False


def _playwright_action(uses):
    if not isinstance(uses, str):
        return False
    target = uses.strip().split("@", 1)[0].lower()
    if "playwright" not in target:
        return False
    return "install" in target or "github-action" in target or target.startswith("microsoft/playwright")


def _specs_in_text(text):
    specs = []
    for match in SPEC_RE.finditer(str(text or "")):
        operator = match.group(1) or ""
        specs.append(operator + match.group(2))
    return specs


def _lower_bound(spec):
    text = str(spec or "").strip().strip("\"'")
    if not text:
        return None
    if text.startswith(("<", "!")) or "||" in text or text.lower() in ("*", "latest"):
        return None
    match = re.match(r"^(?:===|==|>=|<=|~=|>|<|!=|=|@|\^|~)?\s*v?(\d+(?:\.\d+){0,2})", text)
    if not match:
        return None
    if text.startswith((">", "<")) and not text.startswith(">="):
        operator = re.match(r"^[^\d]*", text).group(0).strip()
        if operator.startswith("<"):
            return None
    parts = [int(part) for part in match.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _repo_playwright_specs(root):
    specs = []

    package_path = os.path.join(root, "package.json")
    if os.path.isfile(package_path):
        try:
            with open(package_path, encoding="utf-8") as handle:
                package = json.load(handle)
        except (OSError, ValueError):
            package = None
        if isinstance(package, dict):
            for section in (
                "dependencies",
                "devDependencies",
                "optionalDependencies",
                "peerDependencies",
            ):
                deps = package.get(section)
                if not isinstance(deps, dict):
                    continue
                for name in ("playwright", "@playwright/test"):
                    value = deps.get(name)
                    if isinstance(value, str) and value.strip():
                        specs.append(value.strip())

    lock_path = os.path.join(root, "package-lock.json")
    if os.path.isfile(lock_path):
        try:
            with open(lock_path, encoding="utf-8") as handle:
                lock = json.load(handle)
        except (OSError, ValueError):
            lock = None
        if isinstance(lock, dict):
            packages = lock.get("packages")
            if isinstance(packages, dict):
                for key in ("node_modules/playwright", "node_modules/@playwright/test"):
                    node = packages.get(key)
                    if isinstance(node, dict) and isinstance(node.get("version"), str):
                        specs.append("==" + node["version"])
            deps = lock.get("dependencies")
            if isinstance(deps, dict):
                for name in ("playwright", "@playwright/test"):
                    node = deps.get(name)
                    if isinstance(node, dict) and isinstance(node.get("version"), str):
                        specs.append("==" + node["version"])

    try:
        names = sorted(os.listdir(root))
    except OSError:
        names = []
    for name in names:
        lower = name.lower()
        if not (lower.startswith("requirements") and (lower.endswith(".txt") or lower.endswith(".in"))):
            continue
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            specs.extend(_specs_in_text(line))

    for name in ("pyproject.toml", "Pipfile"):
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            continue
        specs.extend(_specs_in_text(text))
        for match in TOML_SPEC_RE.finditer(text):
            specs.append(match.group(1).strip())

    unique = []
    for item in specs:
        if item not in unique:
            unique.append(item)
    return unique


def _known_support(specs, runner):
    minimum = LATEST_MIN_SUPPORT.get(str(runner).strip().lower())
    if minimum is None or not specs:
        return False
    bounds = []
    for spec in specs:
        bound = _lower_bound(spec)
        if bound is None:
            return False
        bounds.append(bound)
    return all(bound >= minimum for bound in bounds)


def _install_hits(job, doc, job_name, steps):
    hits = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or _never_runs(step.get("if")):
            continue
        spath = ("jobs", job_name, "steps", index)
        uses = step.get("uses")
        if _playwright_action(uses):
            line = doc.line(spath + ("uses",), default=doc.line(spath))
            hits.append((line, step.get("name") or uses))
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        start = _run_start_line(doc, spath)
        for line, command in _logical_commands(run, start):
            if _is_install_command(command):
                hits.append((line, step.get("name") or "run step"))
    return hits


def _job_findings(root, rel, doc, repo_name):
    findings = []
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    if not isinstance(jobs, dict):
        return findings
    repo_specs = None
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        if job.get("uses") or _never_runs(job.get("if")) or job.get("container"):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        hits = _install_hits(job, doc, job_name, steps)
        if not hits:
            continue
        labels = _runner_labels(job)
        if not labels:
            continue
        unpinned = _unpinned_labels(labels)
        if not unpinned:
            continue
        job_specs = []
        for step in steps:
            if not isinstance(step, dict) or _never_runs(step.get("if")):
                continue
            job_specs.extend(_specs_in_text(check_workflows.run_text(step)))
        specs = job_specs
        if not specs:
            if repo_specs is None:
                repo_specs = _repo_playwright_specs(root)
            specs = repo_specs
        bad_runners = [
            runner for runner in unpinned if not _known_support(specs, runner)
        ]
        if not bad_runners:
            continue
        line, _step_name = hits[0]
        runner = bad_runners[0]
        if specs:
            version_text = ", ".join(specs[:3])
            if runner.lower() == "ubuntu-latest":
                why = (
                    "Playwright %s is pinned, but %s is the first release that supports "
                    "the ubuntu-latest image (Ubuntu 26.04)"
                    % (version_text, "1.61.0")
                )
            else:
                why = (
                    "Playwright %s is pinned, but there is no known support for the "
                    "unpinned runner `%s`" % (version_text, runner)
                )
        else:
            version_text = "no pinned version"
            if runner.lower() == "ubuntu-latest":
                why = (
                    "no pinned Playwright version supports the ubuntu-latest image "
                    "(Ubuntu 26.04; Playwright 1.61.0 or later supports it)"
                )
            else:
                why = "no pinned Playwright version is known to support the unpinned runner `%s`" % runner
        message = (
            "job `%s` installs Playwright browsers on runner `%s`; %s; pin `runs-on` "
            "to `ubuntu-24.04` or another supported pinned image, or upgrade Playwright "
            "to 1.61.0 or later"
            % (job_name, runner, why)
        )
        findings.append(finding_tuple(rel, line, message, repo_name))
    return findings


def _workflow_findings(root, repo_name):
    findings = []
    for path in check_workflows.workflow_files(root):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be read (%s); its Playwright jobs cannot be checked"
                    % (error.strerror or error),
                    repo_name,
                )
            )
            continue
        try:
            doc = check_workflows.load_yaml(text)
        except Exception as error:  # noqa: BLE001 - a bad workflow must still get a finding
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s); its Playwright jobs cannot be checked"
                    % error,
                    repo_name,
                )
            )
            continue
        findings.extend(_job_findings(root, rel, doc, repo_name))
    return findings


def check_findings(root, repo_name=""):
    """Return every P50 finding in one checkout as tuples for check_all.py."""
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
    parser = argparse.ArgumentParser(
        description="Check that Playwright browser installs use a supported pinned runner."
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
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        failed_finding = (
            "checker",
            1,
            RULE,
            "the check itself failed (%s: %s). A run that fails is not a clean run. "
            "Read the log and fix scripts/check_playwright_runner.py (%s)."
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
