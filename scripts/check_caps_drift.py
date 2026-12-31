#!/usr/bin/env python3
"""Check free run cap numbers against config/free-owner-run.json (rule P117, K-196).

The cap values in `config/free-owner-run.json` are the source of truth. This
guard reads that file and fails when a current doc line, a source comment or a
cap assertion in `tests/test_free_owner_run.py` quotes a different number.

Covered docs: `README.md`, `OPERATIONS.md` (root or `docs/`),
`docs/SERVICE-RUNBOOK.md`, `docs/CI-KNOWLEDGE.md` when present,
`docs/free-owner-run.md` and the generated historical docs are skipped so old
run notes and merged heads do not fail. Example lines, placeholder text and
fenced code examples are skipped. A cap line needs the cap name beside its
number so reason-code lists with unrelated counts do not match.

Usage:
    python3 scripts/check_caps_drift.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/file:line: P117 cap <name> is <doc> in
<file> but config/free-owner-run.json says <real> (K-196).`, then a count.
Exit 1 on findings, a missing or bad config file, or a failed read; 0 when
clean. A missing config file prints one plain line naming it.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys

RULE = "P117"
CAUSE = "K-196"
CONFIG_REL = "config/free-owner-run.json"
CAP_KEYS = (
    "daily_cap",
    "account_daily_cap",
    "family_weekly_cap",
    "account_weekly_cap",
)
SOURCE_DEFAULTS = {
    "DEFAULT_DAILY_CAP": "daily_cap",
    "DEFAULT_ACCOUNT_DAILY_CAP": "account_daily_cap",
    "DEFAULT_FAMILY_WEEKLY_CAP": "family_weekly_cap",
    "DEFAULT_ACCOUNT_WEEKLY_CAP": "account_weekly_cap",
}
DOC_FILES = (
    "README.md",
    "OPERATIONS.md",
    "docs/OPERATIONS.md",
    "docs/SERVICE-RUNBOOK.md",
    "docs/CI-KNOWLEDGE.md",
    "docs/free-owner-run.md",
    "docs/RUNBOOK.md",
    "plans/knowledge/ci-causes.md",
)
# Generated or historical docs quote old runs and merged heads. Do not treat
# their old snapshots as current cap claims.
HISTORICAL_FILES = {
    "docs/RUNBOOK.md",
    "plans/knowledge/ci-causes.md",
}
FEATURE_FILES = (
    CONFIG_REL,
    "scripts/free_owner_run.py",
    "docs/free-owner-run.md",
    ".github/workflows/free-owner-run.yml",
)
TEST_FILE = "tests/test_free_owner_run.py"
SOURCE_FILE = "scripts/free_owner_run.py"

KEY_VALUE_RE = re.compile(
    r"(?<![A-Za-z0-9_])`?(?P<key>account_daily_cap|family_weekly_cap|"
    r"account_weekly_cap|daily_cap)`?(?![A-Za-z0-9_])"
    r"[\s`:|=~-]*(?P<num>\d+)\b"
)
PHRASE_PATTERNS = (
    (
        re.compile(r"(?<![A-Za-z0-9])(?P<num>\d+)[- ]run daily cap\b", re.I),
        {"daily_cap": "num"},
    ),
    (
        re.compile(r"\bdaily per-account cap stays\s+(?P<num>\d+)\b", re.I),
        {"account_daily_cap": "num"},
    ),
    (
        re.compile(
            r"\brolling weekly caps to\s+(?P<fam>\d+)\s+for a family and\s+"
            r"(?P<acct>\d+)\s+for an account\b",
            re.I,
        ),
        {"family_weekly_cap": "fam", "account_weekly_cap": "acct"},
    ),
    (
        re.compile(
            r"\bdaily caps\s*\(\s*(?P<d>\d+)\s*/\s*(?P<a>\d+)\s*\)", re.I
        ),
        {"daily_cap": "d", "account_daily_cap": "a"},
    ),
    (
        re.compile(
            r"\bweekly caps\s*\(\s*(?P<f>\d+)\s*/\s*(?P<a>\d+)\s*\)", re.I
        ),
        {"family_weekly_cap": "f", "account_weekly_cap": "a"},
    ),
    (
        re.compile(
            r"(?<![A-Za-z0-9-])(?P<label>account daily|family weekly|"
            r"account weekly|daily) cap\s*(?:(?:is|of|to|stays|remains)\b|[:=])?"
            r"\s*(?P<num>\d+)\b",
            re.I,
        ),
        None,
    ),
)
HISTORY_RE = re.compile(
    r"\bmerged\b|\bmerge commit\b|\bmerged head\b|\bPR\s*#\d+\b|"
    r"\bruns?\s+\d{5,}\b|\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b",
    re.I,
)
PLACEHOLDER_RE = re.compile(
    r"<[^>\n]+>|\{[^}\n]+\}|\bYYYY-MM\b|\byour-email@example\.com\b|"
    r"\bexample\b|\be\.g\.|\bplaceholder\b",
    re.I,
)


class CapsConfigError(RuntimeError):
    """The cap config file is missing, unreadable or invalid."""


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (
        label_of(rel, repo_name),
        int(line),
        RULE,
        "%s (%s)." % (text, CAUSE),
    )


def _cap_message(cap, doc_value, real_value, rel):
    return (
        "cap %s is %s in %s but config/free-owner-run.json says %s"
        % (cap, doc_value, rel.replace(os.sep, "/"), real_value)
    )


def _has_feature(root):
    for rel in FEATURE_FILES:
        if os.path.exists(os.path.join(root, *rel.split("/"))):
            return True
    return False


def load_caps(root):
    """Read the four free run caps from config/free-owner-run.json."""
    path = os.path.join(root, *CONFIG_REL.split("/"))
    if not os.path.isfile(path):
        raise CapsConfigError("missing config file %s" % CONFIG_REL)
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except OSError as error:
        raise CapsConfigError(
            "cannot read config file %s: %s" % (CONFIG_REL, error.strerror or error)
        ) from error
    except ValueError as error:
        raise CapsConfigError(
            "config file %s is not valid JSON: %s" % (CONFIG_REL, error)
        ) from error
    if not isinstance(payload, dict):
        raise CapsConfigError("config file %s must hold a JSON object" % CONFIG_REL)
    caps = {}
    for key in CAP_KEYS:
        if key not in payload:
            raise CapsConfigError("config file %s is missing %s" % (CONFIG_REL, key))
        value = payload[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise CapsConfigError(
                "config file %s has a bad %s value" % (CONFIG_REL, key)
            )
        caps[key] = value
    return caps


def _skip_line(line, rel):
    if rel.replace(os.sep, "/") in HISTORICAL_FILES:
        return True
    text = line.strip()
    if not text:
        return True
    if HISTORY_RE.search(text) or PLACEHOLDER_RE.search(text):
        return True
    return False


def _line_claims(line):
    """Yield (cap name, doc number) for every cap claim on one line."""
    for match in KEY_VALUE_RE.finditer(line):
        yield match.group("key"), int(match.group("num"))
    for pattern, mapping in PHRASE_PATTERNS:
        for match in pattern.finditer(line):
            if mapping is not None:
                for cap, group in mapping.items():
                    yield cap, int(match.group(group))
                continue
            label = match.group("label").lower()
            cap = {
                "account daily": "account_daily_cap",
                "family weekly": "family_weekly_cap",
                "account weekly": "account_weekly_cap",
                "daily": "daily_cap",
            }[label]
            yield cap, int(match.group("num"))


def check_doc(root, rel, caps, repo_name):
    path = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as error:
        return [
            finding_tuple(
                rel,
                1,
                "cannot read doc (%s)" % (error.strerror or error),
                repo_name,
            )
        ]
    findings = []
    in_fence = False
    for number, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or _skip_line(line, rel):
            continue
        for cap, doc_value in _line_claims(line):
            real_value = caps.get(cap)
            if real_value is None or doc_value == real_value:
                continue
            findings.append(
                finding_tuple(
                    rel,
                    number,
                    _cap_message(cap, doc_value, real_value, rel),
                    repo_name,
                )
            )
    return findings


def _literal_number(node):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value, getattr(node, "lineno", 1)
    return None, None


def check_test_file(root, caps, repo_name):
    path = os.path.join(root, *TEST_FILE.split("/"))
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
    except (OSError, SyntaxError) as error:
        return [
            finding_tuple(
                TEST_FILE,
                1,
                "cannot parse test file (%s)" % error,
                repo_name,
            )
        ]
    findings = []

    def add(node, cap, doc_value):
        line = getattr(node, "lineno", 1)
        real_value = caps.get(cap)
        if real_value is None or doc_value == real_value:
            return
        findings.append(
            finding_tuple(
                TEST_FILE,
                line,
                _cap_message(cap, doc_value, real_value, TEST_FILE),
                repo_name,
            )
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "make_config":
            args = node.args.args
            defaults = node.args.defaults
            offset = len(args) - len(defaults)
            for index, default in enumerate(defaults):
                arg = args[offset + index]
                if arg.arg in CAP_KEYS:
                    value, _line = _literal_number(default)
                    if value is not None:
                        add(default, arg.arg, value)
        if isinstance(node, ast.Dict):
            found = []
            for key, value in zip(node.keys, node.values):
                if not isinstance(key, ast.Constant) or key.value not in CAP_KEYS:
                    continue
                number, line = _literal_number(value)
                if number is not None:
                    found.append((key.value, number, value))
            if len(found) >= 2:
                for cap, number, value in found:
                    add(value, cap, number)
    return findings


def check_source_file(root, caps, repo_name):
    path = os.path.join(root, *SOURCE_FILE.split("/"))
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        tree = ast.parse(text, filename=path)
    except (OSError, SyntaxError) as error:
        return [
            finding_tuple(
                SOURCE_FILE,
                1,
                "cannot parse source file (%s)" % error,
                repo_name,
            )
        ]
    findings = []

    def add(line, cap, doc_value):
        real_value = caps.get(cap)
        if real_value is None or doc_value == real_value:
            return
        findings.append(
            finding_tuple(
                SOURCE_FILE,
                line,
                _cap_message(cap, doc_value, real_value, SOURCE_FILE),
                repo_name,
            )
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name) or target.id not in SOURCE_DEFAULTS:
                continue
            value, line = _literal_number(node.value)
            if value is not None:
                add(line, SOURCE_DEFAULTS[target.id], value)
    for number, line in enumerate(text.splitlines(), 1):
        if "#" not in line:
            continue
        comment = line.split("#", 1)[1]
        if _skip_line(comment, SOURCE_FILE):
            continue
        for cap, doc_value in _line_claims(comment):
            add(number, cap, doc_value)
    return findings


def check_findings(root, repo_name="", require_config=True):
    """Return every P117 finding in one checkout as tuples for check_all.py.

    `require_config=None` means check only a checkout that carries a free owner
    run file. This lets check_all.py scan the other repositories without
    treating their missing free owner config as a finding.
    """
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    if require_config is None:
        require_config = _has_feature(root)
    if not require_config:
        return []
    caps = load_caps(root)
    findings = []
    seen_rel = set()
    for rel in DOC_FILES:
        if rel in seen_rel:
            continue
        seen_rel.add(rel)
        findings.extend(check_doc(root, rel, caps, repo_name))
    findings.extend(check_test_file(root, caps, repo_name))
    findings.extend(check_source_file(root, caps, repo_name))
    unique, seen = [], set()
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check free run cap numbers against config/free-owner-run.json (P117, K-196)."
    )
    parser.add_argument(
        "root", nargs="?", default=".", help="root of the repository to check"
    )
    parser.add_argument(
        "--repo-name", default="", help="output prefix, for example owner/name"
    )
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    try:
        findings = check_findings(root, args.repo_name)
    except CapsConfigError as error:
        print("Error: %s." % str(error).rstrip("."))
        return 1
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(
            "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
            "clean run. Read the log and fix scripts/check_caps_drift.py (%s)."
            % (RULE, type(error).__name__, error, CAUSE)
        )
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, int(line), rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
