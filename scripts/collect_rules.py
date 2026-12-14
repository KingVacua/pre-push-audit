#!/usr/bin/env python3
"""Rule P20: a test class or a test function must be one the runner collects.

The runner collects a class only when its name starts with `Test` (pytest) or
when it subclasses `unittest.TestCase` (pytest and unittest). A class that holds
`test*` methods and has neither runs nowhere, prints no error and leaves the
suite green. This rule reads the test files of a checkout and reports each such
class, with its file and line, so a repository needs no copy of the guard.

A base class imported from another file is trusted: this file cannot see its
parents, so it stays quiet instead of guessing.

Every rule here has a test in `tests/test_collect_rules.py`. `scripts/check_all.py`
runs it with rules P1 to P19, so the nightly check and the Monday audit cover it.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import ast
import os

# Folders that hold no test the runner reads: installed packages, caches,
# build output and the checker's own clones of other repositories.
SKIP_DIRS = {
    '.git',
    '.mypy_cache',
    '.pytest_cache',
    '.ruff_cache',
    '.tox',
    '.venv',
    '__pycache__',
    'build',
    'clones',
    'dist',
    'env',
    'node_modules',
    'site-packages',
    'venv',
}


def is_test_module(name):
    """True for a file the runner reads as a test module."""
    return name.endswith('.py') and (name.startswith('test_') or name.endswith(('_test.py', '_tests.py')))


def test_files(root):
    """Every file the runner may read for tests, as paths relative to the root."""
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        parts = os.path.relpath(base, root).replace(os.sep, '/').split('/')
        in_test_folder = any(part in ('test', 'tests') for part in parts if part not in ('.', ''))
        for name in sorted(files):
            if not name.endswith('.py'):
                continue
            if not (is_test_module(name) or in_test_folder):
                continue
            out.append(os.path.relpath(os.path.join(base, name), root).replace(os.sep, '/'))
    return out


def _test_methods(node):
    return [
        item
        for item in node.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith('test')
    ]


def _has_init(node):
    return any(isinstance(item, ast.FunctionDef) and item.name == '__init__' for item in node.body)


def _case_state(node, classes, seen=()):
    """True for a TestCase, False for a plain class, None for a base from elsewhere."""
    if not node.bases:
        return False
    unknown = False
    for base in node.bases:
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, 'id', '')
        if name.endswith('TestCase'):
            return True
        if name == 'object':
            continue
        if name in classes and name not in seen:
            state = _case_state(classes[name], classes, seen + (name,))
            if state is True:
                return True
            if state is None:
                unknown = True
        else:
            unknown = True
    return None if unknown else False


def hidden_tests(root):
    """(path, line, what, why) for every test the runner would skip."""
    out = []
    for rel in test_files(root):
        with open(os.path.join(root, rel), encoding='utf-8') as handle:
            text = handle.read()
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue  # the suite fails loudly on a file that does not parse
        if not is_test_module(os.path.basename(rel)):
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test'):
                    out.append(
                        (
                            rel,
                            node.lineno,
                            f'the function {node.name}()',
                            'The runner reads only files named `test_*.py` or `*_test.py`, so it never '
                            'imports this one. Move the test to a `test_*.py` file, or rename this file.',
                        )
                    )
        classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
        for node in classes.values():
            methods = _test_methods(node)
            if not methods:
                continue
            state = _case_state(node, classes)
            if state is True or state is None:
                continue
            if node.name.startswith('Test'):
                if not _has_init(node):
                    continue  # pytest collects it by name
                out.append(
                    (
                        rel,
                        node.lineno,
                        f'the class {node.name}',
                        'The class starts with `Test` but defines `__init__`, so pytest skips it and it '
                        'is no unittest.TestCase. Remove `__init__`, or add `unittest.TestCase` as a base.',
                    )
                )
                continue
            out.append(
                (
                    rel,
                    node.lineno,
                    f'the class {node.name}',
                    f'The class holds {len(methods)} test method(s), but its name does not start with '
                    '`Test` and it is no unittest.TestCase, so the runner collects none of them. Rename '
                    'it to `Test<name>`, or add `unittest.TestCase` as a base.',
                )
            )
    return out


def check_p20(root, repo_name):
    """Every test class or function the runner would skip."""
    out = []
    for rel, line, what, why in hidden_tests(root):
        label = f'{repo_name}/{rel}' if repo_name else rel
        out.append((label, int(line), 'P20', f'{what} holds tests the runner never runs. {why}'))
    return out


def check_repo(root, repo_name):
    """Every P20 finding in one repo checkout."""
    return check_p20(root, repo_name)


if __name__ == '__main__':
    import argparse
    import sys

    parser = argparse.ArgumentParser(description='Report a test the runner would skip.')
    parser.add_argument('repo', help='path to a repository checkout')
    parser.add_argument('--repo-name', default='', help='output prefix, for example owner/name')
    args = parser.parse_args()
    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print(f'not a directory: {root}', file=sys.stderr)
        raise SystemExit(2)
    name = args.repo_name or os.path.basename(os.path.normpath(root))
    findings = check_p20(root, name)
    for label, line, rule, message in findings:
        print(f'{label}:{line}: {rule} {message}')
    print(f'{len(findings)} findings')
    raise SystemExit(1 if findings else 0)
