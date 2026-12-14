"""Fails when a class in tests/ holds tests that the runner would not collect.

The runner collects a class only when it subclasses unittest.TestCase.
``DriftTest`` and ``P1Test`` are collected by that base alone: if one of them
lost it, its tests would vanish with no error and the suite would still pass.
"""

import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def hidden_tests(folder=HERE):
    """Classes in the folder that hold tests and would not be collected."""
    trees = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            trees[name] = ast.parse(handle.read())
    # A base class can sit in a helper module such as contract_fixture.py, so
    # collect every class in the folder before resolving the bases.
    classes = {
        node.name: node
        for tree in trees.values()
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }
    hidden = []
    for name, tree in trees.items():
        if not name.startswith("test_"):
            continue
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and _holds_tests(node) and not _is_case(node, classes):
                hidden.append(f"{name}: class {node.name} is not a unittest.TestCase")
    return hidden


def _holds_tests(node):
    return any(isinstance(item, ast.FunctionDef) and item.name.startswith("test") for item in node.body)


def _is_case(node, classes, seen=()):
    """True when the class, or one of its bases in the folder, is a TestCase."""
    for base in node.bases:
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
        if name.endswith("TestCase"):
            return True
        if name in classes and name not in seen and _is_case(classes[name], classes, seen + (name,)):
            return True
    return False


class CollectableTest(unittest.TestCase):
    def test_every_test_class_is_collected(self):
        hidden = hidden_tests()
        self.assertEqual(hidden, [], "the runner would skip these:\n" + "\n".join(hidden))


if __name__ == "__main__":
    unittest.main()
