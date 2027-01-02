#!/usr/bin/env python3
"""Reject launch-gated scheduled workflows without a clean shared skip gate (P108, K-87).

K-87: launch-gated scheduled workflows in `KingVacua/vacua-site` ran or failed
red before launch values were set, and a missing value was not named in one
plain skip line. The fix is one shared front gate that prints
`SKIP <workflow>: needs <names>.`, names every missing value in the step
summary, exits 0 with no network call, and guards every later step on its
ready output.

This guard reads a target repository checkout by path and checks its launch
gate helper, catalog and scheduled workflows. A repository with no shared
launch gate helper and no launch gate step is skipped. It fails when:

- a missing value is not named in the skip line or the step summary;
- a job runs network work before the gate;
- the helper writes a skip line while every value is set;
- a later step is not guarded on the gate's ready output;
- a gated workflow has no shared skip gate step.

It also fails loud when a checked helper or workflow cannot be read, parsed
or checked, and it never changes the target repository.

Usage:
    python3 scripts/check_launch_gate.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P108 what is wrong and how to
fix it (K-87).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import ast
import os
import re
import shlex
import subprocess
import sys
import tempfile

import workflow_text as check_workflows

RULE = "P108"
CAUSE = "K-87"
CANONICAL_GATED_REPO = "KingVacua/vacua-site"

# Names that are configuration flags, not launch blockers. VACUA_CONSTRUCTION
# switches construction mode after the gate is ready; the payment link targets
# feed the weekly payment link guard, which is not launch-gated. They must not
# be reported as launch values that the skip line has to name.
NON_LAUNCH_VALUES = frozenset(
    {
        "VACUA_CONSTRUCTION",
        "VACUA_PAYPAL_LINK",
        "VACUA_SQUARE_LINK",
    }
)
HELPER_REL = "scripts/launch_gate.py"
DOC_REL = "docs/audits/launch-gated-workflows.md"
GATE_MARKER = "scripts/launch_gate.py"
READY_GUARD_RE = re.compile(
    r"""steps\.(?P<id>[A-Za-z0-9_-]+)\.outputs\.ready\s*==\s*['"]true['"]"""
)
LAUNCH_ENV_RE = re.compile(r"\$\{\{\s*(?:secrets|vars)\.([A-Z0-9_]+)\s*\}\}")
NETWORK_MODULES = {
    "aiohttp",
    "ftplib",
    "http",
    "httpx",
    "requests",
    "smtplib",
    "socket",
    "subprocess",
    "telnetlib",
    "urllib",
}
HELPER_TIMEOUT_SECONDS = 30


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
        "clean run. Read the log and fix scripts/check_launch_gate.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _has_schedule(data):
    trigger = data.get("on") if isinstance(data, dict) else None
    if isinstance(trigger, dict):
        return "schedule" in trigger
    if isinstance(trigger, list):
        return "schedule" in trigger
    if isinstance(trigger, str):
        return trigger.strip() == "schedule"
    return False


def _step_label(step, index):
    return str(step.get("name") or step.get("uses") or "step %d" % (index + 1))


def _is_checkout(step):
    return str(step.get("uses", "")).startswith("actions/checkout@")


def _gate_target(run):
    try:
        tokens = shlex.split(str(run or ""))
    except ValueError:
        return ""
    for index, token in enumerate(tokens):
        if token.endswith(GATE_MARKER):
            return tokens[index + 1] if index + 1 < len(tokens) else ""
    return ""


def _load_helper(root, repo_name, findings):
    path = os.path.join(root, *HELPER_REL.split("/"))
    if not _inside(root, path):
        findings.append(
            finding_tuple(
                HELPER_REL,
                1,
                "shared launch gate helper is outside the checkout; its catalog cannot be checked",
                repo_name,
            )
        )
        return None, None
    if not os.path.isfile(path):
        findings.append(
            finding_tuple(
                HELPER_REL,
                1,
                "shared launch gate helper is missing; restore one shared front skip gate helper "
                "for every launch-gated workflow",
                repo_name,
            )
        )
        return None, None
    try:
        text = _read_text(path)
    except (OSError, UnicodeError) as error:
        findings.append(
            finding_tuple(
                HELPER_REL,
                1,
                "shared launch gate helper cannot be read (%s); its catalog cannot be checked"
                % check_workflows.short_text(error, 120),
                repo_name,
            )
        )
        return None, None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        findings.append(
            finding_tuple(
                HELPER_REL,
                getattr(error, "lineno", 1) or 1,
                "shared launch gate helper cannot be parsed (%s); its catalog cannot be checked"
                % check_workflows.short_text(error, 120),
                repo_name,
            )
        )
        return None, None

    for node in ast.walk(tree):
        module = ""
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            names = []
        for name in names:
            module = str(name).split(".", 1)[0]
            if module in NETWORK_MODULES:
                findings.append(
                    finding_tuple(
                        HELPER_REL,
                        getattr(node, "lineno", 1) or 1,
                        "shared launch gate helper imports %s; the missing-value skip must exit 0 "
                        "with no network call" % module,
                        repo_name,
                    )
                )

    catalog = None
    catalog_line = 1
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [target.id for target in node.targets if isinstance(target, ast.Name)]
            if "WORKFLOW_SPECS" in targets:
                catalog_line = getattr(node, "lineno", 1) or 1
                try:
                    catalog = ast.literal_eval(node.value)
                except (ValueError, SyntaxError) as error:
                    findings.append(
                        finding_tuple(
                            HELPER_REL,
                            catalog_line,
                            "shared launch gate catalog WORKFLOW_SPECS cannot be read (%s)"
                            % check_workflows.short_text(error, 120),
                            repo_name,
                        )
                    )
                    return text, None
                break
    if not isinstance(catalog, dict) or not catalog:
        if not any(
            item[0].endswith(HELPER_REL) and "WORKFLOW_SPECS" in item[3]
            for item in findings
        ):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate helper has no WORKFLOW_SPECS catalog; name every "
                    "launch-gated workflow and its launch values",
                    repo_name,
                )
            )
        return text, None

    clean = {}
    for workflow, spec in catalog.items():
        if not isinstance(workflow, str) or not workflow.strip():
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate catalog has an empty workflow name",
                    repo_name,
                )
            )
            continue
        if not isinstance(spec, dict):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate catalog entry `%s` is not a mapping" % workflow,
                    repo_name,
                )
            )
            continue
        file_name = spec.get("file")
        jobs = spec.get("jobs")
        needs = spec.get("needs")
        optional = spec.get("optional", ())
        if not isinstance(file_name, str) or not file_name.strip():
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate catalog entry `%s` has no workflow file" % workflow,
                    repo_name,
                )
            )
            continue
        if not isinstance(jobs, (list, tuple)) or not all(
            isinstance(job, str) and job.strip() for job in jobs
        ):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate catalog entry `%s` has no job list" % workflow,
                    repo_name,
                )
            )
            continue
        if not isinstance(needs, (list, tuple)) or not all(
            isinstance(name, str) and name.strip() for name in needs
        ):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate catalog entry `%s` has no launch value list" % workflow,
                    repo_name,
                )
            )
            continue
        if not isinstance(optional, (list, tuple)) or not all(
            isinstance(name, str) and name.strip() for name in optional
        ):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    catalog_line,
                    "shared launch gate catalog entry `%s` has an invalid optional value list"
                    % workflow,
                    repo_name,
                )
            )
            continue
        clean[workflow] = {
            "file": file_name.strip(),
            "jobs": tuple(jobs),
            "needs": tuple(needs),
            "optional": tuple(optional),
        }
    return text, clean or None


def _run_helper(root, workflow, env_values):
    helper = os.path.join(root, *HELPER_REL.split("/"))
    with tempfile.TemporaryDirectory() as folder:
        summary = os.path.join(folder, "summary.md")
        output = os.path.join(folder, "output.txt")
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "GITHUB_STEP_SUMMARY": summary,
            "GITHUB_OUTPUT": output,
        }
        env.update(env_values)
        answer = subprocess.run(
            [sys.executable, helper, workflow],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=HELPER_TIMEOUT_SECONDS,
        )
        summary_text = ""
        output_text = ""
        if os.path.isfile(summary):
            try:
                summary_text = _read_text(summary)
            except (OSError, UnicodeError):
                summary_text = ""
        if os.path.isfile(output):
            try:
                output_text = _read_text(output)
            except (OSError, UnicodeError):
                output_text = ""
    lines = [line.strip() for line in (answer.stdout or "").splitlines() if line.strip()]
    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    return answer.returncode, combined, lines, summary_text, output_text


def _helper_findings(root, catalog, repo_name):
    findings = []
    for workflow, spec in sorted(catalog.items()):
        needs = list(spec["needs"])
        try:
            code, combined, lines, summary, output = _run_helper(root, workflow, {})
        except (OSError, subprocess.SubprocessError) as error:
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a missing value is not named in the skip line for `%s`: helper did not run "
                    "cleanly (%s)" % (workflow, check_workflows.short_text(error, 120)),
                    repo_name,
                )
            )
            continue
        prefix = "SKIP %s: needs " % workflow
        if code != 0 or "Traceback" in combined:
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a missing value is not named in the skip line for `%s`: helper must exit 0 "
                    "with one plain skip line and no traceback" % workflow,
                    repo_name,
                )
            )
        elif len(lines) != 1 or not lines[0].startswith(prefix) or not lines[0].endswith("."):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a missing value is not named in the skip line for `%s`: helper must print "
                    "one line `SKIP %s: needs <names>.`" % (workflow, workflow),
                    repo_name,
                )
            )
        else:
            names_text = lines[0][len(prefix):-1]
            named = [part.strip() for part in names_text.split(",") if part.strip()]
            omitted = [name for name in needs if name not in named]
            if omitted:
                findings.append(
                    finding_tuple(
                        HELPER_REL,
                        1,
                        "a missing value is not named in the skip line for `%s`: %s is missing "
                        "from the skip line" % (workflow, ", ".join(omitted)),
                        repo_name,
                    )
                )
            missing_summary = [name for name in needs if name not in summary]
            if missing_summary:
                findings.append(
                    finding_tuple(
                        HELPER_REL,
                        1,
                        "a missing value is not named in the skip line for `%s`: step summary "
                        "does not name %s" % (workflow, ", ".join(missing_summary)),
                        repo_name,
                    )
                )
            if "ready=false" not in output:
                findings.append(
                    finding_tuple(
                        HELPER_REL,
                        1,
                        "a missing value is not named in the skip line for `%s`: helper must "
                        "write `ready=false` to the step output" % workflow,
                        repo_name,
                    )
                )

        all_set = {name: "present-value" for name in needs}
        try:
            code, combined, lines, _summary, output = _run_helper(root, workflow, all_set)
        except (OSError, subprocess.SubprocessError) as error:
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a skip line is written while every value is set for `%s`: helper did not "
                    "run cleanly (%s)" % (workflow, check_workflows.short_text(error, 120)),
                    repo_name,
                )
            )
            continue
        if code != 0 or "Traceback" in combined:
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a skip line is written while every value is set for `%s`: helper must exit 0 "
                    "with no traceback when every value is set" % workflow,
                    repo_name,
                )
            )
        elif any(line.startswith("SKIP ") for line in lines):
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a skip line is written while every value is set for `%s`: print READY and "
                    "set `ready=true`, never SKIP" % workflow,
                    repo_name,
                )
            )
        elif "ready=true" not in output:
            findings.append(
                finding_tuple(
                    HELPER_REL,
                    1,
                    "a skip line is written while every value is set for `%s`: helper must write "
                    "`ready=true` to the step output" % workflow,
                    repo_name,
                )
            )
    return findings


def _env_launch_values(env):
    names = set()
    if not isinstance(env, dict):
        return names
    for value in env.values():
        if isinstance(value, str):
            names.update(LAUNCH_ENV_RE.findall(value))
    return names


def _job_has_launch_env(job):
    return bool(_job_launch_values(job))


def _job_launch_values(job):
    names = _env_launch_values(job.get("env"))
    for step in job.get("steps") or []:
        if isinstance(step, dict):
            names.update(_env_launch_values(step.get("env")))
    return names - NON_LAUNCH_VALUES


def _workflow_findings(root, repo_name, catalog_index, catalog_names, findings):
    catalog_checked = "__catalog__" in catalog_index
    failed_files = set()
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its launch gate cannot be checked" % problem.rstrip("."),
                repo_name,
            )
        )
    docs = {}
    texts = {}
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        file_name = os.path.basename(rel)
        try:
            text = check_workflows.read_workflow_file(path)
        except check_workflows.WorkflowReadError as error:
            failed_files.add(file_name)
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow %s Its launch gate cannot be checked" % error,
                    repo_name,
                )
            )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - an unreadable workflow must fail loud
            failed_files.add(file_name)
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its launch gate cannot be checked"
                    % check_workflows.short_text(error),
                    repo_name,
                )
            )
            continue
        problem = check_workflows.workflow_structure_problem(doc)
        if problem:
            failed_files.add(file_name)
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "%s. Its launch gate cannot be checked" % problem,
                    repo_name,
                )
            )
            continue
        docs[os.path.basename(rel)] = (rel, doc)
        texts[os.path.basename(rel)] = text

    for file_name, (rel, doc) in sorted(docs.items()):
        data = doc.data if isinstance(doc.data, dict) else {}
        scheduled = _has_schedule(data)
        jobs = data.get("jobs") or {}
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            expected = catalog_index.get((file_name, job_name))
            expected_workflow = expected[0] if expected else None
            expected_spec = expected[1] if expected else None
            gate_indices = [
                index
                for index, step in enumerate(steps)
                if isinstance(step, dict)
                and GATE_MARKER in check_workflows.run_text(step)
            ]
            has_launch_env = _job_has_launch_env(job)
            if expected_workflow is None:
                if not catalog_checked:
                    continue
                if not scheduled:
                    continue
                if gate_indices:
                    findings.append(
                        finding_tuple(
                            rel,
                            doc.line(("jobs", job_name), doc.line(("jobs",), 1)),
                            "a gated workflow has no skip step: job `%s` has a launch gate step "
                            "but is not listed in the shared launch gate catalog" % job_name,
                            repo_name,
                        )
                    )
                elif has_launch_env:
                    findings.append(
                        finding_tuple(
                            rel,
                            doc.line(("jobs", job_name), doc.line(("jobs",), 1)),
                            "a gated workflow has no skip step: scheduled job `%s` reads a launch "
                            "value with no shared launch gate step" % job_name,
                            repo_name,
                        )
                    )
                continue
            if not gate_indices:
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(("jobs", job_name), doc.line(("jobs",), 1)),
                        "a gated workflow has no skip step: job `%s` has no shared launch gate "
                        "step; add one shared skip gate after checkout" % job_name,
                        repo_name,
                    )
                )
                continue
            if len(gate_indices) > 1:
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(("jobs", job_name), doc.line(("jobs",), 1)),
                        "a gated workflow has no skip step: job `%s` has %d launch gate steps; use "
                        "one single shared skip gate" % (job_name, len(gate_indices)),
                        repo_name,
                    )
                )
            gate_index = gate_indices[0]
            gate_step = steps[gate_index]
            gate_path = ("jobs", job_name, "steps", gate_index)
            for index, step in enumerate(steps[:gate_index]):
                if not isinstance(step, dict) or _is_checkout(step):
                    continue
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(("jobs", job_name, "steps", index), doc.line(("jobs", job_name), 1)),
                        "a job reaches network work before the gate: job `%s` step `%s` runs "
                        "before the launch gate; make the gate the first step after checkout"
                        % (job_name, _step_label(step, index)),
                        repo_name,
                    )
                )
            gate_id = str(gate_step.get("id", "")).strip()
            if not gate_id:
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(gate_path, doc.line(("jobs", job_name), 1)),
                        "an unguarded dependent step: job `%s` gate step has no id for its ready "
                        "output" % job_name,
                        repo_name,
                    )
                )
            target = _gate_target(gate_step.get("run", ""))
            if target != expected_workflow:
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(gate_path, doc.line(("jobs", job_name), 1)),
                        "a gated workflow has no skip step: job `%s` gate names %r but the shared "
                        "launch gate catalog expects %r"
                        % (job_name, target, expected_workflow),
                        repo_name,
                    )
                )
            needs = list(expected_spec["needs"])
            gate_env = gate_step.get("env") or {}
            missing_env = [
                name for name in needs if not str(gate_env.get(name, "")).strip()
            ]
            if missing_env:
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(gate_path, doc.line(("jobs", job_name), 1)),
                        "a missing value is not named in the skip line: job `%s` gate step does "
                        "not read %s; pass every launch value into the gate"
                        % (job_name, ", ".join(missing_env)),
                        repo_name,
                    )
                )
            allowed = set(needs) | set(expected_spec.get("optional", ()))
            for name in sorted(_job_launch_values(job) - allowed):
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(gate_path, doc.line(("jobs", job_name), 1)),
                        "a missing value is not named in the skip line: job `%s` uses launch "
                        "value %s but the gate does not name it" % (job_name, name),
                        repo_name,
                    )
                )
            for index in range(gate_index + 1, len(steps)):
                step = steps[index]
                if not isinstance(step, dict):
                    continue
                condition = str(step.get("if", ""))
                match = READY_GUARD_RE.search(condition)
                if match and (not gate_id or match.group("id") == gate_id):
                    continue
                findings.append(
                    finding_tuple(
                        rel,
                        doc.line(
                            ("jobs", job_name, "steps", index),
                            doc.line(("jobs", job_name), 1),
                        ),
                        "an unguarded dependent step: job `%s` step `%s` is not guarded by "
                        "`steps.%s.outputs.ready == 'true'`"
                        % (job_name, _step_label(step, index), gate_id or "launch_gate"),
                        repo_name,
                    )
                )

    for workflow, spec in sorted((catalog_index.get("__catalog__") or {}).items()):
        file_name = spec["file"]
        if file_name not in docs:
            if file_name in failed_files:
                continue
            findings.append(
                finding_tuple(
                    ".github/workflows/" + file_name,
                    1,
                    "a gated workflow has no skip step: shared launch gate catalog lists `%s` "
                    "but %s is missing" % (workflow, file_name),
                    repo_name,
                )
            )
            continue
        rel, doc = docs[file_name]
        jobs = doc.data.get("jobs") or {}
        for job_name in spec["jobs"]:
            if isinstance(jobs, dict) and job_name in jobs:
                continue
            findings.append(
                finding_tuple(
                    rel,
                    doc.line(("jobs",), 1),
                    "a gated workflow has no skip step: shared launch gate catalog lists `%s` job "
                    "`%s` but it is missing" % (workflow, job_name),
                    repo_name,
                )
            )
    return texts


def _applies(root, repo_name, paths):
    helper = os.path.join(root, *HELPER_REL.split("/"))
    if _inside(root, helper) and os.path.isfile(helper):
        return True
    if repo_name == CANONICAL_GATED_REPO:
        return True
    doc = os.path.join(root, *DOC_REL.split("/"))
    if _inside(root, doc) and os.path.isfile(doc):
        return True
    for path in paths:
        try:
            text = check_workflows.read_workflow_file(path)
        except Exception:  # noqa: BLE001 - unreadable workflows are reported when the rule applies
            continue
        if GATE_MARKER in text:
            return True
    return False


def check_findings(root, repo_name=""):
    """Return every P108 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    paths, _problems = check_workflows.workflow_scan(root)
    if not _applies(root, repo_name, paths):
        return []
    findings = []
    _helper_text, catalog = _load_helper(root, repo_name, findings)
    catalog_index = {}
    catalog_by_workflow = {}
    if isinstance(catalog, dict):
        catalog_by_workflow = catalog
        catalog_index["__catalog__"] = catalog
        for workflow, spec in catalog.items():
            for job_name in spec["jobs"]:
                catalog_index[(spec["file"], job_name)] = (workflow, spec)
    _workflow_findings(root, repo_name, catalog_index, set(catalog_by_workflow), findings)
    if isinstance(catalog, dict):
        findings.extend(_helper_findings(root, catalog, repo_name))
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
        description="Check launch-gated scheduled workflows for one shared skip gate (P108, K-87)."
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
