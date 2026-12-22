#!/usr/bin/env python3
"""Keep the report and issue hardening contract in place (rule P70, cause K-69).

K-69 was a set of weak report and issue scripts: unbounded or loosely typed
input reads, stock argparse errors, unchecked ids and dates, arbitrary issue
selection, raw issue text and unsafe writes. The fix added
`scripts/report_safety.py`, wired it into the five guarded scripts, and added
`tests/test_report_scripts_hardening.py`.

Rule P70 guards that path in a checkout that carries `contract/contract.json`:

1. `scripts/report_safety.py` must exist, not be empty, and define the shared
   safety helpers.
2. `tests/test_report_scripts_hardening.py` must exist, not be empty, and keep
   the key fake-transport break tests.
3. The five guarded scripts must exist, not be empty, and import
   `report_safety`.
4. Each guarded script must use the shared plain argument parser, the shared
   redacting text helper, a bounded shared reader, and its required id, path,
   distinct-output and atomic-write helpers.

Other checkouts without the canonical contract are skipped.

Usage:
    python3 scripts/check_report_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P70 what is wrong and how to fix
it (K-69).`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import sys

import workflow_text as check_workflows

RULE = "P70"
CAUSE = "K-69"
CONTRACT_REL = "contract/contract.json"
SAFETY_REL = "scripts/report_safety.py"
HARDENING_TESTS_REL = "tests/test_report_scripts_hardening.py"
MAX_FILE_BYTES = 2 * 1024 * 1024

REPORT_SCRIPTS = (
    (
        "scripts/achievements.py",
        (
            "safety.ensure_distinct",
            "safety.write_text_atomic",
            "safety.validate_repo_name",
        ),
    ),
    (
        "scripts/ecosystem_report.py",
        (
            "safety.ensure_distinct",
            "safety.write_text_atomic",
            "safety.validate_repo_name",
        ),
    ),
    (
        "scripts/open_repeat_issues.py",
        (
            "safety.ensure_distinct",
            "safety.write_text_atomic",
            "safety.positive_id",
            "safety.safe_title",
            "safety.validate_repo_name",
        ),
    ),
    (
        "scripts/site_payload_drift_issue.py",
        (
            "safety.positive_id",
            "safety.validate_owner",
            "safety.validate_repo_name",
            "safety.validate_sha",
        ),
    ),
    (
        "scripts/first_report.py",
        ("safety.write_text_atomic",),
    ),
)
COMMON_SCRIPT_MARKERS = (
    "safety.PlainArgumentParser",
    "safety.safe_text",
)
READ_MARKERS = (
    "safety.read_text",
    "safety.read_json",
)
REQUIRED_SAFETY_CLASSES = ("PlainArgumentParser",)
REQUIRED_SAFETY_DEFS = (
    "one_line",
    "short_text",
    "reason_text",
    "redact",
    "safe_text",
    "safe_title",
    "read_text",
    "read_json",
    "validate_repo_name",
    "validate_owner",
    "positive_id",
    "validate_sha",
    "same_path",
    "ensure_distinct",
    "write_text_atomic",
    "append_text_atomic",
)
REQUIRED_TEST_CLASSES = (
    "ErrorLineMixin",
    "ArgumentErrorsTest",
    "AchievementsHardeningTest",
    "EcosystemHardeningTest",
    "SiteDriftHardeningTest",
    "OpenRepeatHardeningTest",
    "FirstReportHardeningTest",
)
REQUIRED_HARDENING_TESTS = (
    "test_every_report_and_issue_script_gives_one_plain_error_and_exit_one_for_bad_flags",
    "test_bad_catalog_and_contract_fail_plain_and_write_nothing",
    "test_bad_contract_fails_plain_and_writes_nothing",
    "test_issue_body_strips_unsafe_text_tokens_and_private_paths",
    "test_hostile_workflow_name_and_log_are_sanitized",
    "test_missing_empty_binary_and_huge_readme_fail_plain_and_leave_inputs",
)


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
        "clean run. Read the log and fix scripts/check_report_guard.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def applies(root):
    """True for a checkout that carries the canonical contract."""
    contract = os.path.join(root, CONTRACT_REL)
    return os.path.isfile(contract) and _inside(root, contract)


def _line_with(text, needle):
    for number, line in enumerate(str(text or "").splitlines(), 1):
        if needle in line:
            return number
    return 0


def _read(root, rel, repo_name):
    path = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(path) or not _inside(root, path):
        return None, None, "file is missing"
    try:
        size = os.path.getsize(path)
        if size == 0:
            return None, None, "file is empty"
        if size > MAX_FILE_BYTES:
            return None, None, "file is larger than the %d-byte limit" % MAX_FILE_BYTES
        with open(path, encoding="utf-8") as handle:
            return path, handle.read(), None
    except (OSError, UnicodeError) as error:
        return (
            path,
            None,
            "file cannot be read: %s" % check_workflows.short_text(error, 120),
        )


def _safety_findings(root, repo_name):
    _, text, problem = _read(root, SAFETY_REL, repo_name)
    if problem:
        return [
            finding_tuple(
                SAFETY_REL,
                1,
                "shared report safety helper %s; restore scripts/report_safety.py"
                % problem,
                repo_name,
            )
        ]
    findings = []
    for name in REQUIRED_SAFETY_CLASSES:
        if _line_with(text, "class %s" % name) == 0:
            findings.append(
                finding_tuple(
                    SAFETY_REL,
                    1,
                    "shared report safety helper is missing class %s; restore the K-69 "
                    "safety helper" % name,
                    repo_name,
                )
            )
    for name in REQUIRED_SAFETY_DEFS:
        if _line_with(text, "def %s(" % name) == 0:
            findings.append(
                finding_tuple(
                    SAFETY_REL,
                    1,
                    "shared report safety helper is missing def %s(); restore the K-69 "
                    "safety helper" % name,
                    repo_name,
                )
            )
    return findings


def _test_findings(root, repo_name):
    _, text, problem = _read(root, HARDENING_TESTS_REL, repo_name)
    if problem:
        return [
            finding_tuple(
                HARDENING_TESTS_REL,
                1,
                "report and issue hardening tests %s; restore the K-69 fake-transport "
                "break tests" % problem,
                repo_name,
            )
        ]
    findings = []
    for name in REQUIRED_TEST_CLASSES:
        if _line_with(text, "class %s" % name) == 0:
            findings.append(
                finding_tuple(
                    HARDENING_TESTS_REL,
                    1,
                    "report and issue hardening tests are missing class %s; restore it"
                    % name,
                    repo_name,
                )
            )
    for name in REQUIRED_HARDENING_TESTS:
        if _line_with(text, "def %s(" % name) == 0:
            findings.append(
                finding_tuple(
                    HARDENING_TESTS_REL,
                    1,
                    "report and issue hardening tests are missing break test %s; restore it"
                    % name,
                    repo_name,
                )
            )
    return findings


def _script_findings(root, repo_name):
    findings = []
    for rel, specific_markers in REPORT_SCRIPTS:
        _, text, problem = _read(root, rel, repo_name)
        if problem:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "guarded report or issue script %s; restore it with the K-69 safety "
                    "checks" % problem,
                    repo_name,
                )
            )
            continue
        if "import report_safety" not in text and "from report_safety" not in text:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "script does not import report_safety; use the shared K-69 safety "
                    "helpers",
                    repo_name,
                )
            )
        for marker in COMMON_SCRIPT_MARKERS:
            if marker not in text:
                purpose = (
                    "plain argument errors"
                    if marker == "safety.PlainArgumentParser"
                    else "redacted issue and report text"
                )
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "script does not call %s; %s must use it"
                        % (marker, purpose),
                        repo_name,
                    )
                )
        if not any(marker in text for marker in READ_MARKERS):
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "script does not use the shared bounded reader safety.read_text or "
                    "safety.read_json; read inputs with the K-69 safety helper",
                    repo_name,
                )
            )
        for marker in specific_markers:
            if marker not in text:
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "script does not call %s; restore the K-69 input, output and issue "
                        "safety check" % marker,
                        repo_name,
                    )
                )
    return findings


def check_findings(root, repo_name=""):
    """Return every P70 finding in one checkout as tuples."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if not applies(root):
        return []
    findings = _safety_findings(root, repo_name)
    findings.extend(_test_findings(root, repo_name))
    findings.extend(_script_findings(root, repo_name))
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
        description="Check the report and issue hardening contract (P70, K-69)."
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
