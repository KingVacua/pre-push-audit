#!/usr/bin/env python3
"""Reject a workflow that fetches an unbuilt or unverified git bundle (rule P110, K-63).

K-63: a temporary apply workflow rebuilt a git bundle from base64 part files
under `p50-parts/part-*` and fetched `/tmp/p50.bundle`. Runs failed when the
part files were missing (`tail: cannot open 'p50-parts/part-*'`), when the
decoded bundle was truncated (`fatal: early EOF` / `error: index-pack died`),
or when a later edit fetched `/tmp/p50.bundle` without building it.

This guard reads every workflow in one checkout and checks each job that
fetches, pulls or clones a `.bundle` file. In that same job it must:

- build the bundle before the fetch (`git bundle create` or a base64 decode
  from part files);
- run `git bundle verify` on the bundle before the fetch;
- guard a part-file loop with a check that fails when the glob matches no files;
- check a decoded bundle is non-empty with `[ -s <bundle> ]` before the fetch;
- keep the part files in the branch, with at least one match and no empty file.

A job with no bundle fetch, and a workflow with no bundle step, are skipped.
Unreadable, malformed or structurally broken workflows fail loud. The guard
never edits the checkout. P56 still blocks temporary apply workflow names on
the default branch.

Usage:
    python3 scripts/check_bundle_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file.yml:line: P110 what is wrong and how
to fix it (K-63).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import glob
import os
import re
import sys

import workflow_text as check_workflows
from check_workflow_arguments import _run_start_line

RULE = "P110"
CAUSE = "K-63"

BUNDLE_LITERAL_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<path>[A-Za-z0-9_./${}-]+\.bundle)(?![A-Za-z0-9_])"
)
VAR_REF_RE = re.compile(
    r"\$\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}|\$(?P<plain>[A-Za-z_][A-Za-z0-9_]*)"
)
ASSIGN_RE = re.compile(
    r"^\s*(?:export\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)="
    r"(?P<value>\"[^\"]*\"|'[^']*'|[^\s;]+)"
)
GIT_FETCH_RE = re.compile(r"\bgit\s+(?:fetch|pull|clone)\b")
GIT_BUNDLE_CREATE_RE = re.compile(r"\bgit\s+bundle\s+create\b")
GIT_BUNDLE_VERIFY_RE = re.compile(r"\bgit\s+bundle\s+verify\b")
BASE64_RE = re.compile(r"\bbase64\b")
BASE64_DECODE_FLAG_RE = re.compile(r"(?:^|\s)(?:-d|--decode)(?:\s|$)")
NONEMPTY_RE = re.compile(r"(?:\[\[?|\btest\s+)\s*!?\s*-s\b")
FAILGLOB_RE = re.compile(r"\bshopt\s+-s\s+failglob\b")
GUARD_TEST_RE = re.compile(r"(?:\[\[?|\btest\s+)[^\n]*\s-[efs]\b")
EXIT_RE = re.compile(r"\b(?:exit|return)\s+[1-9][0-9]*\b")
TOKEN_RE = re.compile(r"[^\s\"'=;|&()]+")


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
        "clean run. Read the log and fix scripts/check_bundle_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _strip_quotes(value):
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def _resolve_value(value, variables):
    text = _strip_quotes(value)
    if not text:
        return None
    match = re.fullmatch(r"\$\{?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\}?", text)
    if match:
        return variables.get(match.group("name"))
    if text.endswith(".bundle"):
        return text
    return None


def _bundle_paths(line, variables):
    paths = []
    for match in BUNDLE_LITERAL_RE.finditer(line):
        path = match.group("path")
        if path not in paths:
            paths.append(path)
    for match in VAR_REF_RE.finditer(line):
        name = match.group("braced") or match.group("plain")
        value = variables.get(name)
        if value and value not in paths:
            paths.append(value)
    return paths


def _part_globs(line):
    globs = []
    for token in TOKEN_RE.findall(line):
        token = token.strip(".,:")
        if "*" in token and "part" in token.lower() and token not in globs:
            globs.append(token)
    return globs


def _is_guard_line(line, token):
    if token not in line:
        return False
    lowered = line.lower()
    if "compgen" in lowered or "shopt" in lowered or "set --" in line:
        return True
    if "=(" in line:
        return True
    if GUARD_TEST_RE.search(line):
        return True
    if re.search(r"\b(?:ls|find)\b", lowered):
        return True
    return False


def _has_exit_between(records, start_order, max_lines=4):
    count = 0
    for record in records:
        if record["order"] < start_order:
            continue
        if count >= max_lines:
            break
        if EXIT_RE.search(record["text"]):
            return True
        count += 1
    return False


def _has_part_guard(records, token, first_usage):
    for record in records:
        if record["order"] > first_usage:
            continue
        text = record["text"]
        if FAILGLOB_RE.search(text):
            return True
        if token not in text:
            continue
        lowered = text.lower()
        if "compgen" in lowered and ("-g" in lowered or "-g" in text):
            if _has_exit_between(records, record["order"]):
                return True
        if "set --" in text:
            for later in records:
                if later["order"] < record["order"]:
                    continue
                if re.search(r"\$\{?#?\}?", later["text"]):
                    if re.search(r"-eq\s+0|-lt\s+1|-eq\s+1|-gt\s+0", later["text"]):
                        if _has_exit_between(records, later["order"]):
                            return True
        if GUARD_TEST_RE.search(text) or re.search(r"\b(?:ls|find)\b", lowered):
            if _has_exit_between(records, record["order"]):
                return True
        if "=(" in text:
            match = re.search(r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)=\(", text)
            if match:
                name = match.group("name")
                for later in records:
                    if later["order"] < record["order"]:
                        continue
                    if ("#%s[@]" % name) in later["text"]:
                        if re.search(r"-eq\s+0|-lt\s+1", later["text"]):
                            if _has_exit_between(records, later["order"]):
                                return True
    return False


def _matching_parts(root, token):
    if "$" in token or "`" in token or os.path.isabs(token):
        return None
    if any(part == ".." for part in token.split("/")):
        return None
    found = []
    for path in glob.glob(os.path.join(root, token)):
        if os.path.isfile(path) and _inside(root, path):
            found.append(path)
    return sorted(found)


def _step_label(step, index):
    return str(step.get("name") or step.get("uses") or "step %d" % (index + 1))


def _job_data(doc, job_name, job):
    steps = []
    for index, step in enumerate(job.get("steps") or []):
        if not isinstance(step, dict):
            continue
        run = check_workflows.run_text(step)
        if not run:
            continue
        start = _run_start_line(doc, ("jobs", job_name, "steps", index))
        steps.append(
            {
                "index": index,
                "label": _step_label(step, index),
                "start": start,
                "lines": run.splitlines(),
            }
        )
    return steps


def _job_findings(rel, root, job_name, steps, repo_name):
    records = []
    events = []
    for step in steps:
        variables = {}
        for line_index, raw in enumerate(step["lines"]):
            text = raw.strip()
            if not text or text.startswith("#"):
                continue
            order = (step["index"], line_index)
            assign = ASSIGN_RE.match(text)
            if assign:
                resolved = _resolve_value(assign.group("value"), variables)
                if resolved:
                    variables[assign.group("name")] = resolved
            resolved_paths = _bundle_paths(text, variables)
            records.append(
                {
                    "order": order,
                    "line_no": step["start"] + line_index,
                    "text": text,
                    "paths": set(resolved_paths),
                }
            )
            if GIT_FETCH_RE.search(text) and resolved_paths:
                for target in resolved_paths:
                    events.append(
                        {
                            "kind": "fetch",
                            "order": order,
                            "line_no": step["start"] + line_index,
                            "target": target,
                            "label": step["label"],
                        }
                    )
            if (
                BASE64_RE.search(text)
                and BASE64_DECODE_FLAG_RE.search(text)
                and ">" in text
            ):
                after = text.rsplit(">", 1)[1]
                targets = _bundle_paths(after, variables) or resolved_paths
                if targets:
                    events.append(
                        {
                            "kind": "decode",
                            "order": order,
                            "line_no": step["start"] + line_index,
                            "target": targets[0],
                            "label": step["label"],
                        }
                    )
            if GIT_BUNDLE_CREATE_RE.search(text) and resolved_paths:
                events.append(
                    {
                        "kind": "create",
                        "order": order,
                        "line_no": step["start"] + line_index,
                        "target": resolved_paths[0],
                        "label": step["label"],
                    }
                )
            if GIT_BUNDLE_VERIFY_RE.search(text):
                events.append(
                    {
                        "kind": "verify",
                        "order": order,
                        "line_no": step["start"] + line_index,
                        "targets": set(resolved_paths),
                        "label": step["label"],
                    }
                )
            for token in _part_globs(text):
                events.append(
                    {
                        "kind": "part",
                        "order": order,
                        "line_no": step["start"] + line_index,
                        "token": token,
                        "text": text,
                        "label": step["label"],
                    }
                )

    fetches = [event for event in events if event["kind"] == "fetch"]
    if not fetches:
        return []
    findings = []
    decoded = [event for event in events if event["kind"] == "decode"]
    builds = [
        event for event in events if event["kind"] in ("decode", "create")
    ]
    verifies = [event for event in events if event["kind"] == "verify"]

    seen_fetches = set()
    for fetch in fetches:
        key = (fetch["order"], fetch["target"])
        if key in seen_fetches:
            continue
        seen_fetches.add(key)
        target = fetch["target"]
        line_no = fetch["line_no"]
        if not any(
            build["target"] == target and build["order"] < fetch["order"]
            for build in builds
        ):
            findings.append(
                finding_tuple(
                    rel,
                    line_no,
                    "step `%s` fetches `%s` without building it in the same job; "
                    "decode the part files or run `git bundle create %s` in this job "
                    "before the fetch" % (fetch["label"], target, target),
                    repo_name,
                )
            )
        matched_verify = [event for event in verifies if target in event["targets"]]
        if any(event["order"] < fetch["order"] for event in matched_verify):
            pass
        elif any(event["order"] >= fetch["order"] for event in matched_verify):
            findings.append(
                finding_tuple(
                    rel,
                    line_no,
                    "step `%s` runs `git bundle verify %s` after fetching; verify "
                    "the bundle before the fetch (K-63)"
                    % (fetch["label"], target),
                    repo_name,
                )
            )
        else:
            findings.append(
                finding_tuple(
                    rel,
                    line_no,
                    "step `%s` never runs `git bundle verify %s` before fetching; "
                    "verify the bundle before the fetch"
                    % (fetch["label"], target),
                    repo_name,
                )
            )
        for decode in decoded:
            if decode["target"] != target or decode["order"] >= fetch["order"]:
                continue
            checked = any(
                decode["order"] < record["order"] < fetch["order"]
                and NONEMPTY_RE.search(record["text"])
                and target in record["paths"]
                for record in records
            )
            if not checked:
                findings.append(
                    finding_tuple(
                        rel,
                        decode["line_no"],
                        "step `%s` decodes `%s` but does not check that the decoded "
                        "bundle is non-empty before fetching; add `[ -s %s ]` and "
                        "fail when it is empty" % (decode["label"], target, target),
                        repo_name,
                    )
                )

    tokens = []
    for event in events:
        if event["kind"] == "part" and event["token"] not in tokens:
            tokens.append(event["token"])
    for token in tokens:
        occurrences = [
            record
            for record in records
            if any(token in part for part in _part_globs(record["text"]))
        ]
        if not occurrences:
            continue
        usages = [
            record
            for record in occurrences
            if not _is_guard_line(record["text"], token)
        ]
        first_usage = min(
            [record["order"] for record in usages]
            or [record["order"] for record in occurrences]
        )
        line_no = min(occurrences, key=lambda record: record["order"])["line_no"]
        if not _has_part_guard(records, token, first_usage):
            findings.append(
                finding_tuple(
                    rel,
                    line_no,
                    "part glob `%s` has no empty-glob guard; fail before the loop "
                    "when the glob matches no files" % token,
                    repo_name,
                )
            )
        matches = _matching_parts(root, token)
        if matches is None:
            continue
        if not matches:
            findings.append(
                finding_tuple(
                    rel,
                    line_no,
                    "part glob `%s` matches no files in the branch; keep all part "
                    "files in the branch" % token,
                    repo_name,
                )
            )
            continue
        for path in matches:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            if size == 0:
                rel_part = os.path.relpath(path, root).replace(os.sep, "/")
                findings.append(
                    finding_tuple(
                        rel,
                        line_no,
                        "part file `%s` is empty; keep all part files in the "
                        "branch" % rel_part,
                        repo_name,
                    )
                )
    return findings


def _workflow_findings(root, repo_name, paths, problems):
    findings = []
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow %s Its git bundle steps cannot be checked"
                % problem.rstrip("."),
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
                    "workflow %s Its git bundle steps cannot be checked" % error,
                    repo_name,
                )
            )
            continue
        try:
            doc = check_workflows.load_yaml(text, strict=True)
        except Exception as error:  # noqa: BLE001 - an unreadable workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its git bundle steps cannot be "
                    "checked" % check_workflows.short_text(error),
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
                    "%s. Its git bundle steps cannot be checked" % problem,
                    repo_name,
                )
            )
            continue
        data = doc.data if isinstance(doc.data, dict) else {}
        jobs = data.get("jobs") or {}
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = _job_data(doc, job_name, job)
            findings.extend(
                _job_findings(rel, root, job_name, steps, repo_name)
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P110 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    paths, problems = check_workflows.workflow_scan(root)
    findings = _workflow_findings(root, repo_name, paths, problems)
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
    return ["%s:%d: %s %s" % item for item in check_findings(root, repo_name)]


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Check git bundle workflows for build, verify, part-glob and non-empty guards (P110, K-63)."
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
