#!/usr/bin/env python3
"""Reject hand-written or stale payment links (P125, K-213).

K-213: the PayPal and Cash App links must live in one `PAYMENT_LINKS` constant
in `scripts/customers_watch.py`. A later change could copy either link into a
script, template or report text, or bring back the dead old PayPal address,
and every test would still pass until a customer saw the wrong payment link.

This guard reads the checkout when `scripts/customers_watch.py` exists. It
fails when:
- `scripts/customers_watch.py` does not define one top-level
  `PAYMENT_LINKS` string constant with the exact PayPal and Cash App links;
- a production file writes a PayPal or Cash App link by hand instead of using
  `PAYMENT_LINKS`;
- the dead old PayPal address appears anywhere in the checkout;
- the PayPal handle appears in template or report text outside that constant.

Tests and generated customer report files under `customers/*/reports/` may
show the live links they assert or deliver; the dead old address check still
runs on them. The guard names the exact expected links itself, so its own file
is allow-listed with a one-line reason.

A repository without `scripts/customers_watch.py` is skipped.

Usage:
    python3 scripts/check_payment_link_guard.py <repo-root> [--repo-name owner/name]

Output: one line per finding, `repo/path.py:line: P125 what is wrong and how to
fix it (K-213).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys

RULE = "P125"
CAUSE = "K-213"
TARGET = "scripts/customers_watch.py"
SELF = "scripts/check_payment_link_guard.py"
CONSTANT = "PAYMENT_LINKS"
PAYPAL_URL = "https://paypal.me/VacuaInterval/19.77USD"
CASHAPP_URL = "https://cash.app/$JermontPowell6/19.77"
EXPECTED_PAYMENT_LINKS = "PayPal: %s\nCash App: %s" % (PAYPAL_URL, CASHAPP_URL)
PAYPAL_HANDLE = "VacuaInterval"
# Build the dead address from parts so this rule file does not carry it.
OLD_PAYPAL_ADDRESS = "paypal.me/" + "Jermont" + "powell"
OLD_PAYPAL_RE = re.compile(re.escape(OLD_PAYPAL_ADDRESS), re.IGNORECASE)
PAYPAL_LINK_RE = re.compile(r"(?i)\bpaypal\.me/[A-Za-z0-9_.-]+")
CASHAPP_LINK_RE = re.compile(r"(?i)\bcash\.app/\$?[A-Za-z0-9_.-]+")
HANDLE_RE = re.compile(r"\b%s\b" % re.escape(PAYPAL_HANDLE))

SKIP_PARTS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "clones",
    "build",
    "dist",
    "coverage",
    "htmlcov",
}

# Exact allow list with a one-line reason beside each entry.
ALLOWED_FILES = {
    SELF: "the rule script names the exact expected links and the dead address pieces",
}


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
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
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_payment_link_guard.py (%s)."
        % (RULE, type(error).__name__, error, CAUSE)
    )


def _iter_files(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_PARTS)
        for name in sorted(files):
            path = os.path.join(base, name)
            if os.path.islink(path):
                continue
            rel = os.path.relpath(path, root)
            yield rel.replace(os.sep, "/"), path


def _read_text(path):
    with open(path, "rb") as handle:
        data = handle.read()
    if b"\x00" in data:
        return ""
    return data.decode("utf-8", "replace")


def _is_test_path(rel):
    parts = rel.replace(os.sep, "/").split("/")
    name = parts[-1]
    return parts[0] == "tests" or name.startswith("test_") or name.endswith("_test.py")


def _is_generated_customer_report(rel):
    parts = rel.replace(os.sep, "/").split("/")
    return len(parts) >= 4 and parts[0] == "customers" and parts[2] == "reports"


def _constant_findings(rel, text):
    """Return (allowed_line_numbers, [(line, message)])."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return set(), [
            (
                getattr(error, "lineno", 1) or 1,
                "cannot parse scripts/customers_watch.py; fix the syntax error",
            )
        ]
    matches = []
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        if any(
            isinstance(target, ast.Name) and target.id == CONSTANT
            for target in targets
        ):
            matches.append(node)
    allowed = set()
    for node in matches:
        start = getattr(node, "lineno", 1) or 1
        end = getattr(node, "end_lineno", start) or start
        allowed.update(range(start, end + 1))
    if not matches:
        return allowed, [
            (
                1,
                "does not define one top-level PAYMENT_LINKS constant with both payment links; keep it in scripts/customers_watch.py",
            )
        ]
    found = []
    for node in matches[1:]:
        found.append(
            (
                getattr(node, "lineno", 1) or 1,
                "defines PAYMENT_LINKS more than once; keep one PAYMENT_LINKS constant in scripts/customers_watch.py",
            )
        )
    value = getattr(matches[0], "value", None)
    if (
        not isinstance(value, ast.Constant)
        or not isinstance(value.value, str)
        or value.value != EXPECTED_PAYMENT_LINKS
    ):
        found.append(
            (
                getattr(matches[0], "lineno", 1) or 1,
                "PAYMENT_LINKS does not hold the exact PayPal and Cash App links; restore the one constant in scripts/customers_watch.py",
            )
        )
    unique = {(int(line), message): (int(line), message) for line, message in found}
    return allowed, sorted(unique.values())


def scan_text(rel, text, allowed_lines=None):
    clean = rel.replace(os.sep, "/")
    allowed_lines = set(allowed_lines or ())
    skip_links = (
        clean in ALLOWED_FILES
        or _is_test_path(clean)
        or _is_generated_customer_report(clean)
    )
    lines = text.splitlines()
    found = []

    def add(line, message):
        found.append((int(line), message))

    for number, line in enumerate(lines, 1):
        if OLD_PAYPAL_RE.search(line):
            add(
                number,
                "uses the dead old PayPal address; use PAYMENT_LINKS from scripts/customers_watch.py instead",
            )
            continue
        if skip_links or number in allowed_lines:
            continue
        wrote_link = False
        if PAYPAL_LINK_RE.search(line):
            add(
                number,
                "writes the PayPal link by hand; import PAYMENT_LINKS from scripts/customers_watch.py instead",
            )
            wrote_link = True
        if CASHAPP_LINK_RE.search(line):
            add(
                number,
                "writes the Cash App link by hand; import PAYMENT_LINKS from scripts/customers_watch.py instead",
            )
            wrote_link = True
        if wrote_link:
            continue
        previous = lines[number - 2] if number > 1 else ""
        if HANDLE_RE.search(line) and (
            "paypal" in line.lower() or "paypal" in previous.lower()
        ):
            add(
                number,
                "hardcodes the PayPal handle in template or report text; use PAYMENT_LINKS from scripts/customers_watch.py instead",
            )
    unique = {(int(line), message): (int(line), message) for line, message in found}
    return sorted(unique.values())


def check_findings(root, repo_name=""):
    target = os.path.join(root, *TARGET.split("/"))
    if not os.path.isfile(target):
        return []
    findings = []
    for rel, path in _iter_files(root):
        text = _read_text(path)
        allowed_lines = set()
        if rel == SELF:
            pass
        elif rel == TARGET:
            allowed_lines, constant_findings = _constant_findings(rel, text)
            for line, message in constant_findings:
                findings.append(finding_tuple(rel, line, message, repo_name))
        for line, message in scan_text(rel, text, allowed_lines):
            findings.append(finding_tuple(rel, line, message, repo_name))
    seen = set()
    unique = []
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return a list of finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Reject hand-written or stale payment links (P125, K-213)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print("Error: repository path is not a directory", file=sys.stderr)
        return 2
    try:
        findings = check_findings(root, args.repo_name)
    except Exception as error:  # noqa: BLE001 - fail loud, not clean
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
