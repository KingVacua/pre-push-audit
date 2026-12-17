#!/usr/bin/env python3
"""Rule P28: no test in `tests/` reads the live `customers/` folder (K-20).

The customer scripts read a `customers/` folder. Tests must build a temporary
folder with a copy of `customers/EXAMPLE-owner-repo` or a small fixture. A test
that reads the repository's live `customers/` folder breaks as soon as a real
customer folder lands, and it can read real customer data.

This rule reads every Python file under `tests/` and fails when a test:

- builds a path to the repository's `customers/` folder, for example
  `os.path.join(ROOT, "customers")` or `Path(ROOT) / "customers"`;
- names a real customer folder under `customers/`, for example
  `customers/KingVacua-pre-push-audit`;
- calls `load_customers()`, `add_customer()`, `ecosystem_report.build_report()`
  or a customer CLI without a temporary customers folder;
- calls `ecosystem_report.main()` without `--customers-dir`.

A path to `customers/EXAMPLE-owner-repo` is allowed: the prevention rule says
to copy the example into a temporary folder. A path under a temporary folder
(for example `os.path.join(self.tmp, "customers")`) is allowed too.

Every finding names K-20 and the prevention rule: use a temp folder or fixture,
and keep `EXAMPLE-` out of customer counts, status output and strict overdue
checks.

Usage:
    python3 scripts/check_test_customers.py <repo-root> [--repo-name owner/name]

Exit 1 when a test reads the live folder or the check itself fails, 0 when
clean. Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import os
import sys
import traceback

RULE = "P28"
ANCHOR = "<repo>"
TMP = "<tmp>"
UNKNOWN = "<unknown>"
ABS = "<abs>"

DEFAULT_ANCHOR_NAMES = {"ROOT", "REPO_ROOT", "PROJECT_ROOT", "HERE"}
SKIP_DIRS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "env",
    "node_modules",
    "venv",
}

MESSAGE = (
    "K-20: this test reads the live customers/ folder. Use a temp folder or "
    "fixture, and keep EXAMPLE- out of customer counts, status output and "
    "strict overdue checks."
)


def _call_name(node):
    """Return a dotted call name, for example `os.path.join` or `eco.main`."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return (base + "." if base else "") + node.attr
    return ""


def _attr_key(node):
    """Return a dotted key for a name or attribute target."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _attr_key(node.value)
        return (base + "." if base else "") + node.attr
    return ""


def _target_keys(target):
    if isinstance(target, (ast.Name, ast.Attribute)):
        key = _attr_key(target)
        return [key] if key else []
    if isinstance(target, (ast.Tuple, ast.List)):
        keys = []
        for item in target.elts:
            keys.extend(_target_keys(item))
        return keys
    return []


def _split_string(value):
    parts = []
    if value.startswith(("/", "\\")):
        parts.append(ABS)
    for chunk in value.replace("\\", "/").split("/"):
        if chunk:
            parts.append(chunk)
    return parts


def _flatten(parts):
    out = []
    for part in parts:
        if isinstance(part, str) and part not in (ANCHOR, TMP, UNKNOWN, ABS):
            out.extend(_split_string(part))
        else:
            out.append(part)
    return out


def _normalize(parts):
    out = []
    for part in _flatten(parts):
        if part == ".":
            continue
        if part == "..":
            if out and out[-1] == TMP:
                continue
            if out and out[-1] == ANCHOR:
                out.pop()
                continue
            if out and isinstance(out[-1], str) and out[-1] not in (ABS, ".."):
                out.pop()
                continue
            if out and out[-1] == ABS:
                continue
            out.append("..")
            continue
        out.append(part)
    return out


def _is_path_parts(parts):
    return any(
        part in (ANCHOR, TMP, ABS) or (isinstance(part, str) and part != UNKNOWN)
        for part in parts
    )


def is_live_customers(parts):
    """True when a path expression points at the live customers/ folder."""
    parts = _normalize(parts)
    index = None
    for position, part in enumerate(parts):
        if isinstance(part, str) and part.lower() == "customers":
            index = position
            break
    if index is None:
        return False
    root = parts[:index]
    if any(part == TMP for part in root):
        return False
    root_is_live = (
        not root
        or any(part == ANCHOR for part in root)
        or any(part == ABS for part in root)
        or any(part == ".." for part in root)
    )
    if not root_is_live:
        return False
    after = parts[index + 1:]
    if after and isinstance(after[0], str) and after[0].startswith("EXAMPLE-"):
        return False
    return True


def _string_parts(value):
    return [part for part in value.replace("\\", "/").split("/") if part]


def _string_mentions_customers(value):
    return any(part.lower() == "customers" for part in _string_parts(value))


def _string_is_example(value):
    parts = _normalize(_split_string(value))
    for position, part in enumerate(parts):
        if isinstance(part, str) and part.lower() == "customers":
            return (
                position + 1 < len(parts)
                and isinstance(parts[position + 1], str)
                and parts[position + 1].startswith("EXAMPLE-")
            )
    return False


def _contains_file(node):
    return any(
        isinstance(item, ast.Name) and item.id == "__file__"
        for item in ast.walk(node)
    )


def _contains_temp(node):
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and (
            "tmp" in item.id.lower() or "temp" in item.id.lower()
        ):
            return True
        if isinstance(item, ast.Attribute) and (
            "tmp" in item.attr.lower() or "temp" in item.attr.lower()
        ):
            return True
        if isinstance(item, ast.Call):
            name = _call_name(item.func)
            if "mkdtemp" in name or "TemporaryDirectory" in name or "NamedTemporaryFile" in name:
                return True
    return False


def _references_any(node, names):
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and item.id in names:
            return True
        if isinstance(item, ast.Attribute) and _attr_key(item) in names:
            return True
    return False


class Scanner:
    def __init__(self, text, rel):
        self.text = text
        self.rel = rel
        self.tree = ast.parse(text)
        self.parents = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self.anchor_names = set(DEFAULT_ANCHOR_NAMES)
        self.temp_names = set()
        self.eco_aliases = {"ecosystem_report"}
        self._collect_names()
        self.findings = []
        self.handled = set()
        self.env_stack = [{}]

    def _collect_names(self):
        assignments = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "ecosystem_report":
                        self.eco_aliases.add(alias.asname or alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module == "ecosystem_report":
                for alias in node.names:
                    self.eco_aliases.add(alias.asname or alias.name)
            if isinstance(node, ast.Assign):
                assignments.append((node.targets, node.value))
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                assignments.append(([node.target], node.value))
        changed = True
        while changed:
            changed = False
            for targets, value in assignments:
                keys = []
                for target in targets:
                    keys.extend(_target_keys(target))
                if not keys:
                    continue
                if _contains_file(value) or _references_any(value, self.anchor_names):
                    for key in keys:
                        if key not in self.anchor_names:
                            self.anchor_names.add(key)
                            changed = True
                if _contains_temp(value) or _references_any(value, self.temp_names):
                    for key in keys:
                        if key not in self.temp_names:
                            self.temp_names.add(key)
                            changed = True

    def _lookup(self, name):
        for env in reversed(self.env_stack):
            if name in env:
                return env[name]
        if name == "__file__" or name in self.anchor_names:
            return [ANCHOR]
        if name in self.temp_names or "tmp" in name.lower() or "temp" in name.lower():
            return [TMP]
        return [UNKNOWN]

    def eval_path(self, node):
        if isinstance(node, ast.Name):
            return self._lookup(node.id)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return _split_string(node.value)
            return [UNKNOWN]
        if isinstance(node, ast.JoinedStr):
            parts = []
            for value in node.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    parts.extend(_split_string(value.value))
                elif isinstance(value, ast.FormattedValue):
                    parts.extend(self.eval_path(value.value))
                else:
                    parts.append(UNKNOWN)
            return _normalize(parts)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Div, ast.Add)):
                left = self.eval_path(node.left)
                right = self.eval_path(node.right)
                if left == [UNKNOWN] and right == [UNKNOWN]:
                    return [UNKNOWN]
                return _normalize(left + right)
            return [UNKNOWN]
        if isinstance(node, ast.Attribute):
            key = _attr_key(node)
            for env in reversed(self.env_stack):
                if key in env:
                    return env[key]
            attr = node.attr
            if (
                attr in ("tmp", "temp", "tmpdir", "tempdir", "tmp_path")
                or "tmp" in attr.lower()
                or "temp" in attr.lower()
            ):
                return [TMP]
            if attr in ("parent", "parents", "name"):
                return self.eval_path(node.value)
            if attr in ("resolve", "absolute", "expanduser"):
                return self.eval_path(node.value)
            base = self.eval_path(node.value)
            if base and base[0] == TMP:
                return [TMP]
            return [UNKNOWN]
        if isinstance(node, ast.Subscript):
            base = self.eval_path(node.value)
            if base and base[0] in (ANCHOR, TMP):
                return base
            return [UNKNOWN]
        if isinstance(node, ast.Call):
            name = _call_name(node.func)
            if name in (
                "os.path.join",
                "posixpath.join",
                "ntpath.join",
                "pathlib.Path",
                "Path",
                "PurePath",
                "PurePosixPath",
                "PureWindowsPath",
            ):
                parts = []
                for arg in node.args:
                    parts.extend(self.eval_path(arg))
                return _normalize(parts)
            if name in (
                "os.path.abspath",
                "os.path.realpath",
                "os.path.normpath",
                "os.path.expanduser",
                "os.fspath",
                "str",
                "builtins.str",
            ):
                return self.eval_path(node.args[0]) if node.args else [UNKNOWN]
            if name in ("os.path.dirname", "posixpath.dirname", "ntpath.dirname"):
                parts = self.eval_path(node.args[0]) if node.args else [UNKNOWN]
                if parts and parts[-1] not in (ANCHOR, TMP):
                    return parts[:-1]
                return parts
            if name in ("os.path.basename", "posixpath.basename", "ntpath.basename"):
                return [UNKNOWN]
            if name in (
                "tempfile.mkdtemp",
                "tempfile.TemporaryDirectory",
                "tempfile.NamedTemporaryFile",
                "tempfile.mkstemp",
            ):
                return [TMP]
            if name in ("os.getcwd", "pathlib.Path.cwd", "Path.cwd"):
                return [ANCHOR]
            if isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr in ("resolve", "absolute", "expanduser"):
                    return self.eval_path(node.func.value)
                if attr == "joinpath":
                    parts = self.eval_path(node.func.value)
                    for arg in node.args:
                        parts.extend(self.eval_path(arg))
                    return _normalize(parts)
                if attr == "cwd":
                    return [ANCHOR]
            return [UNKNOWN]
        return [UNKNOWN]

    def _snippet(self, node):
        try:
            text = ast.get_source_segment(self.text, node) or ""
        except Exception:  # noqa: BLE001 - a snippet is only a hint
            text = ""
        text = " ".join(text.split())
        if len(text) > 80:
            text = text[:77] + "..."
        return text

    def _add(self, node, message):
        self.findings.append((getattr(node, "lineno", 1), message))

    def _check_path_node(self, node):
        parts = self.eval_path(node)
        if is_live_customers(parts):
            snippet = self._snippet(node)
            suffix = " via `%s`" % snippet if snippet else ""
            self._add(
                node,
                "K-20: this test reads the live customers/ folder%s. Use a temp "
                "folder or fixture, and keep EXAMPLE- out of customer counts, "
                "status output and strict overdue checks." % suffix,
            )
        if _is_path_parts(parts):
            for child in ast.walk(node):
                self.handled.add(id(child))

    def visit_block(self, body):
        for statement in body:
            self.visit_stmt(statement)

    def visit_stmt(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.env_stack.append({})
            for decorator in node.decorator_list:
                self.visit_expr(decorator)
            for default in list(node.args.defaults) + list(node.args.kw_defaults):
                if default is not None:
                    self.visit_expr(default)
            self.visit_block(node.body)
            self.env_stack.pop()
            return
        if isinstance(node, ast.ClassDef):
            self.env_stack.append({})
            for base in node.bases:
                self.visit_expr(base)
            for keyword in node.keywords:
                self.visit_expr(keyword.value)
            for decorator in node.decorator_list:
                self.visit_expr(decorator)
            self.visit_block(node.body)
            self.env_stack.pop()
            return
        if isinstance(node, ast.Assign):
            parts = self.eval_path(node.value)
            for target in node.targets:
                for key in _target_keys(target):
                    self.env_stack[-1][key] = parts
            self.visit_expr(node.value)
            for target in node.targets:
                self.visit_expr(target)
            return
        if isinstance(node, ast.AnnAssign):
            if node.value is not None:
                parts = self.eval_path(node.value)
                for key in _target_keys(node.target):
                    self.env_stack[-1][key] = parts
                self.visit_expr(node.value)
            self.visit_expr(node.target)
            return
        if isinstance(node, ast.AugAssign):
            self.visit_expr(node.value)
            self.visit_expr(node.target)
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self.visit_expr(node.iter)
            self.visit_expr(node.target)
            self.visit_block(node.body)
            self.visit_block(node.orelse)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self.visit_expr(item.context_expr)
                if item.optional_vars is not None:
                    self.visit_expr(item.optional_vars)
            self.visit_block(node.body)
            return
        if isinstance(node, (ast.If, ast.While)):
            self.visit_expr(node.test)
            self.visit_block(node.body)
            self.visit_block(node.orelse)
            return
        if isinstance(node, ast.Try):
            self.visit_block(node.body)
            for handler in node.handlers:
                if handler.type is not None:
                    self.visit_expr(handler.type)
                self.visit_block(handler.body)
            self.visit_block(node.orelse)
            self.visit_block(node.finalbody)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.stmt):
                self.visit_stmt(child)
            elif isinstance(child, ast.expr):
                self.visit_expr(child)

    def visit_expr(self, node):
        if node is None:
            return
        if isinstance(node, (ast.Call, ast.BinOp, ast.JoinedStr, ast.Attribute, ast.Subscript)):
            self._check_path_node(node)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.visit_expr(child)
            elif isinstance(child, ast.keyword):
                self.visit_expr(child.value)
            elif isinstance(child, ast.comprehension):
                self.visit_expr(child.iter)
                for condition in child.ifs:
                    self.visit_expr(condition)

    def _enclosing_function(self, node):
        current = self.parents.get(node)
        while current is not None:
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return current
            current = self.parents.get(current)
        return None

    def _name_assignment(self, name, call_node):
        function = self._enclosing_function(call_node)
        if function is None:
            return None
        for item in ast.walk(function):
            if isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name) and target.id == name:
                        return item.value
            elif isinstance(item, ast.AnnAssign) and item.value is not None:
                if isinstance(item.target, ast.Name) and item.target.id == name:
                    return item.value
        return None

    def _expr_has_flag(self, node, call_node, flag):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value == flag
        if isinstance(node, (ast.List, ast.Tuple)):
            found = False
            for item in node.elts:
                result = self._expr_has_flag(item, call_node, flag)
                if result is True:
                    found = True
                elif result is None:
                    return None
            return found
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._expr_has_flag(node.left, call_node, flag)
            right = self._expr_has_flag(node.right, call_node, flag)
            if left is True or right is True:
                return True
            if left is False and right is False:
                return False
            return None
        if isinstance(node, ast.Name):
            assigned = self._name_assignment(node.id, call_node)
            if assigned is not None:
                return self._expr_has_flag(assigned, call_node, flag)
            return None
        return None

    def _call_has_flag(self, call, flag):
        if any(keyword.arg == "customers_dir" for keyword in call.keywords):
            return True
        results = [self._expr_has_flag(arg, call, flag) for arg in call.args]
        if any(result is True for result in results):
            return True
        if results and all(result is False for result in results):
            return False
        return None

    def _is_eco_call(self, call, attr):
        if not isinstance(call.func, ast.Attribute):
            return False
        if call.func.attr != attr:
            return False
        return isinstance(call.func.value, ast.Name) and call.func.value.id in self.eco_aliases

    def check_constants(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in self.handled:
                continue
            value = node.value
            if not _string_mentions_customers(value) or _string_is_example(value):
                continue
            parent = self.parents.get(node)
            if isinstance(parent, ast.Subscript) and parent.slice is node:
                continue
            if value in ("customers", "./customers", "customers/", "customers\\"):
                if isinstance(parent, ast.Call) and node in parent.args:
                    self._add(node, MESSAGE)
                elif isinstance(parent, ast.keyword) and parent.arg in (
                    "customers_dir",
                    "customers-dir",
                ):
                    self._add(node, MESSAGE)
                elif isinstance(parent, (ast.List, ast.Tuple)):
                    grand = self.parents.get(parent)
                    if isinstance(grand, ast.Call) and parent in grand.args:
                        self._add(node, MESSAGE)
                    elif isinstance(grand, ast.BinOp) and isinstance(grand.op, ast.Add):
                        great = self.parents.get(grand)
                        if isinstance(great, ast.Call) and grand in great.args:
                            self._add(node, MESSAGE)
                elif isinstance(parent, ast.Assign):
                    for target in parent.targets:
                        key = _attr_key(target).lower()
                        if "customers" in key or "dir" in key or "path" in key:
                            self._add(node, MESSAGE)
                            break
                continue
            if "/" in value or "\\" in value:
                self._add(node, MESSAGE)

    def check_calls(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node.func)
            if name == "load_customers" or name.endswith(".load_customers"):
                if not node.args and not any(
                    keyword.arg == "customers_dir" for keyword in node.keywords
                ):
                    self._add(
                        node,
                        "K-20: this test calls load_customers() without a temp "
                        "customers folder, so it reads the live customers/ folder. "
                        "Use a temp folder or fixture, and keep EXAMPLE- out of "
                        "customer counts, status output and strict overdue checks.",
                    )
                elif node.args:
                    parts = self.eval_path(node.args[0])
                    if is_live_customers(parts):
                        self._add(node, MESSAGE)
            if self._is_eco_call(node, "build_report"):
                has_customers = any(
                    keyword.arg == "customers_dir" for keyword in node.keywords
                ) or len(node.args) >= 4
                if not has_customers:
                    self._add(
                        node,
                        "K-20: this test calls ecosystem_report.build_report() "
                        "without customers_dir, so it reads the live customers/ "
                        "folder. Use a temp folder or fixture, and keep EXAMPLE- "
                        "out of customer counts, status output and strict overdue "
                        "checks.",
                    )
            if self._is_eco_call(node, "main"):
                if self._call_has_flag(node, "--customers-dir") is False:
                    self._add(
                        node,
                        "K-20: this test calls ecosystem_report.main() without "
                        "--customers-dir, so it reads the live customers/ folder. "
                        "Use a temp folder or fixture, and keep EXAMPLE- out of "
                        "customer counts, status output and strict overdue checks.",
                    )
            if name in (
                "customer_status.main",
                "customer_dispatch.main",
                "add_customer_from_request.main",
                "onboarding.main",
            ):
                if self._call_has_flag(node, "--customers-dir") is False:
                    self._add(
                        node,
                        "K-20: this test calls %s without --customers-dir, so it "
                        "reads the live customers/ folder. Use a temp folder or "
                        "fixture, and keep EXAMPLE- out of customer counts, status "
                        "output and strict overdue checks." % name,
                    )
            if name == "add_customer" or name.endswith(".add_customer"):
                has_customers = any(
                    keyword.arg == "customers_dir" for keyword in node.keywords
                ) or bool(node.args)
                if not has_customers:
                    self._add(
                        node,
                        "K-20: this test calls add_customer() without a temp "
                        "customers folder, so it reads the live customers/ folder. "
                        "Use a temp folder or fixture, and keep EXAMPLE- out of "
                        "customer counts, status output and strict overdue checks.",
                    )

    def scan(self):
        self.visit_block(self.tree.body)
        self.check_constants()
        self.check_calls()
        unique = []
        seen = set()
        for line, message in sorted(self.findings):
            key = (line, message)
            if key in seen:
                continue
            seen.add(key)
            unique.append((line, message))
        return unique


def test_files(root):
    """Every Python file under tests/, as paths relative to the repo root."""
    base = os.path.join(root, "tests")
    if not os.path.isdir(base):
        return []
    out = []
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(folder, name)
            out.append(os.path.relpath(path, root).replace(os.sep, "/"))
    return out


def check_repo(root, repo_name=""):
    """Return 4-tuple findings for one checkout, for scripts/check_all.py."""
    findings = []
    for rel in test_files(root):
        path = os.path.join(root, rel)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            label = "%s/%s" % (repo_name, rel) if repo_name else rel
            findings.append(
                (
                    label,
                    1,
                    RULE,
                    "K-20: cannot read this test file (%s), so the live customers/ "
                    "guard cannot check it." % (error.strerror or error),
                )
            )
            continue
        try:
            scanner = Scanner(text, rel)
        except SyntaxError:
            continue  # the test suite fails loudly on a file that does not parse
        label = "%s/%s" % (repo_name, rel) if repo_name else rel
        for line, message in scanner.scan():
            findings.append((label, int(line), RULE, message))
    findings.sort(key=lambda finding: (finding[0], finding[1], finding[3]))
    return findings


def check(root, repo_name=""):
    """Return finding lines in the format the checker uses."""
    return [
        "%s:%d: %s %s" % (label, line, rule, message)
        for label, line, rule, message in check_repo(root, repo_name)
    ]


def failed(error):
    return (
        "checker:1: P28 the check itself failed (%s: %s). A run that fails is not "
        "a clean run. Read the log and fix scripts/check_test_customers.py."
        % (type(error).__name__, error)
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Fail when a test reads the live customers/ folder (K-20)."
    )
    parser.add_argument("root", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    args = parser.parse_args(argv)
    try:
        findings = check(args.root, args.repo_name)
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        findings = [failed(error)]
    for finding_line in findings:
        print(finding_line)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
