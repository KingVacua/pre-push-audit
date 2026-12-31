#!/usr/bin/env python3
"""Unit tests for scripts/repo_list.py: the list the checker works from."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import repo_list  # noqa: E402

ROOT = os.path.join(HERE, "..")
SHIPPED = os.path.join(ROOT, "contract", "contract.json")


def answer(names):
    """A fake urlopen that returns these repositories as GitHub would."""

    def opener(request, timeout=30):
        body = json.dumps(
            [{"full_name": name, "fork": False, "archived": False} for name in names]
        ).encode()
        return contextlib.closing(io.BytesIO(body))

    return opener


def broken(_request, timeout=30):
    raise OSError("no route to host")


class ListTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "contract.json")

    def write(self, repos, excluded=None):
        data = {"schema_version": 1, "repos": repos}
        if excluded is not None:
            data["excluded"] = excluded
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def run_list(self, opener):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = repo_list.main(["--contract", self.path], opener=opener)
        return code, out.getvalue().split(), err.getvalue()

    def test_prints_every_contract_repo_sorted(self):
        self.write({"b/B": {}, "a/A": {}})
        code, lines, err = self.run_list(answer(["a/A", "b/B"]))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["a/A", "b/B"])
        self.assertNotIn("::warning::", err)

    def test_warns_about_a_public_repo_the_contract_does_not_list(self):
        self.write({"a/A": {}})
        _code, lines, err = self.run_list(answer(["a/A", "c/C"]))
        self.assertEqual(lines, ["a/A"])
        self.assertIn("::warning::", err)
        self.assertIn("c/C", err)

    def test_a_documented_exclusion_is_a_notice_not_a_warning(self):
        self.write(
            {"a/A": {}},
            {"c/C": {"reason": "no workflow files", "follow_up": "add a workflow then list it"}},
        )
        code, lines, err = self.run_list(answer(["a/A", "c/C"]))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["a/A"])
        self.assertNotIn("::warning::", err)
        self.assertIn("::notice::", err)
        self.assertIn("no workflow files", err)
        self.assertIn("add a workflow then list it", err)

    def test_an_exclusion_needs_a_reason_and_a_follow_up(self):
        self.write({"a/A": {}}, {"c/C": {"reason": "no workflow files"}})
        code, lines, err = self.run_list(answer(["a/A", "c/C"]))
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertIn("follow_up", err)

    def test_a_repo_cannot_be_listed_and_excluded(self):
        self.write({"a/A": {}}, {"a/A": {"reason": "why", "follow_up": "when"}})
        code, lines, err = self.run_list(answer(["a/A"]))
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertIn("both", err)

    def test_warns_about_a_contract_repo_github_does_not_show(self):
        self.write({"a/A": {}, "b/B": {}})
        _code, _lines, err = self.run_list(answer(["a/A"]))
        self.assertIn("b/B", err)
        self.assertIn("GH_TOKEN", err)

    def test_a_network_error_is_a_warning_not_a_failure(self):
        self.write({"a/A": {}})
        code, lines, err = self.run_list(broken)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["a/A"])
        self.assertIn("Could not list the public repositories", err)

    def test_a_contract_with_no_repos_stops(self):
        self.write({})
        code, lines, err = self.run_list(answer([]))
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertIn("::error::", err)

    def test_a_name_that_is_not_owner_name_stops(self):
        self.write({"no-owner": {}})
        code, _lines, err = self.run_list(answer([]))
        self.assertEqual(code, 2)
        self.assertIn("owner/name", err)

    def test_the_shipped_contract_lists_the_repos_the_checker_covers(self):
        repos = repo_list.contract_repos(SHIPPED)
        self.assertEqual(len(repos), 18)
        self.assertIn("KingVacua/pre-push-audit", repos)
        self.assertIn("KingVacua/apollyon-core", repos)
        excluded = repo_list.excluded_repos(SHIPPED)
        self.assertEqual(
            sorted(excluded),
            ["KingVacua/kalshi-trading-bot", "KingVacua/perplexity-mcp-tools"],
        )
        for name, spec in excluded.items():
            self.assertTrue(spec["reason"], name)
            self.assertTrue(spec["follow_up"], name)
            self.assertNotIn(name, repos)


if __name__ == "__main__":
    unittest.main()
