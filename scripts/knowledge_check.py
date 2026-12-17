#!/usr/bin/env python3
"""Check the CI cause knowledge base and write the manual-guard report.

This script reads `plans/knowledge/ci-causes.md` (every K entry) and the
prevention rules table in `README.md` (P1 to P26 and any later rule).

It fails when:
- a K entry is missing any of Seen, Symptom, Cause, Evidence, Fixed by,
  Did not work, Prevention or Status;
- Status is not open or closed;
- the P rule list has a gap or a duplicate;
- a K entry neither names a checker rule (P number) nor says
  `Guard: manual - <one-line reason>`;
- a named checker rule is not in the P rule list;
- the report `reports/no-automated-guard.md` is out of date.

The report lists causes with `Guard: manual`, newest first, so the next rule
to build is obvious. Use `--write-report` to update it.

Usage:
    python3 scripts/knowledge_check.py [--root .] [--write-report]
    python3 scripts/knowledge_check.py --causes PATH --rules PATH --report PATH

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

DEFAULT_CAUSES = os.path.join("plans", "knowledge", "ci-causes.md")
DEFAULT_RULES = "README.md"
DEFAULT_REPORT = os.path.join("reports", "no-automated-guard.md")
RULE = "P27"

REQUIRED_FIELDS = (
    ("seen", "Seen"),
    ("symptom", "Symptom"),
    ("cause", "Cause"),
    ("evidence", "Evidence"),
    ("fixed_by", "Fixed by"),
    ("did_not_work", "Did not work"),
    ("prevention", "Prevention"),
    ("status", "Status"),
)

HEADING_RE = re.compile(
    r"^##\s+(?P<date>\d{4}-\d{2}-\d{2})\s+-\s+(?P<title>.+?)\s+"
    r"\(K-(?P<num>\d+)\)\s+-\s+(?P<repos>.+?)\s*$"
)
K_HEADING_RE = re.compile(r"^##\s+.*\(K-(?P<num>\d+)\)")
LABEL_RE = re.compile(
    r"^(?P<label>Seen|Symptom|Cause|Evidence|Fixed by|Did not work|Prevention|"
    r"Guard|Status|Check first|Decision|Final shape)(?:\s+\([^)]*\))?:\s*(?P<value>.*)$",
    re.I,
)
RULE_ROW_RE = re.compile(r"^\|\s*P(?P<num>\d+)\s*\|\s*(?P<text>.*?)\s*\|\s*$")


def _line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def _clean(lines):
    return " ".join(" ".join(line.split()) for line in lines if line.strip()).strip()


def parse_entries(text):
    """Return every K entry with its line number and labeled fields."""
    headings = list(re.finditer(r"(?m)^##\s+.*$", text))
    entries = []
    for index, match in enumerate(headings):
        heading = match.group(0).strip()
        if "(K-" not in heading:
            continue
        start = match.start()
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        block = text[match.end():end]
        parsed_heading = HEADING_RE.match(heading)
        num_match = K_HEADING_RE.match(heading)
        number = int(parsed_heading.group("num") if parsed_heading else num_match.group("num"))
        title = (
            parsed_heading.group("title").strip()
            if parsed_heading
            else re.sub(r"\(K-\d+\).*$", "", heading.lstrip("# ")).strip()
        )
        date = parsed_heading.group("date") if parsed_heading else ""
        repos = parsed_heading.group("repos").strip() if parsed_heading else ""
        fields = {}
        field_lines = {}
        field_line = {}
        current = None
        heading_line = _line_of(text, start)
        for offset, raw in enumerate(block.splitlines()):
            label_match = LABEL_RE.match(raw.strip())
            if label_match:
                key = label_match.group("label").lower().replace(" ", "_")
                current = key
                fields[key] = label_match.group("value").strip()
                field_lines[key] = [label_match.group("value").strip()]
                field_line[key] = heading_line + offset
            elif current is not None:
                fields[current] = _clean([fields[current], raw])
                field_lines[current].append(raw.strip())
        entries.append(
            {
                "id": "K-%d" % number,
                "number": number,
                "date": date,
                "title": title,
                "repos": repos,
                "line": _line_of(text, start),
                "fields": fields,
                "field_lines": field_lines,
                "field_line": field_line,
            }
        )
    return entries


def load_entries(path):
    with open(path, encoding="utf-8") as handle:
        return parse_entries(handle.read())


def parse_rules(text):
    """Return every P rule row as (number, line number, text)."""
    rows = []
    for offset, raw in enumerate(text.splitlines(), 1):
        match = RULE_ROW_RE.match(raw.strip())
        if match:
            rows.append((int(match.group("num")), offset, match.group("text").strip()))
    return rows


def rule_numbers(rules_text):
    return {number for number, _line, _text in parse_rules(rules_text)}


def entry_label(entry):
    return "%s (%s)" % (entry.get("id") or "K-?", entry.get("title") or "untitled")


def _manual_reason(value):
    """Return the one-line manual reason, or an empty string when absent."""
    text = str(value or "").strip()
    match = re.match(r"(?i)^manual\b\s*(?:[-\u2014:]\s*)?(.*)$", text)
    if not match:
        return None
    return match.group(1).strip()


def is_manual(entry):
    return _manual_reason(entry.get("fields", {}).get("guard", "")) is not None


def _check_rules(rules_text, rules_label):
    findings = []
    rows = parse_rules(rules_text)
    if not rows:
        findings.append(
            (rules_label, 1, "prevention rules list has no P rule rows; add the P1 to Pn table to README.md.")
        )
        return findings
    seen = {}
    for number, line, _text in rows:
        if number in seen:
            findings.append(
                (rules_label, line, "prevention rules list has duplicate P%d." % number)
            )
        else:
            seen[number] = line
    highest = max(seen)
    first_line = rows[0][1]
    for number in range(1, highest + 1):
        if number not in seen:
            findings.append(
                (rules_label, first_line, "prevention rules list has a gap: P%d is missing." % number)
            )
    return findings


def _guard_findings(entry, numbers, causes_label):
    findings = []
    label = entry_label(entry)
    line = entry["line"]
    value = str(entry.get("fields", {}).get("guard", "")).strip()
    if not value:
        findings.append(
            (
                causes_label,
                line,
                "%s: missing guard: name a checker rule (for example 'P1') or write "
                "'manual - <one-line reason>'." % label,
            )
        )
        return findings
    reason = _manual_reason(value)
    if reason is not None:
        if not reason:
            findings.append(
                (
                    causes_label,
                    entry.get("field_line", {}).get("guard", line),
                    "%s: manual guard needs a one-line reason after 'manual -'." % label,
                )
            )
        else:
            extra = [
                text
                for text in entry.get("field_lines", {}).get("guard", [])[1:]
                if text.strip()
            ]
            if extra:
                findings.append(
                    (
                        causes_label,
                        entry.get("field_line", {}).get("guard", line),
                        "%s: manual guard reason must be one line." % label,
                    )
                )
        return findings
    match = re.match(r"(?i)^P(?P<num>\d+)\b", value)
    if not match:
        findings.append(
            (
                causes_label,
                line,
                "%s: guard must name a checker rule (for example 'P1') or write "
                "'manual - <one-line reason>'." % label,
            )
        )
        return findings
    number = int(match.group("num"))
    if number not in numbers:
        findings.append(
            (
                causes_label,
                line,
                "%s: guard names P%d, but the prevention rules list has no P%d." % (label, number, number),
            )
        )
    return findings


def check_findings(causes_text, rules_text, causes_label=DEFAULT_CAUSES, rules_label=DEFAULT_RULES):
    """Return (label, line, message) findings for the cause file and rule list."""
    findings = _check_rules(rules_text, rules_label)
    numbers = rule_numbers(rules_text)
    entries = parse_entries(causes_text)
    for entry in entries:
        fields = entry.get("fields", {})
        for key, display in REQUIRED_FIELDS:
            value = str(fields.get(key, "")).strip()
            if not value:
                findings.append(
                    (
                        causes_label,
                        entry["line"],
                        "%s: missing field '%s'." % (entry_label(entry), display.lower()),
                    )
                )
        status = str(fields.get("status", "")).strip().lower().rstrip(".")
        if status and status not in ("open", "closed"):
            findings.append(
                (
                    causes_label,
                    entry.get("field_line", {}).get("status", entry["line"]),
                    "%s: field 'status' must be 'open' or 'closed', got '%s'."
                    % (entry_label(entry), fields.get("status", "").strip()),
                )
            )
        findings.extend(_guard_findings(entry, numbers, causes_label))
    return findings


def check(causes_text, rules_text, causes_label=DEFAULT_CAUSES, rules_label=DEFAULT_RULES):
    """Return formatted finding lines for the cause file and rule list."""
    return [
        "%s:%d: %s %s" % (label, line, RULE, message)
        for label, line, message in check_findings(
            causes_text, rules_text, causes_label, rules_label
        )
    ]


def check_repo(root, repo_name=""):
    """Return 4-tuple findings for one checkout, for scripts/check_all.py."""
    causes_rel = DEFAULT_CAUSES.replace(os.sep, "/")
    rules_rel = DEFAULT_RULES.replace(os.sep, "/")
    label_causes = "%s/%s" % (repo_name, causes_rel) if repo_name else causes_rel
    label_rules = "%s/%s" % (repo_name, rules_rel) if repo_name else rules_rel
    causes_path = os.path.join(root, DEFAULT_CAUSES)
    rules_path = os.path.join(root, DEFAULT_RULES)
    if not os.path.isfile(causes_path):
        return []
    try:
        with open(causes_path, encoding="utf-8") as handle:
            causes_text = handle.read()
        with open(rules_path, encoding="utf-8") as handle:
            rules_text = handle.read()
    except OSError as error:
        return [(label_causes, 1, RULE, "cannot read the knowledge base: %s." % error)]
    return [
        (label, line, RULE, message)
        for label, line, message in check_findings(
            causes_text, rules_text, label_causes, label_rules
        )
    ]


def _table_cell(value):
    return " ".join(str(value or "-").split()).replace("|", "\\|")


def build_report(entries):
    """Return the markdown report of causes with no automated guard, newest first."""
    manual = [entry for entry in entries if is_manual(entry)]
    manual.sort(key=lambda entry: (entry.get("date") or "", entry.get("number") or 0), reverse=True)
    lines = [
        "# Causes with no automated check yet",
        "",
        "Generated from `plans/knowledge/ci-causes.md` by `scripts/knowledge_check.py`. "
        "Do not edit this file by hand. Newest first.",
        "",
    ]
    if not manual:
        lines.append("None. Every K entry names an automated checker rule.")
        return "\n".join(lines).rstrip() + "\n"
    first = manual[0]
    lines.append(
        "Next rule to build: **%s - %s** (%s)."
        % (first["id"], first["title"], first.get("date") or "date unknown")
    )
    lines.extend(
        [
            "",
            "| Entry | Seen | Why there is no automated check | Prevention rule to build |",
            "| --- | --- | --- | --- |",
        ]
    )
    for entry in manual:
        fields = entry.get("fields", {})
        lines.append(
            "| %s | %s | %s | %s |"
            % (
                _table_cell("%s - %s" % (entry["id"], entry["title"])),
                _table_cell(fields.get("seen") or entry.get("date")),
                _table_cell(_manual_reason(fields.get("guard", "")) or "manual"),
                _table_cell(fields.get("prevention")),
            )
        )
    return "\n".join(lines).rstrip() + "\n"


def _normalize(text):
    return text.replace("\r\n", "\n").rstrip("\n") + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check the CI cause knowledge base and write the manual-guard report."
    )
    parser.add_argument("root", nargs="?", default=None, help="repository root (default: .)")
    parser.add_argument("--root", dest="root_option", default=None, help="repository root (default: .)")
    parser.add_argument("--causes", default=None, help="path to ci-causes.md")
    parser.add_argument("--rules", default=None, help="path to README.md with the P rule table")
    parser.add_argument("--report", default=None, help="path to the manual-guard report")
    parser.add_argument(
        "--write-report",
        action="store_true",
        help="write the manual-guard report instead of checking that it is current",
    )
    args = parser.parse_args(argv)
    root = args.root_option or args.root or "."
    causes = args.causes or os.path.join(root, DEFAULT_CAUSES)
    rules = args.rules or os.path.join(root, DEFAULT_RULES)
    report = args.report or os.path.join(root, DEFAULT_REPORT)
    try:
        with open(causes, encoding="utf-8") as handle:
            causes_text = handle.read()
    except OSError as error:
        print("Cannot read %s: %s" % (causes, error), file=sys.stderr)
        return 1
    try:
        with open(rules, encoding="utf-8") as handle:
            rules_text = handle.read()
    except OSError as error:
        print("Cannot read %s: %s" % (rules, error), file=sys.stderr)
        return 1

    entries = parse_entries(causes_text)
    findings = check_findings(causes_text, rules_text, causes, rules)
    report_text = build_report(entries)
    if args.write_report:
        folder = os.path.dirname(os.path.abspath(report))
        os.makedirs(folder, exist_ok=True)
        with open(report, "w", encoding="utf-8") as handle:
            handle.write(report_text)
    elif os.path.isfile(report):
        try:
            with open(report, encoding="utf-8") as handle:
                current = handle.read()
        except OSError as error:
            findings.append((report, 1, "cannot read the report: %s." % error))
        else:
            if _normalize(current) != _normalize(report_text):
                findings.append(
                    (
                        report,
                        1,
                        "report is out of date; run python3 scripts/knowledge_check.py --write-report.",
                    )
                )
    if findings:
        for label, line, message in findings:
            print("%s:%d: %s %s" % (label, line, RULE, message))
        print("%d knowledge finding(s)." % len(findings))
        return 1
    manual_count = sum(1 for entry in entries if is_manual(entry))
    print(
        "CI knowledge base is clean (%d entries, %d prevention rules, %d manual guard(s))."
        % (len(entries), len(rule_numbers(rules_text)), manual_count)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
