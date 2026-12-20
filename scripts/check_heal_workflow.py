#!/usr/bin/env python3
"""Check that every self-check repository also carries its own healer (P63).

A repository with `.github/workflows/self-check.yml` must also carry
`.github/workflows/heal-schedules.yml`, so a quiet schedule can restart itself
without an outside timer or a manual dispatch. The healer workflow must not use
a cron minute that any other workflow in that repository uses on any day.

The check reuses `schedule_map.scan_local_repo` for the cron expansion and
minute clash map. It reads only the checkout; it makes no API calls and writes
nothing.

Usage:
    python3 scripts/check_heal_workflow.py <repo-root> [--repo-name owner/name]

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import schedule_map  # noqa: E402

RULE = "P63"
CAUSE = "K-82"
SELF_CHECK = ".github/workflows/self-check.yml"
HEALER = ".github/workflows/heal-schedules.yml"


def _label(rel, repo_name):
    return "%s/%s" % (repo_name, rel) if repo_name else rel


def check_findings(root, repo_name=""):
    """Return P63 findings as tuples for scripts/check_all.py."""
    root = os.path.abspath(root)
    self_check = os.path.join(root, *SELF_CHECK.split("/"))
    if not os.path.isfile(self_check):
        return []
    healer = os.path.join(root, *HEALER.split("/"))
    label = _label(HEALER, repo_name)
    if not os.path.isfile(healer):
        return [
            (
                label,
                1,
                RULE,
                "repository carries .github/workflows/self-check.yml but no "
                ".github/workflows/heal-schedules.yml; add the shared healer "
                "workflow so it can restart its own quiet schedules (%s)." % CAUSE,
            )
        ]
    result = schedule_map.scan_local_repo(root, repo_name or os.path.basename(root))
    findings = []
    for error in result.get("parse_errors") or []:
        if error.get("file") in (SELF_CHECK, HEALER):
            findings.append(
                (
                    _label(error.get("file") or HEALER, repo_name),
                    1,
                    RULE,
                    "cannot parse workflow: %s (%s)." % (error.get("message"), CAUSE),
                )
            )
    seen_minutes = set()
    for clash in result.get("clashes") or []:
        files = [clash.get("file_a"), clash.get("file_b")]
        if HEALER not in files:
            continue
        other = clash.get("file_b") if clash.get("file_a") == HEALER else clash.get("file_a")
        line = clash.get("line") if clash.get("file_b") == HEALER else clash.get("line_a")
        minute_text = str(clash.get("minute") or "")
        minute_of_hour = minute_text.rsplit(":", 1)[-1]
        key = (other, minute_of_hour)
        if key in seen_minutes:
            continue
        seen_minutes.add(key)
        cron = (
            "shared cron %s" % clash.get("cron_text")
            if clash.get("shared_cron")
            else "crons %s"
            % " | ".join(
                str(value) for value in (clash.get("crons_a") or [])
                + (clash.get("crons_b") or [])
            )
        )
        findings.append(
            (
                label,
                int(line or 1),
                RULE,
                "healer workflow and %s both fire at minute :%s UTC "
                "(for example %s; %s); pick a cron minute no other workflow in "
                "this repository uses (%s)."
                % (other, minute_of_hour, minute_text, cron, CAUSE),
            )
        )
    unique, seen = [], set()
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    return [
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Require a shared healer workflow and clash-free cron (P63)."
    )
    parser.add_argument("root", nargs="?", default=".", help="repository checkout root")
    parser.add_argument("--repo-name", default="", help="output prefix, owner/name")
    args = parser.parse_args(argv)
    findings = check(args.root, args.repo_name)
    for line in findings:
        print(line)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
