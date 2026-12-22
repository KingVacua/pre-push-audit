#!/usr/bin/env python3
"""Keep the Godot GDScript style gate and named test scripts in place (P72, K-65).

K-65 was a red `godot.yml` `gdscript` job on a branch: `gdlint` reported 574
problems and `gdformat --check game` reported 24 files that would be
reformatted. The workflow's gdtoolkit steps were kept and the branch owner must
run the same tools before pushing. The same run also failed the `headless` job
because a script named by the workflow did not exist in the branch (K-55).

Rule P72 guards every checkout that carries `.github/workflows/godot.yml`:

1. The workflow must parse and keep a `gdscript` job.
2. The job must install an exact pinned `gdtoolkit==X.Y.Z` version.
3. The job must keep `gdparse`, `gdlint` and `gdformat --check` runs over
   `game`, and the `gdparse` syntax check must stay blocking.
4. Every `res://...gd` script named in the workflow must exist and not be
   empty in the checkout.

Other checkouts without `.github/workflows/godot.yml` are skipped. Malformed
workflow YAML is left to P43.

Usage:
    python3 scripts/check_gdscript_gate.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P72 what is wrong and how to fix
it (K-65).`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import re
import sys

import workflow_text as check_workflows

RULE = "P72"
CAUSE = "K-65"
WORKFLOW_REL = ".github/workflows/godot.yml"
MAX_TEXT_BYTES = 2 * 1024 * 1024
PINNED_GDTOOLKIT = re.compile(r"\bgdtoolkit==\d+\.\d+\.\d+\b")
RESOURCE_SCRIPT = re.compile(r"res://[A-Za-z0-9_./-]+\.gd")


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text, CAUSE))


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_gdscript_gate.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def applies(root):
    """True for a checkout that carries a Godot workflow."""
    path = os.path.join(root, *WORKFLOW_REL.split("/"))
    return os.path.isfile(path) and _inside(root, path)


def _line_with(text, needle):
    for number, line in enumerate(str(text or "").splitlines(), 1):
        if needle in line:
            return number
    return 0


def _truthy(value):
    if value is True:
        return True
    if isinstance(value, str) and value.strip().lower() in ("true", "1", "yes"):
        return True
    return False


def _cleaned_run(step):
    run = check_workflows.run_text(step)
    return "\n".join(
        line for line in run.splitlines() if not line.lstrip().startswith("#")
    )


def _step_findings(text, doc, job_line, steps, repo_name):
    findings = []
    install_found = False
    install_pinned = False
    parse_found = False
    parse_blocking = True
    parse_has_game = False
    lint_found = False
    lint_has_game = False
    format_found = False
    format_has_check = False
    format_has_game = False

    for step in steps:
        if not isinstance(step, dict):
            continue
        cleaned = _cleaned_run(step)
        if "gdtoolkit" in cleaned:
            install_found = True
            if PINNED_GDTOOLKIT.search(cleaned):
                install_pinned = True
        if re.search(r"(?<![\w-])gdparse\b", cleaned):
            parse_found = True
            if "game" in cleaned:
                parse_has_game = True
            if _truthy(step.get("continue-on-error")):
                parse_blocking = False
        if re.search(r"(?<![\w-])gdlint\b", cleaned):
            lint_found = True
            if "game" in cleaned:
                lint_has_game = True
        if re.search(r"(?<![\w-])gdformat\b", cleaned):
            format_found = True
            if re.search(r"(?<![\w-])gdformat\s+--check\b", cleaned):
                format_has_check = True
            if "game" in cleaned:
                format_has_game = True
    if not install_found:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                job_line,
                "gdscript job does not install gdtoolkit; restore the pinned "
                "gdtoolkit step that runs gdlint and gdformat",
                repo_name,
            )
        )
    elif not install_pinned:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                _line_with(text, "gdtoolkit") or job_line,
                "gdscript job does not pin an exact gdtoolkit==X.Y.Z version; restore the "
                "existing pinned gdtoolkit version, never float it",
                repo_name,
            )
        )
    if not parse_found:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                job_line,
                "gdscript job does not run gdparse; restore the blocking syntax check "
                "over game GDScript",
                repo_name,
            )
        )
    elif not parse_has_game:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                _line_with(text, "gdparse") or job_line,
                "gdscript job runs gdparse without the game GDScript files; restore the "
                "blocking syntax check over game",
                repo_name,
            )
        )
    elif not parse_blocking:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                _line_with(text, "gdparse") or job_line,
                "gdscript job made gdparse advisory with continue-on-error; restore the "
                "blocking syntax check",
                repo_name,
            )
        )
    if not lint_found:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                job_line,
                "gdscript job does not run gdlint; restore the gdlint game style step, "
                "never weaken the gdtoolkit gate",
                repo_name,
            )
        )
    elif not lint_has_game:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                _line_with(text, "gdlint") or job_line,
                "gdscript job runs gdlint without the game target; restore gdlint game",
                repo_name,
            )
        )
    if not format_found:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                job_line,
                "gdscript job does not run gdformat; restore the gdformat --check game "
                "style step, never weaken the gdtoolkit gate",
                repo_name,
            )
        )
    elif not format_has_check:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                _line_with(text, "gdformat") or job_line,
                "gdscript job runs gdformat without --check; restore gdformat --check game",
                repo_name,
            )
        )
    elif not format_has_game:
        findings.append(
            finding_tuple(
                WORKFLOW_REL,
                _line_with(text, "gdformat") or job_line,
                "gdscript job runs gdformat --check without the game target; restore "
                "gdformat --check game",
                repo_name,
            )
        )
    return findings


def _resource_findings(root, text, doc, resources, repo_name):
    findings = []
    for token in resources:
        rel = "game/" + token[len("res://"):]
        path = os.path.join(root, *rel.split("/"))
        problem = None
        if not os.path.isfile(path) or not _inside(root, path):
            problem = "is missing"
        else:
            try:
                if os.path.getsize(path) == 0:
                    problem = "is empty"
            except OSError as error:
                problem = "cannot be read: %s" % check_workflows.short_text(error, 100)
        if problem:
            findings.append(
                finding_tuple(
                    WORKFLOW_REL,
                    _line_with(text, token) or doc.line(("jobs",), 1),
                    "workflow names %s, but %s %s; add the new Godot test script in the "
                    "same change" % (token, rel, problem),
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P72 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root):
        return []
    path = os.path.join(root, *WORKFLOW_REL.split("/"))
    try:
        size = os.path.getsize(path)
        if size == 0:
            return [
                finding_tuple(
                    WORKFLOW_REL,
                    1,
                    "Godot workflow is empty; restore .github/workflows/godot.yml with "
                    "the gdtoolkit guard",
                    repo_name,
                )
            ]
        if size > MAX_TEXT_BYTES:
            return [
                finding_tuple(
                    WORKFLOW_REL,
                    1,
                    "Godot workflow is larger than the %d-byte limit" % MAX_TEXT_BYTES,
                    repo_name,
                )
            ]
        text = check_workflows.read_workflow_file(path)
        doc = check_workflows.load_yaml(text)
    except Exception:  # noqa: BLE001 - P43 reports parse and read errors
        return []
    if check_workflows.workflow_structure_problem(doc):
        return []
    jobs = doc.data.get("jobs") if isinstance(doc.data, dict) else None
    job = jobs.get("gdscript") if isinstance(jobs, dict) else None
    job_line = doc.line(("jobs", "gdscript"), doc.line(("jobs",), 1))
    if not isinstance(job, dict):
        return [
            finding_tuple(
                WORKFLOW_REL,
                job_line,
                "Godot workflow has no gdscript job; restore the gdscript job with the "
                "pinned gdtoolkit syntax, lint and format steps",
                repo_name,
            )
        ]
    steps = job.get("steps")
    if not isinstance(steps, list):
        return [
            finding_tuple(
                WORKFLOW_REL,
                job_line,
                "godot workflow gdscript job has no steps; restore the pinned gdtoolkit "
                "syntax, lint and format steps",
                repo_name,
            )
        ]
    findings = _step_findings(text, doc, job_line, steps, repo_name)
    resources = []
    for entry in jobs.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("steps"), list):
            continue
        for step in entry["steps"]:
            if not isinstance(step, dict):
                continue
            for token in RESOURCE_SCRIPT.findall(_cleaned_run(step)):
                if token not in resources:
                    resources.append(token)
    findings.extend(_resource_findings(root, text, doc, resources, repo_name))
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
        "%s:%d: %s %s" % item for item in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Check the Godot GDScript style gate and named scripts (P72, K-65)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
