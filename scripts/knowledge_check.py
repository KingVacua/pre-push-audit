#!/usr/bin/env python3
"""Check the CI cause knowledge base and write the manual-guard report.

This script reads `plans/knowledge/ci-causes.md` (every K entry) and the
prevention rules table in `README.md` (P1 to P26 and any later rule).

It fails when:
- a K entry is missing any of Seen, Symptom, Cause, Evidence, Fixed by,
  Did not work, Prevention or Status (an entry with no prevention rule);
- Status is not open or closed;
- the P rule list has a gap or a duplicate;
- a K entry neither names a checker rule (P number) nor says
  `Guard: manual - <one-line reason>`;
- a named checker rule is not in the P rule list;
- a K entry Guard names a check script that does not exist in `scripts/`;
- a `scripts/check_*.py` check script is named by no K entry and is not in
  `CHECK_SCRIPTS_WITHOUT_ENTRY`, `NON_GUARD_CHECK_SCRIPTS` or
  `KNOWN_DUPLICATE_CHECK_SCRIPTS`;
- a synced copy of the cause file uses the old format (no Prevention or Guard
  field, `Rule:` or `Fix:` fields, an old `(K-n / Pn)` heading, or `## Cause:`
  hardening sections with no K entries);
- a manual guard note names a P rule that is already an automated guard, or a
  check script that exists in `scripts/`;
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
import ast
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
RESERVED_K_RE = re.compile(r"(?mi)^Reserved K numbers:\s*(?P<value>.+)$")
RESERVED_P_RE = re.compile(r"(?mi)^Reserved P numbers:\s*(?P<value>.+)$")
PY_TOKEN_RE = re.compile(r"(?:[A-Za-z0-9_.@+-]+/)*[A-Za-z0-9_.@+-]+\.py\b")
GUARD_SCRIPT_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])(scripts/[A-Za-z0-9_]+\.py|check_[A-Za-z0-9_]+\.py)\b"
)
CHECK_SCRIPT_NAME_RE = re.compile(r"\bcheck_[A-Za-z0-9_]+\.py\b")

# Check scripts in scripts/ that no K entry names yet. Each one is a known gap
# from reports/knowledge-gaps-2026-12-26.md. Do not add a script here without a
# reason: a new scripts/check_*.py must be named by a K entry.
CHECK_SCRIPTS_WITHOUT_ENTRY = {}

# Check-prefixed scripts that are not cause guards. check_money_cycle.py lives
# in scripts/ because the money-watchdog workflow runs it, but it reports the
# monthly money cycle and opens one issue; it is not in the guard list.
NON_GUARD_CHECK_SCRIPTS = {
    "check_money_cycle.py": "money-watchdog workflow script; it reports the monthly money cycle, not a cause guard",
}

# Known duplicate check scripts, kept only until Jermont approves deletion.
# This is the single place the duplicate is listed; once he says yes, delete
# scripts/check_pytest_no_tests_guard.py and move its test to the remaining script.
KNOWN_DUPLICATE_CHECK_SCRIPTS = {
    "check_pytest_no_tests_guard.py": "byte-identical duplicate of check_godot_pytest_skip_guard.py (P113, K-121); only tests/test_pytest_no_tests_guard.py uses it",
}

# Scripts that run inside check_all.py for rules whose README row does not name
# a checker script. The checker reads check_all.py and requires the script to
# be referenced there, so a deleted import/call fails P27.
RULE_SCRIPT_DEFAULTS = {
    **{number: "check_workflows" for number in range(1, 10)},
    **{number: "hardening_rules" for number in range(11, 20)},
    20: "collect_rules",
    25: "check_workflow_state",
    26: "check_schedule_freshness",
    27: "knowledge_check",
    28: "check_test_customers",
    33: "hardening_rules",
    34: "hardening_rules",
    36: "check_workflow_commands",
    37: "check_workflow_permissions",
    38: "check_workflow_arguments",
    39: "check_workflow_secrets",
    41: "check_gate_tools",
    42: "check_doc_commands",
    43: "check_workflow_yaml",
    44: "check_workflow_shell",
    45: "check_workflow_git",
    46: "check_self_check_guard",
    47: "check_vacuainterval_registry",
    48: "check_privileged_writers",
    49: "check_roles_bot",
    50: "check_playwright_runner",
    51: "check_dependabot_manifest",
    52: "check_unittest_discover",
    53: "check_workflow_paths",
    54: "check_workflow_shape",
    55: "check_workflow_shape",
    56: "check_workflow_names",
    57: "check_shared_drift",
    58: "check_test_timing",
    59: "check_time_fragility",
    60: "schedule_map",
    61: "schedule_health",
    62: "heal_missed_schedules",
    63: "check_heal_workflow",
    64: "check_workflow_shape",
    65: "check_shared_drift",
    66: "check_gate_timeout",
    67: "check_preflight_guard",
    68: "check_flake_guard",
    69: "check_rehearsal_guard",
    70: "check_report_guard",
    71: "check_site_payload_guard",
    72: "check_gdscript_gate",
    73: "check_job_permissions",
    74: "check_run_cancellation",
    78: "check_scheduled_concurrency",
    79: "check_workflow_permissions",
    83: "check_workflow_timeouts",
    114: "check_timing_failure_guard",
    116: "check_scheduled_dispatch",
    117: "check_caps_drift",
    118: "check_workflow_liveness",
    119: "check_generated_drift",
    120: "check_date_rollover_guard",
    121: "check_money_filter_guard",
    122: "check_owner_dues_issue_guard",
    123: "check_owner_dues_billing_guard",
    124: "check_customer_yaml_guard",
    125: "check_payment_link_guard",
}
# These rules are enforced by a separate workflow step or by the tested live
# break helper rather than imported into check_all.py.
EXTERNAL_SCRIPT_RULES = {10, 21, 22, 23, 24, 30, 35, 40, 57, 65, 81, 84, 87, 88, 97, 98, 99}
# These rules are enforced by tests that the workflow test step discovers.
TEST_SCRIPT_RULES = {29, 31, 32, 58, 59, 115}


def _line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def _clean(lines):
    return " ".join(" ".join(line.split()) for line in lines if line.strip()).strip()


def parse_entries(text):
    """Return every K entry with its line number and labeled fields."""
    text = str(text or "").lstrip("\ufeff")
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
        if parsed_heading:
            number = int(parsed_heading.group("num"))
        elif num_match:
            number = int(num_match.group("num"))
        else:
            fallback = re.search(r"\(K-(\d+)\b", heading)
            if not fallback:
                continue
            number = int(fallback.group(1))
        title = (
            parsed_heading.group("title").strip()
            if parsed_heading
            else re.sub(r"\(K-\d+\b.*$", "", heading.lstrip("# ")).strip()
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


def _scan_rules(text):
    """Return parsed P rule rows and lines that look like broken rows."""
    rows = []
    malformed = []
    text = str(text or "").lstrip("\ufeff")
    for offset, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        match = RULE_ROW_RE.match(stripped)
        if match:
            rows.append((int(match.group("num")), offset, match.group("text").strip()))
            continue
        if re.match(r"^\|?\s*P\d+\b", stripped) and "|" in stripped:
            number_match = re.search(r"\bP(\d+)\b", stripped)
            number = int(number_match.group(1)) if number_match else None
            malformed.append((offset, stripped, number))
    return rows, malformed


def parse_rules(text):
    """Return every P rule row as (number, line number, text)."""
    return _scan_rules(text)[0]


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


def _reserved_numbers(causes_text):
    numbers = set()
    for match in RESERVED_K_RE.finditer(str(causes_text or "").lstrip("\ufeff")):
        numbers.update(int(num) for num in re.findall(r"\bK-(\d+)\b", match.group("value")))
    return numbers


def _reserved_rule_numbers(rules_text):
    numbers = set()
    for match in RESERVED_P_RE.finditer(str(rules_text or "").lstrip("\ufeff")):
        numbers.update(int(num) for num in re.findall(r"\bP(\d+)\b", match.group("value")))
    return numbers


def _wired_check_all_modules(check_all_text):
    try:
        tree = ast.parse(check_all_text)
    except SyntaxError:
        return set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\.", check_all_text))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            names.add(node.value.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
                if alias.asname:
                    names.add(alias.asname)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def _wiring_findings(rows, rules_label, repo_root):
    check_all_path = os.path.join(repo_root, "scripts", "check_all.py")
    if not os.path.isfile(check_all_path):
        return []
    try:
        with open(check_all_path, encoding="utf-8") as handle:
            check_all_text = handle.read()
    except (OSError, UnicodeError) as error:
        return [(check_all_path, 1, "cannot read scripts/check_all.py for rule wiring: %s." % error)]
    wired = _wired_check_all_modules(check_all_text)
    workflow_text = ""
    workflows = os.path.join(repo_root, ".github", "workflows")
    if os.path.isdir(workflows):
        for name in sorted(os.listdir(workflows)):
            if not name.endswith((".yml", ".yaml")):
                continue
            try:
                with open(os.path.join(workflows, name), encoding="utf-8") as handle:
                    workflow_text += "\n" + handle.read()
            except (OSError, UnicodeError):
                continue
    findings = []
    for number, line, text in rows:
        candidates = []
        for match in PY_TOKEN_RE.finditer(text):
            token = match.group(0)
            before = text[match.start() - 1] if match.start() > 0 else ""
            if before in "*<>" or token.startswith("*"):
                continue
            if token not in candidates:
                candidates.append(token)
        wired_ok = False
        if candidates:
            for token in candidates:
                stem = os.path.basename(token)[:-3]
                if stem in wired:
                    wired_ok = True
                    break
                if number in EXTERNAL_SCRIPT_RULES and (stem in wired or stem in workflow_text):
                    wired_ok = True
                    break
                if number in TEST_SCRIPT_RULES and token.startswith("tests/"):
                    if os.path.isfile(os.path.join(repo_root, token)):
                        wired_ok = True
                        break
            if not wired_ok:
                findings.append(
                    (
                        rules_label,
                        line,
                        "prevention rule P%d names no script wired into scripts/check_all.py (%s)."
                        % (number, ", ".join(candidates)),
                    )
                )
            continue
        expected = RULE_SCRIPT_DEFAULTS.get(number)
        if expected is None:
            findings.append(
                (
                    rules_label,
                    line,
                    "prevention rule P%d has no script wired into scripts/check_all.py." % number,
                )
            )
        elif expected not in wired:
            findings.append(
                (
                    rules_label,
                    line,
                    "prevention rule P%d has no script wired into scripts/check_all.py (%s is not called)."
                    % (number, expected),
                )
            )
    return findings


def _check_rules(rules_text, rules_label, repo_root=None):
    findings = []
    rows, malformed = _scan_rules(rules_text)
    malformed_numbers = set()
    for line, raw, number in malformed:
        display = raw if len(raw) <= 120 else raw[:117] + "..."
        findings.append(
            (
                rules_label,
                line,
                "prevention rule row cannot be parsed: %s; expected '| Pn | text |'." % display,
            )
        )
        if number is not None:
            malformed_numbers.add(number)
    if not rows:
        if not malformed:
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
    reserved = _reserved_rule_numbers(rules_text)
    for number in range(1, highest + 1):
        if number not in seen and number not in malformed_numbers and number not in reserved:
            findings.append(
                (rules_label, first_line, "prevention rules list has a gap: P%d is missing." % number)
            )
    if repo_root is not None:
        findings.extend(_wiring_findings(rows, rules_label, repo_root))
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
    if numbers is not None and number not in numbers:
        findings.append(
            (
                causes_label,
                line,
                "%s: guard names P%d, but the prevention rules list has no P%d." % (label, number, number),
            )
        )
    return findings


def _repo_script_names(repo_root):
    scripts = os.path.join(repo_root, "scripts")
    if not os.path.isdir(scripts):
        return []
    return sorted(
        name
        for name in os.listdir(scripts)
        if name.startswith("check_") and name.endswith(".py")
    )


def _script_findings(entries, numbers, causes_label, repo_root):
    """Return findings for guard scripts missing, unlisted scripts and stale manual notes."""
    findings = []
    scripts = os.path.join(repo_root, "scripts")
    check_scripts = _repo_script_names(repo_root)
    named_by_entries = set()
    for entry in entries:
        label = entry_label(entry)
        fields = entry.get("fields", {})
        text = " ".join([entry.get("title") or ""] + list(fields.values()))
        named_by_entries.update(CHECK_SCRIPT_NAME_RE.findall(text))
        guard = str(fields.get("guard", "")).strip()
        guard_line = entry.get("field_line", {}).get("guard", entry["line"])
        for token in GUARD_SCRIPT_RE.findall(guard):
            rel = token if token.startswith("scripts/") else os.path.join("scripts", token)
            if not os.path.isfile(os.path.join(repo_root, rel)):
                findings.append(
                    (
                        causes_label,
                        guard_line,
                        "%s: guard names script `%s`, but `scripts/%s` does not exist."
                        % (label, token, os.path.basename(token)),
                    )
                )
        reason = _manual_reason(guard)
        if reason is not None:
            rule_match = re.search(r"\bP(\d+)\b", reason)
            if rule_match and numbers is not None and int(rule_match.group(1)) in numbers:
                number = int(rule_match.group(1))
                findings.append(
                    (
                        causes_label,
                        guard_line,
                        "%s: manual guard names P%d, which is an automated rule; "
                        "write 'Guard: P%d' instead." % (label, number, number),
                    )
                )
            else:
                for token in CHECK_SCRIPT_NAME_RE.findall(reason):
                    if os.path.isfile(os.path.join(scripts, token)):
                        findings.append(
                            (
                                causes_label,
                                guard_line,
                                "%s: manual guard names `%s`, which is an automated check script; "
                                "name its P rule instead." % (label, token),
                            )
                        )
                        break
    exempt = (
        set(CHECK_SCRIPTS_WITHOUT_ENTRY)
        | set(NON_GUARD_CHECK_SCRIPTS)
        | set(KNOWN_DUPLICATE_CHECK_SCRIPTS)
    )
    for name in check_scripts:
        if name in named_by_entries or name in exempt:
            continue
        findings.append(
            (
                causes_label,
                1,
                "check script `scripts/%s` is named by no K entry; add a K entry that "
                "records the cause, or list it in CHECK_SCRIPTS_WITHOUT_ENTRY, "
                "NON_GUARD_CHECK_SCRIPTS or KNOWN_DUPLICATE_CHECK_SCRIPTS with a reason."
                % name,
            )
        )
    return findings


OLD_FORMAT_PATTERNS = (
    (re.compile(r"(?m)^##\s+.*\(K-\d+\s*/\s*P\d+\)"), "old K/P heading"),
    (re.compile(r"(?m)^Rule\s*(?:\(K-\d+\))?\s*:"), "Rule field instead of Prevention"),
    (re.compile(r"(?m)^Fix\s*:"), "Fix field instead of Fixed by"),
    (re.compile(r"(?m)^##\s+Cause\s*:"), "hardening Cause section with no K entry"),
    (re.compile(r"(?m)^\|\s*ID\s*\|\s*Cause\s*\|\s*Prevention rule\b"), "hardening table with no K entry"),
)


def _old_format_findings(causes_text, causes_label):
    """Return one finding when a synced copy uses the old cause-file format."""
    markers = [name for pattern, name in OLD_FORMAT_PATTERNS if pattern.search(causes_text)]
    if not markers:
        return []
    return [
        (
            causes_label,
            1,
            "old-format synced copy (%s); it has no Prevention and Guard fields and can "
            "hold K-number collisions. Re-sync it from KingVacua/pre-push-audit main and "
            "resolve collisions in the owning repository; see "
            "reports/knowledge-sync-plan-2026-12-27.md." % ", ".join(markers),
        )
    ]


def check_findings(
    causes_text,
    rules_text,
    causes_label=DEFAULT_CAUSES,
    rules_label=DEFAULT_RULES,
    repo_root=None,
):
    """Return (label, line, message) findings for the cause file and rule list.

    When rules_text is None the rules file is absent: entry shape, numbering,
    guards syntax and the report are still checked, while rule existence and
    wiring checks are skipped.
    """
    causes_text = str(causes_text or "").lstrip("\ufeff")
    if rules_text is None:
        findings = []
        numbers = None
    else:
        findings = _check_rules(rules_text, rules_label, repo_root=repo_root)
        numbers = rule_numbers(rules_text)
    entries = parse_entries(causes_text)
    findings.extend(_old_format_findings(causes_text, causes_label))
    seen_numbers = {}
    for entry in entries:
        number = entry["number"]
        if number in seen_numbers:
            findings.append(
                (
                    causes_label,
                    entry["line"],
                    "%s: duplicate K number K-%d (first entry is at line %d)."
                    % (entry_label(entry), number, seen_numbers[number]),
                )
            )
        else:
            seen_numbers[number] = entry["line"]
    reserved = _reserved_numbers(causes_text)
    if seen_numbers:
        first_line = entries[0]["line"]
        for number in range(min(seen_numbers), max(seen_numbers) + 1):
            if number not in seen_numbers and number not in reserved:
                findings.append(
                    (
                        causes_label,
                        first_line,
                        "K-%d: numbering has a gap; K-%d is missing." % (number, number),
                    )
                )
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
    if repo_root is not None:
        findings.extend(_script_findings(entries, numbers, causes_label, repo_root))
    return findings


def check(
    causes_text,
    rules_text,
    causes_label=DEFAULT_CAUSES,
    rules_label=DEFAULT_RULES,
    repo_root=None,
):
    """Return formatted finding lines for the cause file and rule list."""
    return [
        "%s:%d: %s %s" % (label, line, RULE, message)
        for label, line, message in check_findings(
            causes_text, rules_text, causes_label, rules_label, repo_root=repo_root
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
        if os.path.isfile(rules_path):
            with open(rules_path, encoding="utf-8") as handle:
                rules_text = handle.read()
        else:
            rules_text = None
    except (OSError, UnicodeError) as error:
        return [(label_causes, 1, RULE, "cannot read the knowledge base: %s." % error)]
    return [
        (label, line, RULE, message)
        for label, line, message in check_findings(
            causes_text, rules_text, label_causes, label_rules, repo_root=root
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
    text = str(text or "").lstrip("\ufeff")
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"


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
    except (OSError, UnicodeError) as error:
        print("Cannot read %s: %s" % (causes, error), file=sys.stderr)
        return 1
    if os.path.isfile(rules):
        try:
            with open(rules, encoding="utf-8") as handle:
                rules_text = handle.read()
        except (OSError, UnicodeError) as error:
            print("Cannot read %s: %s" % (rules, error), file=sys.stderr)
            return 1
    else:
        rules_text = None

    entries = parse_entries(causes_text)
    findings = check_findings(
        causes_text, rules_text, causes, rules, repo_root=root
    )
    report_text = build_report(entries)
    if findings:
        for label, line, message in findings:
            print("%s:%d: %s %s" % (label, line, RULE, message))
        print("%d knowledge finding(s)." % len(findings))
        return 1
    if args.write_report:
        if os.path.realpath(os.path.abspath(report)) == os.path.realpath(os.path.abspath(causes)):
            print("Cannot write the report over the causes file: %s" % report, file=sys.stderr)
            return 1
        existing = None
        if os.path.isfile(report):
            try:
                with open(report, encoding="utf-8") as handle:
                    existing = handle.read()
            except (OSError, UnicodeError):
                existing = None
        if existing != report_text:
            folder = os.path.dirname(os.path.abspath(report))
            os.makedirs(folder, exist_ok=True)
            with open(report, "w", encoding="utf-8") as handle:
                handle.write(report_text)
    elif os.path.isfile(report):
        try:
            with open(report, encoding="utf-8") as handle:
                current = handle.read()
        except (OSError, UnicodeError) as error:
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
    rules_count = len(rule_numbers(rules_text)) if rules_text is not None else 0
    print(
        "CI knowledge base is clean (%d entries, %d prevention rules, %d manual guard(s))."
        % (len(entries), rules_count, manual_count)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
