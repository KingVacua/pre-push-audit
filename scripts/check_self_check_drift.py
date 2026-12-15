#!/usr/bin/env python3
"""Catch a self-check workflow that is not what its template renders.

Usage:
    python3 scripts/check_self_check_drift.py <repo-root> [--repo-name owner/name]

The rule is P22. A repository that has the self-check script at
`.github/self-check/self_check.py`, or a second copy at `scripts/self_check.py`
as this repository does, must have `.github/workflows/self-check.yml` equal to
what `workflow_text(cron, keepalive_cron)` renders from the two cron lines in
that workflow. A repository without a template is skipped, so the rule reports
drift only.

When the template is missing its render function, cannot be loaded, the workflow
is missing or the workflow does not hold two cron lines, the rule prints a P22
finding for that file. A repository with a template never passes in silence.

When the check itself fails, it prints a P22 finding too and the traceback to
stderr, because a run that fails must never look clean.

Exit 1 when a template does not render the workflow, a file is missing or
unusable, or the check itself fails, 0 otherwise.
"""

import argparse
import importlib.util
import os
import re
import sys
import traceback

WORKFLOW = os.path.join(".github", "workflows", "self-check.yml")
TEMPLATES = (
    os.path.join(".github", "self-check", "self_check.py"),
    os.path.join("scripts", "self_check.py"),
)
CRON = re.compile(r"^\s+- cron: '([^']+)'$", re.MULTILINE)


def first_different_line(mine, theirs):
    """Return the 1-based number of the first line that differs."""
    mine_lines = mine.split("\n")
    theirs_lines = theirs.split("\n")
    line = 1
    for left, right in zip(mine_lines, theirs_lines):
        if left != right:
            break
        line += 1
    return min(line, len(mine_lines), len(theirs_lines))


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding(rel, line, message, repo_name):
    """One finding line in the format the checker uses."""
    return "%s:%d: P22 %s" % (label_of(rel, repo_name), int(line), message)


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P22 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_self_check_drift.py." % (type(error).__name__, error)
    )
    return "checker:1: %s" % message


def load_template(root, rel):
    """Import one self-check template and return its module."""
    path = os.path.join(root, rel)
    name = "self_check_template_" + re.sub(r"\W", "_", rel)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load %s" % label_of(rel, ""))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(root, repo_name=""):
    """Return a list of finding lines in the format the checker uses."""
    templates = [rel for rel in TEMPLATES if os.path.isfile(os.path.join(root, rel))]
    if not templates:
        return []

    workflow_path = os.path.join(root, WORKFLOW)
    if not os.path.isfile(workflow_path):
        return [
            finding(
                WORKFLOW,
                1,
                "the repository has %s but no %s. Render the workflow from the template "
                "and commit it." % (", ".join(label_of(rel, "") for rel in templates), label_of(WORKFLOW, "")),
                repo_name,
            )
        ]
    try:
        with open(workflow_path, encoding="utf-8") as handle:
            committed = handle.read()
    except OSError as error:
        return [
            finding(
                WORKFLOW,
                1,
                "%s cannot be read (%s). The template render cannot be checked."
                % (label_of(WORKFLOW, ""), error.strerror or error),
                repo_name,
            )
        ]

    crons = CRON.findall(committed)
    if len(crons) != 2:
        return [
            finding(
                WORKFLOW,
                1,
                "%s must hold two cron lines, one for the self-check and one for the keepalive, "
                "and it holds %d. Render the workflow from the template." % (label_of(WORKFLOW, ""), len(crons)),
                repo_name,
            )
        ]

    out = []
    for rel in templates:
        template_label = label_of(rel, "")
        try:
            module = load_template(root, rel)
            render = getattr(module, "workflow_text", None)
            if not callable(render):
                raise AttributeError("workflow_text is missing")
            rendered = render(crons[0], crons[1])
            if not isinstance(rendered, str):
                raise TypeError("workflow_text returned %s, not text" % type(rendered).__name__)
        except Exception as error:  # noqa: BLE001 - one bad template must be a finding
            out.append(
                finding(
                    rel,
                    1,
                    "%s cannot render %s (%s: %s). Fix the template or its render function."
                    % (template_label, label_of(WORKFLOW, ""), type(error).__name__, error),
                    repo_name,
                )
            )
            continue

        if rendered == committed:
            continue
        line = first_different_line(committed, rendered)
        out.append(
            finding(
                WORKFLOW,
                line,
                "%s does not render this workflow (first difference at line %d, %d bytes here, "
                "%d bytes rendered). Render %s from the template and commit the result."
                % (
                    template_label,
                    line,
                    len(committed.encode("utf-8")),
                    len(rendered.encode("utf-8")),
                    label_of(WORKFLOW, ""),
                ),
                repo_name,
            )
        )
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Catch a self-check workflow that drifted from its template."
    )
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)

    try:
        findings = check(args.root, args.repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        findings = [failed(error)]
    for finding_line in findings:
        print(finding_line)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
