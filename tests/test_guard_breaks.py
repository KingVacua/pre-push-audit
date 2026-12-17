"""Every guard and wired checker has a passing break test in the report."""

import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT = os.path.join(ROOT, "reports", "guard-breaks-2026-12-17.md")
TEST_REF = re.compile(r"tests/test_[A-Za-z0-9_]+\.py::[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)?")


def report_rows():
    with open(REPORT, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    rows = []
    for line in lines:
        text = line.strip()
        if not text.startswith("|"):
            continue
        cells = [cell.strip() for cell in text.strip("|").split("|")]
        if len(cells) == 5 and cells[4] in ("pass", "missing"):
            rows.append([cell.strip("`") for cell in cells])
    return rows


def imported_check_scripts():
    with open(os.path.join(ROOT, "scripts", "check_all.py"), encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    needed = {"check_workflows", "hardening_rules", "collect_rules", "knowledge_check"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("check_"):
                    needed.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.startswith("check_"):
                needed.add(node.module)
    return {"scripts/%s.py" % name for name in needed}


def nightly_scripts():
    with open(
        os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
        encoding="utf-8",
    ) as handle:
        text = handle.read()
    return set(re.findall(r"python3\s+(scripts/[A-Za-z0-9_]+\.py)", text))


def test_exists(qual):
    rel, name = qual.split("::", 1)
    path = os.path.join(ROOT, rel.replace("/", os.sep))
    if not os.path.isfile(path):
        return False, "missing file %s" % rel
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    parts = name.split(".")
    if len(parts) == 1:
        found = any(
            isinstance(node, ast.FunctionDef) and node.name == parts[0]
            for node in tree.body
        )
        return found, "missing test %s::%s" % (rel, name)
    cls_name, method_name = parts
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            found = any(
                isinstance(item, ast.FunctionDef) and item.name == method_name
                for item in node.body
            )
            return found, "missing test %s::%s" % (rel, name)
    return False, "missing test %s::%s" % (rel, name)


class GuardBreaksTest(unittest.TestCase):
    def setUp(self):
        self.rows = report_rows()
        self.by_guard = {row[0]: row for row in self.rows}

    def test_report_has_one_row_per_numbered_rule_and_no_missing(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        rules = set(re.findall(r"^\| (P\d+) \|", readme, re.M))
        reported = {guard for guard in self.by_guard if guard.startswith("P")}
        self.assertEqual(rules, reported)
        self.assertTrue(self.rows)
        for row in self.rows:
            self.assertEqual(
                row[4],
                "pass",
                "%s is not proved by a passing break test: %s" % (row[0], row),
            )

    def test_every_wired_checker_has_a_report_row(self):
        checker_text = " ".join(row[1] for row in self.rows)
        expected = imported_check_scripts() | nightly_scripts()
        self.assertTrue(expected)
        for script in sorted(expected):
            self.assertIn(
                script,
                checker_text,
                "script %s is wired into the checkers but has no guard break row" % script,
            )

    def test_every_named_break_test_exists(self):
        for row in self.rows:
            refs = TEST_REF.findall(row[2])
            self.assertTrue(
                refs,
                "%s has no break test reference in %s" % (row[0], row[2]),
            )
            for ref in refs:
                found, reason = test_exists(ref)
                self.assertTrue(found, "%s: %s" % (row[0], reason))


if __name__ == "__main__":
    unittest.main()
