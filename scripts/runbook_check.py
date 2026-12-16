#!/usr/bin/env python3
"""Check that docs/RUNBOOK.md matches plans/knowledge/ci-causes.md.

Fails when:
- ci-causes.md has a K entry the runbook does not cover;
- the runbook has a K entry that is no longer in ci-causes.md;
- a generated runbook line is blank;
- the runbook text differs from what make_runbook.py generates.

Usage:
    python3 scripts/runbook_check.py [--root .] [--causes PATH] [--runbook PATH]

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

import make_runbook

DEFAULT_CAUSES = make_runbook.DEFAULT_CAUSES
DEFAULT_RUNBOOK = make_runbook.DEFAULT_OUT
ENTRY_HEADING = re.compile(r"(?m)^###\s+(K-(\d+))\b[^\n]*$")
BLANK_FIELD = re.compile(r"(?m)^- [^:\n]+:\s*$")


def runbook_ids(text):
    """Return (entry id, line number) for each heading in the runbook."""
    found = []
    for match in ENTRY_HEADING.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        found.append((match.group(1), line))
    return found


def check(entries, runbook_text, runbook_label=DEFAULT_RUNBOOK):
    """Return a list of findings for the given source entries and runbook text."""
    findings = []
    source_ids = [entry["id"] for entry in entries]
    source_set = set(source_ids)

    for entry in entries:
        if not (entry.get("id") or "").strip():
            findings.append("%s: generated entry has no K id." % runbook_label)
            continue
        if not (entry.get("title") or "").strip():
            findings.append("%s: generated line for %s is blank: title." % (runbook_label, entry["id"]))
        for label, value in make_runbook.entry_lines(entry):
            if not (label or "").strip() or not (value or "").strip():
                findings.append(
                    "%s: generated line for %s is blank: %s."
                    % (runbook_label, entry["id"], (label or "unnamed line").strip())
                )

    found = runbook_ids(runbook_text)
    found_ids = [entry_id for entry_id, _line in found]
    for entry_id in source_ids:
        if entry_id not in found_ids:
            findings.append(
                "%s: missing %s from ci-causes.md; run python3 scripts/make_runbook.py."
                % (runbook_label, entry_id)
            )
    for entry_id, line in found:
        if entry_id not in source_set:
            findings.append(
                "%s:%d: %s is no longer in ci-causes.md; run python3 scripts/make_runbook.py."
                % (runbook_label, line, entry_id)
            )
    seen = set()
    for entry_id, line in found:
        if entry_id in seen:
            findings.append("%s:%d: duplicate runbook entry %s." % (runbook_label, line, entry_id))
        seen.add(entry_id)

    for match in BLANK_FIELD.finditer(runbook_text):
        line = runbook_text.count("\n", 0, match.start()) + 1
        findings.append("%s:%d: generated line is blank: %s" % (runbook_label, line, match.group(0).strip()))

    expected = make_runbook.render(entries)
    actual = runbook_text.replace("\r\n", "\n").rstrip("\n") + "\n"
    if actual != expected:
        findings.append(
            "%s: differs from the generated output; run python3 scripts/make_runbook.py and do not edit it by hand."
            % runbook_label
        )
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check docs/RUNBOOK.md against ci-causes.md.")
    parser.add_argument("root", nargs="?", default=None, help="repository root (default: .)")
    parser.add_argument("--root", dest="root_option", default=None, help="repository root (default: .)")
    parser.add_argument("--causes", default=None, help="path to ci-causes.md")
    parser.add_argument("--runbook", default=None, help="path to docs/RUNBOOK.md")
    args = parser.parse_args(argv)
    root = args.root_option or args.root or "."
    causes = args.causes or os.path.join(root, DEFAULT_CAUSES)
    runbook = args.runbook or os.path.join(root, DEFAULT_RUNBOOK)
    try:
        entries = make_runbook.load_entries(causes)
    except OSError as error:
        print("Cannot read %s: %s" % (causes, error), file=sys.stderr)
        return 1
    try:
        with open(runbook, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        print("%s: cannot read runbook: %s" % (runbook, error))
        print("Run python3 scripts/make_runbook.py to generate it.")
        return 1
    findings = check(entries, text, runbook)
    if not findings:
        print("Runbook matches ci-causes.md (%d entries)." % len(entries))
        return 0
    for finding in findings:
        print(finding)
    print("%d runbook finding(s)." % len(findings))
    return 1


if __name__ == "__main__":
    sys.exit(main())
