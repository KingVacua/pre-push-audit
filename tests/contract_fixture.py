"""A small contract in a temporary folder, shared by the contract tests.

`ContractCase` builds one contract, two templates and two checkouts:

    o/one     a normal repo with two file needs and one setting
    o/locked  a repo that protects data/**, so a tool must never write there
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

KEEPALIVE = "<!-- keepalive for {{repo}} -->\n"
DEPENDABOT = "version: 2\n# {{owner}}/{{name}}\n"

CONTRACT = {
    "schema_version": 1,
    "needs": {
        "keepalive": {
            "kind": "file",
            "path": ".github/keepalive.md",
            "template": "keepalive.md",
            "compare": True,
            "rule": "P18",
            "when": "weekly",
            "who": "bot",
            "why": "GitHub switches a schedule off.",
        },
        "dependabot": {
            "kind": "file",
            "path": ".github/dependabot.yml",
            "template": "dependabot.yml",
            "compare": False,
            "rule": None,
            "when": "weekly",
            "who": "bot",
        },
        "data-notes": {
            "kind": "file",
            "path": "data/notes.md",
            "template": "keepalive.md",
            "rule": None,
            "when": "weekly",
            "who": "bot",
        },
        "workflow-check": {
            "kind": "rule",
            "rule": "P9",
            "when": "on-change",
            "who": "owner",
            "why": "A workflow change must start a job.",
        },
        "alerts": {
            "kind": "setting",
            "when": "manual",
            "who": "owner",
            "why": "Turn on Dependabot alerts.",
        },
    },
    "repos": {
        "o/one": {"role": "app", "needs": ["keepalive", "dependabot", "workflow-check", "alerts"]},
        "o/locked": {
            "role": "data",
            "needs": ["keepalive", "data-notes"],
            "protected": ["data/**"],
        },
    },
}


class ContractCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.templates = os.path.join(self.tmp, "templates")
        os.makedirs(self.templates)
        self.write(os.path.join(self.templates, "keepalive.md"), KEEPALIVE)
        self.write(os.path.join(self.templates, "dependabot.yml"), DEPENDABOT)
        self.contract_path = os.path.join(self.tmp, "contract.json")
        self.save(json.loads(json.dumps(CONTRACT)))
        self.one = self.checkout("one")
        self.locked = self.checkout("locked")

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def save(self, data):
        with open(self.contract_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def checkout(self, name):
        root = os.path.join(self.tmp, "clones", name)
        os.makedirs(os.path.join(root, ".git"))
        return root

    def plan(self, root, repo_name=None, include_all=False):
        import contract

        return contract.plan(
            root, repo_name, contract=contract.load(self.contract_path), folder=self.templates,
            include_all=include_all,
        )

    def states(self, result):
        return {need["need"]: need["state"] for need in result["needs"]}
