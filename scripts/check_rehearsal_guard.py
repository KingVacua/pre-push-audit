#!/usr/bin/env python3
"""Keep the rehearsal hardening contract in place (rule P69, cause K-70).

K-70 was a set of weak rehearsal scripts: stock argparse usage dumps, host-clock
date defaults, temp folders created before input checks, no step timeout or
store validation, unredacted error text and bytecode writes into the
repository. The fix added `scripts/rehearsal_safety.py`, wired it into the
six guarded scripts, and added `tests/test_rehearsal_hardening.py`.

Rule P69 guards that path in a checkout that carries `contract/contract.json`:

1. `scripts/rehearsal_safety.py` must exist, not be empty, and define the
   shared safety helpers.
2. `tests/test_rehearsal_hardening.py` must exist, not be empty, and keep the
   key break tests.
3. The six guarded scripts must exist and not be empty.
4. Each guarded script must set `sys.dont_write_bytecode = True` before it
   imports `rehearsal_safety`.
5. No guarded script may read the host clock.
6. Rehearsal scripts must call the shared step timeout, and the store scripts
   must also call the shared temp, timeout and store checks; `cancel_customer`
   must use the shared plain-error path.

Other checkouts without the canonical contract are skipped.

Usage:
    python3 scripts/check_rehearsal_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P69 what is wrong and how to fix
it (K-70).`, then a count. Exit 1 when there are findings or the check itself
fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import os
import re
import sys

import workflow_text as check_workflows

RULE = "P69"
CAUSE = "K-70"
CONTRACT_REL = "contract/contract.json"
SAFETY_REL = "scripts/rehearsal_safety.py"
HARDENING_TESTS_REL = "tests/test_rehearsal_hardening.py"
MAX_FILE_BYTES = 2 * 1024 * 1024

REHEARSAL_SCRIPTS = (
    "scripts/customer_rehearsal.py",
    "scripts/lifecycle_rehearsal.py",
    "scripts/month_rehearsal.py",
    "scripts/intake_rehearsal.py",
    "scripts/cancel_rehearsal.py",
    "scripts/cancel_customer.py",
)
STORE_SCRIPTS = frozenset(
    (
        "scripts/customer_rehearsal.py",
        "scripts/lifecycle_rehearsal.py",
        "scripts/month_rehearsal.py",
        "scripts/intake_rehearsal.py",
    )
)
CHILD_SCRIPTS = frozenset(REHEARSAL_SCRIPTS) - {"scripts/cancel_customer.py"}
REQUIRED_SAFETY_DEFS = (
    "error_text",
    "refuse",
    "parse_date",
    "month_from_moment",
    "date_from_moment",
    "validate_input_file",
    "validate_temp_target",
    "make_temp_dir",
    "cleanup_temp_dir",
    "validate_step_timeout",
    "validate_current_store",
    "clock_guard",
    "call_with_timeout",
)
REQUIRED_HARDENING_TESTS = (
    "test_bad_flags_fail_plain_and_create_nothing",
    "test_bad_input_paths_fail_plain_before_creating_temp",
    "test_missing_corrupt_or_changed_store_fails_at_the_step_and_cleans",
    "test_child_timeout_fails_named_step_and_cleanup_runs",
    "test_clock_helpers_and_missing_dates_require_explicit_values",
    "test_error_lines_redact_tokens_home_paths_and_secrets",
)
HOST_CLOCK_RE = re.compile(
    r"\b(?:datetime|dt)\s*\.\s*(?:now|utcnow)\s*\("
    r"|\bdate\s*\.\s*today\s*\("
    r"|\btime\s*\.\s*time\s*\("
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
        "clean run. Read the log and fix scripts/check_rehearsal_guard.py (%s)."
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
                "shared rehearsal safety helper %s; restore scripts/rehearsal_safety.py"
                % problem,
                repo_name,
            )
        ]
    findings = []
    for name in REQUIRED_SAFETY_DEFS:
        if _line_with(text, "def %s(" % name) == 0:
            findings.append(
                finding_tuple(
                    SAFETY_REL,
                    1,
                    "shared rehearsal safety helper is missing def %s(); restore the "
                    "K-70 safety helper" % name,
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
                "rehearsal hardening tests %s; restore the K-70 break tests"
                % problem,
                repo_name,
            )
        ]
    findings = []
    if _line_with(text, "class RehearsalHardeningTest") == 0:
        findings.append(
            finding_tuple(
                HARDENING_TESTS_REL,
                1,
                "rehearsal hardening tests are missing class RehearsalHardeningTest; "
                "restore the K-70 break tests",
                repo_name,
            )
        )
    for name in REQUIRED_HARDENING_TESTS:
        if _line_with(text, "def %s(" % name) == 0:
            findings.append(
                finding_tuple(
                    HARDENING_TESTS_REL,
                    1,
                    "rehearsal hardening tests are missing break test %s; restore it"
                    % name,
                    repo_name,
                )
            )
    return findings


def _script_findings(root, repo_name):
    findings = []
    for rel in REHEARSAL_SCRIPTS:
        _, text, problem = _read(root, rel, repo_name)
        if problem:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "guarded rehearsal script %s; restore it with the K-70 safety checks"
                    % problem,
                    repo_name,
                )
            )
            continue
        lines = text.splitlines()
        bytecode_line = _line_with(text, "sys.dont_write_bytecode = True")
        import_line = _line_with(text, "import rehearsal_safety")
        if bytecode_line == 0:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "script does not set sys.dont_write_bytecode = True before sibling "
                    "imports; add it before import rehearsal_safety",
                    repo_name,
                )
            )
        elif import_line == 0:
            findings.append(
                finding_tuple(
                    rel,
                    bytecode_line,
                    "script does not import rehearsal_safety; use the shared K-70 safety "
                    "helpers",
                    repo_name,
                )
            )
        elif bytecode_line > import_line:
            findings.append(
                finding_tuple(
                    rel,
                    bytecode_line,
                    "script sets sys.dont_write_bytecode = True after import "
                    "rehearsal_safety; move it before sibling imports",
                    repo_name,
                )
            )
        for number, line in enumerate(lines, 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            match = HOST_CLOCK_RE.search(line)
            if match:
                findings.append(
                    finding_tuple(
                        rel,
                        number,
                        "script reads the host clock with %s; require explicit --date or "
                        "--month values" % match.group(0).strip(),
                        repo_name,
                    )
                )
        if rel in CHILD_SCRIPTS:
            if "rehearsal_safety.call_with_timeout" not in text:
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "script does not call rehearsal_safety.call_with_timeout; every "
                        "child step must have an explicit timeout",
                        repo_name,
                    )
                )
        if rel in STORE_SCRIPTS:
            for marker, purpose in (
                ("rehearsal_safety.validate_current_store", "validate the customer store after each child step"),
                ("rehearsal_safety.validate_step_timeout", "validate the explicit step timeout"),
                ("rehearsal_safety.make_temp_dir", "create a checked temp folder"),
                ("rehearsal_safety.cleanup_temp_dir", "clean the temp folder on pass and fail"),
            ):
                if marker not in text:
                    findings.append(
                        finding_tuple(
                            rel,
                            1,
                            "script does not call %s; %s" % (marker, purpose),
                            repo_name,
                        )
                    )
        if rel == "scripts/cancel_customer.py":
            if "rehearsal_safety.refuse" not in text:
                findings.append(
                    finding_tuple(
                        rel,
                        1,
                        "cancel_customer does not call rehearsal_safety.refuse; usage and "
                        "input errors must use the redacted plain-error path",
                        repo_name,
                    )
                )
    return findings


def check_findings(root, repo_name=""):
    """Return every P69 finding in one checkout as tuples."""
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
        description="Check the rehearsal hardening contract (P69, K-70)."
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
