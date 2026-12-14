"""Fails when a class in tests/ holds tests that the runner would not collect.

The runner collects a class only when it subclasses unittest.TestCase.
``DriftTest`` and ``P1Test`` are collected by that base alone: if one of them
lost it, its tests would vanish with no error and the suite would still pass.

A base class that comes from another file is trusted, because the guard cannot
see its parents. A base class in the same file, or no base at all, is followed
to the end.
"""

import ast
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def hidden_tests(folder=HERE):
    """Classes in the folder that hold tests and would not be collected."""
    hidden = []
    for name in sorted(os.listdir(folder)):
        if not (name.startswith("test_") and name.endswith(".py")):
            continue
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
        for node in classes.values():
            if _holds_tests(node) and _case_state(node, classes) is False:
                hidden.append(f"{name}: class {node.name} is not a unittest.TestCase")
    return hidden


def _holds_tests(node):
    return any(isinstance(item, ast.FunctionDef) and item.name.startswith("test") for item in node.body)


def _case_state(node, classes, seen=()):
    """True for a TestCase, False for a plain class, None for a base elsewhere."""
    if not node.bases:
        return False
    unknown = False
    for base in node.bases:
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
        if name.endswith("TestCase"):
            return True
        if name == "object":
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


class CollectableTest(unittest.TestCase):
    def test_every_test_class_is_collected(self):
        hidden = hidden_tests()
        self.assertEqual(hidden, [], "the runner would skip these:\n" + "\n".join(hidden))


if __name__ == "__main__":
    unittest.main()
