#!/usr/bin/env python3
"""Catch generated CI fix data that drifted from the knowledge note (P119, K-199).

The knowledge note is `plans/knowledge/ci-causes.md` (or `app/data/ci-causes.md`
where that is the repository's note, as in vacua-site). It is the source of
truth. This check compares every rule id K-1 through the newest rule with the
generated files `app/data/ci_fixes.json` and `app/data/ci_fixes_state.json`
when they exist, and with `docs/RUNBOOK.md` when it exists.

Each mismatch is its own finding and names the rule id:

- a rule in the note with no entry in a generated file;
- an entry or rule id in a generated file with no rule in the note;
- a duplicate rule id in the note or a generated file;
- a gap in the numbering (reserved K numbers in the note are not gaps);
- a mismatched rule title.

The check also reports which generated pairs it compared, which pairs are
absent in this repository, and which generated snapshots cannot be checked
automatically because they come from live GitHub data or an append-only ledger.

Usage:
    python3 scripts/check_generated_drift.py <repo-root> [--repo-name owner/name] [--check]

Output: summary lines naming the source, rule range and compared pairs, then one
finding line per mismatch, then a count. Exit 1 on findings or a failed read,
0 when clean or when the repository has no knowledge note. A missing or broken
generated pair that exists in the repository fails closed.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import traceback

RULE = "P119"
CAUSE = "K-199"
SOURCE_CANDIDATES = ("plans/knowledge/ci-causes.md", "app/data/ci-causes.md")
JSON_REL = "app/data/ci_fixes.json"
STATE_REL = "app/data/ci_fixes_state.json"
RUNBOOK_REL = "docs/RUNBOOK.md"
GENERATOR_REL = "scripts/build_ci_fixes.py"

HEADING_RE = re.compile(
    r"^##\s+(?P<date>\d{4}-\d{2}-\d{2})\s+-\s+(?P<title>.+?)\s+"
    r"\(K-(?P<num>\d+)\)\s+-\s+(?P<repos>.+?)\s*$"
)
FALLBACK_HEADING_RE = re.compile(r"^##\s+.*?\(K-(?P<num>\d+)\)")
RUNBOOK_HEADING_RE = re.compile(r"^###\s+(K-(?P<num>\d+))\s+-\s+(?P<title>.+?)\s*$")
RESERVED_RE = re.compile(r"(?mi)^Reserved K numbers:\s*(?P<value>.+)$")
ID_RE = re.compile(r"^K-(\d+)$")

# Generated files in this repository that mirror a local source file and can be
# checked here, or that are deliberately not checked automatically.
OTHER_GENERATED = (
    (
        "docs/RUNBOOK.md <- plans/knowledge/ci-causes.md",
        "checked here when present",
    ),
    (
        "reports/no-automated-guard.md <- plans/knowledge/ci-causes.md",
        "checked by scripts/knowledge_check.py (P27), not rechecked here",
    ),
    (
        "data/schedule-coverage.json and docs/schedule-gaps.md <- workflow scan",
        "not checked automatically: generated from live workflow runs across contract repos",
    ),
    (
        "data/permissions-audit.json <- workflow scan",
        "not checked automatically: generated from live contract repo workflows",
    ),
    (
        "status/contract-state.json <- contract and repo scan",
        "not checked automatically: generated from live GitHub repo state",
    ),
    (
        "status/ecosystem-report.json <- live reports",
        "not checked automatically: generated from live GitHub data",
    ),
    (
        "plans/knowledge/flakes.json <- live run ledger",
        "not checked automatically: append-only ledger written from live runs",
    ),
    (
        "docs/WORKFLOW-INVENTORY.md <- workflow inventory",
        "not checked automatically: manually checked snapshot",
    ),
)


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (
        label_of(rel, repo_name),
        int(line) if line else 1,
        RULE,
        "%s (%s)." % (text, CAUSE),
    )


def failed(error):
    message = (
        "%s the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_generated_drift.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )
    return "checker:1: %s" % message


def _line_of(text, needle):
    for number, line in enumerate(str(text or "").splitlines(), 1):
        if needle in line:
            return number
    return 1


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def resolve_source(root):
    for rel in SOURCE_CANDIDATES:
        path = os.path.join(root, *rel.split("/"))
        if os.path.isfile(path):
            return rel, path
    return None, None


def reserved_numbers(text):
    numbers = set()
    for match in RESERVED_RE.finditer(str(text or "")):
        numbers.update(int(num) for num in re.findall(r"\bK-(\d+)\b", match.group("value")))
    return numbers


def parse_source(text):
    """Return (entries, reserved). Entries keep duplicates with line numbers."""
    entries = []
    reserved = reserved_numbers(text)
    for number, raw in enumerate(str(text or "").splitlines(), 1):
        if not raw.startswith("## "):
            continue
        match = HEADING_RE.match(raw)
        if match:
            entries.append(
                {
                    "id": "K-%d" % int(match.group("num")),
                    "number": int(match.group("num")),
                    "title": match.group("title").strip(),
                    "line": number,
                }
            )
            continue
        fallback = FALLBACK_HEADING_RE.match(raw)
        if not fallback:
            continue
        num = int(fallback.group("num"))
        title = re.sub(r"^##\s+", "", raw)
        title = re.sub(r"\(K-\d+\b.*$", "", title).strip(" -")
        entries.append({"id": "K-%d" % num, "number": num, "title": title, "line": number})
    return entries, reserved


def parse_json_entries(text):
    data = json.loads(text)
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("must be a JSON object with an entries list")
    parsed = []
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("every entry must be a JSON object")
        raw_id = item.get("id")
        if isinstance(raw_id, str) and ID_RE.match(raw_id):
            rule_id = raw_id
        elif isinstance(item.get("number"), int) and not isinstance(item.get("number"), bool):
            rule_id = "K-%d" % item["number"]
        else:
            rule_id = str(raw_id or "K-?")
        parsed.append(
            {
                "id": rule_id,
                "title": item.get("title"),
            }
        )
    return parsed


def parse_state_ids(text):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("must be a JSON object")
    ids = data.get("rule_ids")
    if not isinstance(ids, list):
        raise ValueError("must hold a rule_ids list")
    return [str(item) if isinstance(item, str) else str(item) for item in ids]


def parse_runbook_entries(text):
    entries = []
    for number, raw in enumerate(str(text or "").splitlines(), 1):
        match = RUNBOOK_HEADING_RE.match(raw)
        if not match:
            continue
        entries.append(
            {
                "id": "K-%d" % int(match.group("num")),
                "number": int(match.group("num")),
                "title": match.group("title").strip(),
                "line": number,
            }
        )
    return entries


def generator_titles(root, source_text):
    """Return expected public titles from the target repo's generator, or None."""
    path = os.path.join(root, *GENERATOR_REL.split("/"))
    if not os.path.isfile(path):
        return None
    try:
        name = "generated_drift_build_ci_fixes_%d" % abs(hash(os.path.realpath(path)))
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        builder = getattr(module, "build_entries", None)
        if not callable(builder):
            return None
        expected = {}
        for entry in builder(source_text):
            if isinstance(entry, dict) and entry.get("id"):
                expected[str(entry["id"])] = entry.get("title")
        return expected or None
    except Exception:  # noqa: BLE001 - a broken generator falls back to the note title
        return None


def _duplicate_findings(entries, rel, repo_name, kind):
    findings = []
    seen = {}
    for entry in entries:
        rule_id = entry["id"]
        if rule_id in seen:
            line = entry.get("line") or _line_of("", rule_id)
            findings.append(
                finding(
                    rel,
                    line,
                    "%s is a duplicate id in %s (%s appears more than once)" % (rule_id, rel, rule_id)
                    if kind != "runbook"
                    else "%s is a duplicate id in %s" % (rule_id, rel),
                    repo_name,
                )
            )
        else:
            seen[rule_id] = entry.get("line", 1)
    return findings


def _gap_findings(ids, reserved, rel, repo_name, source_ids):
    findings = []
    numbers = []
    for rule_id in ids:
        match = ID_RE.match(rule_id)
        if match:
            numbers.append(int(match.group(1)))
    if not numbers:
        return findings
    low, high = min(numbers), max(numbers)
    present = set(numbers)
    for number in range(low, high + 1):
        if number in present or number in reserved:
            continue
        rule_id = "K-%d" % number
        findings.append(
            finding(
                rel,
                1,
                "%s is a gap in the numbering (K-%d to K-%d)" % (rule_id, low, high),
                repo_name,
            )
        )
    return findings


def _compare_artifact(
    source_entries,
    source_rel,
    artifact_entries,
    artifact_rel,
    artifact_text,
    repo_name,
    kind,
    reserved,
    expected_titles=None,
):
    findings = []
    source_by_id = {}
    source_order = []
    for entry in source_entries:
        if entry["id"] not in source_by_id:
            source_by_id[entry["id"]] = entry
            source_order.append(entry["id"])
    artifact_ids = [entry["id"] for entry in artifact_entries]
    artifact_set = set(artifact_ids)
    source_set = set(source_order)

    for rule_id in source_order:
        if rule_id not in artifact_set:
            if kind == "json":
                message = (
                    "%s is in %s but has no data entry in %s"
                    % (rule_id, source_rel, artifact_rel)
                )
            else:
                message = (
                    "%s is in %s but has no rule in %s"
                    % (rule_id, source_rel, artifact_rel)
                )
            findings.append(finding(artifact_rel, 1, message, repo_name))
    for rule_id in artifact_ids:
        if rule_id not in source_set:
            findings.append(
                finding(
                    artifact_rel,
                    _line_of(artifact_text, '"%s"' % rule_id)
                    if kind != "runbook"
                    else next(
                        (
                            entry.get("line", 1)
                            for entry in artifact_entries
                            if entry["id"] == rule_id
                        ),
                        1,
                    ),
                    "%s in %s has no rule in %s"
                    % (rule_id, artifact_rel, source_rel),
                    repo_name,
                )
            )
    findings += _duplicate_findings(artifact_entries, artifact_rel, repo_name, kind)
    if kind == "json":
        for entry in artifact_entries:
            rule_id = entry["id"]
            if rule_id not in source_by_id:
                continue
            expected = None
            if expected_titles is not None:
                expected = expected_titles.get(rule_id)
            if expected is None:
                expected = source_by_id[rule_id].get("title")
            actual = entry.get("title")
            if expected is None:
                continue
            if str(actual or "").strip() != str(expected).strip():
                findings.append(
                    finding(
                        artifact_rel,
                        _line_of(artifact_text, '"%s"' % rule_id),
                        "%s title in %s is %r, but the note expects %r"
                        % (rule_id, artifact_rel, actual, expected),
                        repo_name,
                    )
                )
    if kind == "runbook":
        for entry in artifact_entries:
            rule_id = entry["id"]
            if rule_id not in source_by_id:
                continue
            expected = source_by_id[rule_id].get("title")
            actual = entry.get("title")
            if expected is not None and str(actual or "").strip() != str(expected).strip():
                findings.append(
                    finding(
                        artifact_rel,
                        entry.get("line", 1),
                        "%s title in %s is %r, but the note expects %r"
                        % (rule_id, artifact_rel, actual, expected),
                        repo_name,
                    )
                )
    return findings


def check_report(root, repo_name=""):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    source_rel, source_path = resolve_source(root)
    report = {
        "findings": [],
        "summary": [],
        "source": source_rel,
        "source_range": None,
        "rule_count": 0,
        "compared": [],
        "skipped": [],
    }
    if source_rel is None:
        report["summary"].append(
            "Generated data drift check: no knowledge note (%s) in this repository; skipped."
            % " or ".join(SOURCE_CANDIDATES)
        )
        return report
    source_text = _read_text(source_path)
    source_entries, reserved = parse_source(source_text)
    if source_entries:
        numbers = [entry["number"] for entry in source_entries]
        report["source_range"] = (min(numbers), max(numbers))
        report["rule_count"] = len({entry["id"] for entry in source_entries})
        reserved_text = (
            "reserved " + ", ".join("K-%d" % n for n in sorted(reserved))
            if reserved
            else "no reserved K numbers"
        )
        report["summary"].append(
            "Source: %s (rule range K-%d..K-%d; %d rules; %s)."
            % (
                source_rel,
                report["source_range"][0],
                report["source_range"][1],
                report["rule_count"],
                reserved_text,
            )
        )
    else:
        report["summary"].append("Source: %s (no K rule headings found)." % source_rel)

    json_path = os.path.join(root, *JSON_REL.split("/"))
    state_path = os.path.join(root, *STATE_REL.split("/"))
    runbook_path = os.path.join(root, *RUNBOOK_REL.split("/"))
    any_ci_data = os.path.exists(json_path) or os.path.exists(state_path)
    has_runbook_pair = os.path.isfile(runbook_path) and source_rel == "plans/knowledge/ci-causes.md"

    # A note without any generated mirror has no drift to compare. Other repos
    # in the contract carry an older note and no generated data; skip those.
    if any_ci_data or has_runbook_pair:
        report["findings"] += _duplicate_findings(source_entries, source_rel, repo_name, "source")
        # Numbering continuity is owned by the canonical note. An external
        # repository's app/data copy can have its own numbering gaps without the
        # generated data drifting; keep comparing its ids and titles below.
        if source_rel == "plans/knowledge/ci-causes.md":
            report["findings"] += _gap_findings(
                [entry["id"] for entry in source_entries], reserved, source_rel, repo_name, source_entries
            )

    if any_ci_data:
        report["compared"].append(
            "%s, %s <- %s" % (JSON_REL, STATE_REL, source_rel)
        )
        if not os.path.isfile(json_path):
            report["findings"].append(
                finding(
                    JSON_REL,
                    1,
                    "%s is missing; the knowledge note exists, so the fix data must exist too"
                    % JSON_REL,
                    repo_name,
                )
            )
        else:
            try:
                json_text = _read_text(json_path)
                json_entries = parse_json_entries(json_text)
            except (OSError, ValueError) as error:
                report["findings"].append(
                    finding(JSON_REL, 1, "%s cannot be read as fix data: %s" % (JSON_REL, error), repo_name)
                )
            else:
                expected_titles = generator_titles(root, source_text)
                report["findings"] += _compare_artifact(
                    source_entries,
                    source_rel,
                    json_entries,
                    JSON_REL,
                    json_text,
                    repo_name,
                    "json",
                    reserved,
                    expected_titles=expected_titles,
                )
        if not os.path.isfile(state_path):
            report["findings"].append(
                finding(
                    STATE_REL,
                    1,
                    "%s is missing; the knowledge note exists, so the fix state must exist too"
                    % STATE_REL,
                    repo_name,
                )
            )
        else:
            try:
                state_text = _read_text(state_path)
                state_ids = parse_state_ids(state_text)
            except (OSError, ValueError) as error:
                report["findings"].append(
                    finding(STATE_REL, 1, "%s cannot be read as fix state: %s" % (STATE_REL, error), repo_name)
                )
            else:
                state_entries = [
                    {"id": rule_id, "line": _line_of(state_text, '"%s"' % rule_id) or 1}
                    for rule_id in state_ids
                ]
                report["findings"] += _compare_artifact(
                    source_entries,
                    source_rel,
                    state_entries,
                    STATE_REL,
                    state_text,
                    repo_name,
                    "state",
                    reserved,
                )
    else:
        report["skipped"].append(
            "%s, %s <- %s (not present in this repository)" % (JSON_REL, STATE_REL, source_rel)
        )

    if has_runbook_pair:
        try:
            runbook_text = _read_text(runbook_path)
        except OSError as error:
            report["findings"].append(
                finding(RUNBOOK_REL, 1, "%s cannot be read: %s" % (RUNBOOK_REL, error), repo_name)
            )
        else:
            runbook_entries = parse_runbook_entries(runbook_text)
            report["compared"].append("%s <- %s" % (RUNBOOK_REL, source_rel))
            report["findings"] += _compare_artifact(
                source_entries,
                source_rel,
                runbook_entries,
                RUNBOOK_REL,
                runbook_text,
                repo_name,
                "runbook",
                reserved,
            )
    else:
        report["skipped"].append(
            "%s <- %s (not present in this repository)" % (RUNBOOK_REL, source_rel)
        )

    report["summary"].append(
        "Compared pairs: %s."
        % ("; ".join(report["compared"]) if report["compared"] else "none present")
    )
    if report["skipped"]:
        report["summary"].append("Skipped pairs: %s." % "; ".join(report["skipped"]))
    report["summary"].append(
        "Other generated files: "
        + "; ".join("%s (%s)" % pair for pair in OTHER_GENERATED)
        + "."
    )
    return report


def check_findings(root, repo_name=""):
    """Return every P119 finding in one checkout as 4-tuples for check_all.py."""
    report = check_report(root, repo_name)
    return list(report["findings"])


def check(root, repo_name=""):
    """Return formatted finding lines for one checkout."""
    return ["%s:%d: %s %s" % item for item in check_findings(root, repo_name)]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Catch generated CI fix data that drifted from the knowledge note (P119, K-199)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--check",
        action="store_true",
        help="accepted for consistency with the other checks; findings always exit 1",
    )
    args = parser.parse_args(argv)
    try:
        report = check_report(args.root, args.repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        print(failed(error))
        print("1 findings")
        return 1
    for line in report["summary"]:
        print(line)
    for label, line, rule, message in report["findings"]:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(report["findings"]))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
