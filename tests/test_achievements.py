"""Tests for the achievement calculator: catalog, scoring and reports."""

import contextlib
import copy
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import achievements  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"
CLEAN = """
# Purpose: Test workflow.
# State: live
on: [push, pull_request]
permissions:
  contents: read
concurrency:
  group: t-${{ github.ref }}
  cancel-in-progress: false
jobs:
  t:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@SHAHERE  # v4.2.2
        with:
          persist-credentials: false
      - run: echo ok
""".replace("SHAHERE", SHA)
SCHEDULED = """
# Purpose: Test workflow.
# State: live
on:
  push:
    branches: [main]
  pull_request:
  schedule:
    - cron: '0 0 * * *'
  workflow_dispatch:
permissions:
  contents: read
concurrency:
  group: t-${{ github.ref }}
  cancel-in-progress: false
jobs:
  t:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@SHAHERE  # v4.2.2
        with:
          persist-credentials: false
      - run: echo ok
""".replace("SHAHERE", SHA)
KEEPALIVE = "<!-- keepalive for o/one -->\n"
CATALOG = achievements.load_catalog()


class AchievementCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.clones = os.path.join(self.tmp, "clones")
        os.makedirs(self.clones)
        self.templates = os.path.join(self.tmp, "templates")
        os.makedirs(self.templates)
        self.write(os.path.join(self.templates, "keepalive.md"), KEEPALIVE)
        self.contract_path = os.path.join(self.tmp, "contract.json")
        self.contract_data = json.loads(
            json.dumps(
                {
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
                            "why": "Keep the schedule alive.",
                        },
                        "alerts": {
                            "kind": "setting",
                            "when": "manual",
                            "who": "owner",
                            "why": "Turn on Dependabot alerts.",
                        },
                    },
                    "repos": {
                        "o/one": {"role": "app", "needs": ["keepalive", "alerts"]},
                    },
                }
            )
        )
        self.save()
        self.one = self.checkout("one")

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def save(self):
        with open(self.contract_path, "w", encoding="utf-8") as handle:
            json.dump(self.contract_data, handle)

    def checkout(self, name):
        root = os.path.join(self.clones, name)
        os.makedirs(os.path.join(root, ".git"))
        return root

    def ready(self, root, repo="o/one"):
        self.write(os.path.join(root, ".github", "keepalive.md"), KEEPALIVE)
        self.write(os.path.join(root, "README.md"), "# %s\n\nA short description.\n" % repo)

    def score(self, root, repo="o/one"):
        return achievements.score_repo(root, repo, self.contract_data, self.templates, CATALOG)

    def earned(self, row):
        return [item["id"] for item in row["achievements"] if item["earned"]]


class CatalogTest(unittest.TestCase):
    def test_the_shipped_catalog_is_valid(self):
        self.assertEqual(achievements.validate_catalog(CATALOG), [])
        ids = [spec["id"] for spec in CATALOG["achievements"]]
        self.assertIn("first-test", ids)
        self.assertIn("all-green", ids)
        self.assertEqual([level["number"] for level in CATALOG["levels"]], [1, 2, 3, 4, 5])

    def test_a_bad_point_value_is_a_problem(self):
        broken = copy.deepcopy(CATALOG)
        broken["achievements"][0]["xp"] = 0
        self.assertTrue(any("xp" in problem for problem in achievements.validate_catalog(broken)))

    def test_a_duplicate_id_is_a_problem(self):
        broken = copy.deepcopy(CATALOG)
        broken["achievements"][1]["id"] = broken["achievements"][0]["id"]
        self.assertTrue(any("repeated" in problem for problem in achievements.validate_catalog(broken)))

    def test_an_unknown_check_is_a_problem(self):
        broken = copy.deepcopy(CATALOG)
        broken["achievements"][0]["check"] = {"type": "magic"}
        self.assertTrue(any("check type" in problem for problem in achievements.validate_catalog(broken)))


class ScoreTest(AchievementCase):
    def test_a_ready_repo_earns_its_applicable_achievements(self):
        self.ready(self.one)
        self.write(os.path.join(self.one, ".github", "workflows", "ci.yml"), CLEAN)
        with open(os.path.join(ROOT, "hooks", "pre-push-audit.sh"), encoding="utf-8") as _hook_file:
            _hook_text = _hook_file.read()
        self.write(os.path.join(self.one, "hooks", "pre-push-audit.sh"), _hook_text)
        self.write(os.path.join(self.one, "src", "app.py"), "print('hi')\n")
        self.write(
            os.path.join(self.one, "tests", "test_app.py"),
            "def test_one():\n    assert True\n\ndef test_two():\n    assert True\n",
        )
        self.write(os.path.join(self.one, "docs", "one.md"), "# One\n")
        self.write(os.path.join(self.one, "docs", "two.md"), "# Two\n")
        row = self.score(self.one)
        self.assertEqual(row["state"], "ok")
        self.assertEqual(row["facts"]["tests"], 2)
        self.assertIn("clean-workflows", self.earned(row))
        self.assertIn("first-test", self.earned(row))
        self.assertIn("docs", self.earned(row))
        self.assertNotIn("suite", self.earned(row))
        self.assertNotIn("self-heal", [item["id"] for item in row["achievements"]])  # not scheduled
        self.assertEqual(row["next"]["kind"], "achievement")
        self.assertEqual(row["next"]["id"], "suite")
        self.assertIn("23 more test function", row["next"]["action"])
        self.assertEqual(row["level"]["number"], 2)
        self.assertEqual(row["percent"], 43)

    def test_a_missing_contract_file_is_the_next_step(self):
        self.write(os.path.join(self.one, "README.md"), "# One\n")
        row = self.score(self.one)
        self.assertNotIn("contract", self.earned(row))
        self.assertEqual(row["next"]["id"], "contract")
        self.assertIn(".github/keepalive.md", row["next"]["action"])
        self.assertIn("render", row["next"]["action"])

    def test_code_unlocks_the_hook_and_test_achievements(self):
        self.ready(self.one)
        row = self.score(self.one)
        self.assertFalse(row["facts"]["has_code"])
        self.assertNotIn("hook", [item["id"] for item in row["achievements"]])
        self.assertEqual(row["next"]["id"], "docs")
        self.write(os.path.join(self.one, "src", "app.py"), "print('hi')\n")
        row = self.score(self.one)
        self.assertTrue(row["facts"]["has_code"])
        self.assertEqual(row["next"]["id"], "hook")
        self.assertEqual(row["next"]["xp"], 10)

    def test_a_scheduled_repo_walks_from_self_heal_to_all_green(self):
        self.ready(self.one)
        self.write(os.path.join(self.one, ".github", "workflows", "ci.yml"), SCHEDULED)
        self.write(os.path.join(self.one, "docs", "one.md"), "# One\n")
        self.write(os.path.join(self.one, "docs", "two.md"), "# Two\n")
        row = self.score(self.one)
        self.assertEqual(row["next"]["id"], "self-heal")
        self.write(os.path.join(self.one, ".github", "workflows", "self-check.yml"), CLEAN)
        self.write(os.path.join(self.one, ".github", "workflows", "heal-schedules.yml"), CLEAN)
        self.write(
            os.path.join(self.one, "status", "health.json"),
            json.dumps({"repos": [{"repo": "o/one", "failed": [{"workflow": "ci"}]}]}),
        )
        row = self.score(self.one)
        self.assertIn("self-heal", self.earned(row))
        self.assertNotIn("all-green", self.earned(row))
        self.assertEqual(row["next"]["id"], "all-green")
        self.assertIn("ci", row["next"]["action"])
        self.write(
            os.path.join(self.one, "status", "health.json"),
            json.dumps({"repos": [{"repo": "o/one", "failed": []}]}),
        )
        row = self.score(self.one)
        self.assertIn("all-green", self.earned(row))

    def test_a_none_role_skips_code_and_shows_the_owner_step(self):
        self.contract_data["repos"]["o/empty"] = {"role": "none", "needs": ["keepalive", "alerts"]}
        self.save()
        empty = self.checkout("empty")
        self.ready(empty, "o/empty")
        self.write(os.path.join(empty, ".github", "workflows", "ci.yml"), CLEAN)
        row = self.score(empty, "o/empty")
        self.assertNotIn("hook", [item["id"] for item in row["achievements"]])
        self.assertNotIn("docs", [item["id"] for item in row["achievements"]])
        self.assertEqual(row["percent"], 100)
        self.assertEqual(row["level"]["name"], "Standard")
        self.assertEqual(row["next"]["kind"], "owner")
        self.assertEqual(row["next"]["need"], "alerts")
        self.assertIn("Dependabot alerts", row["next"]["action"])

    def test_test_count_includes_python_solidity_and_javascript(self):
        self.ready(self.one)
        self.write(
            os.path.join(self.one, "tests", "test_app.py"),
            "def test_one():\n    assert True\n\ndef test_two():\n    assert True\n",
        )
        self.write(
            os.path.join(self.one, "test", "Bridge.t.sol"),
            "contract BridgeTest { function test_lock() public {} function test_mint() public {} }\n",
        )
        self.write(
            os.path.join(self.one, "web", "app.spec.js"),
            "test('one', () => {});\nit('two', () => {});\n",
        )
        row = self.score(self.one)
        self.assertEqual(row["facts"]["test_breakdown"], {"python": 2, "solidity": 2, "javascript": 2})
        self.assertEqual(row["facts"]["tests"], 6)

    def test_docs_do_not_count_github_files_or_readme(self):
        self.ready(self.one)
        self.write(os.path.join(self.one, ".github", "extra.md"), "# Extra\n")
        self.write(os.path.join(self.one, "docs", "one.md"), "# One\n")
        row = self.score(self.one)
        self.assertEqual(row["facts"]["docs"], 1)

    def test_a_repo_that_is_not_in_the_contract_is_named(self):
        stranger = self.checkout("stranger")
        self.write(os.path.join(stranger, "README.md"), "# Stranger\n")
        row = self.score(stranger, "o/stranger")
        self.assertEqual(row["next"]["id"], "contract")
        self.assertIn("contract/contract.json", row["next"]["action"])


class ReportTest(AchievementCase):
    def test_report_writes_json_and_markdown_for_the_contract(self):
        self.contract_data["repos"]["o/two"] = {"role": "worker", "needs": ["keepalive", "alerts"]}
        self.save()
        self.ready(self.one)
        out_json = os.path.join(self.tmp, "out", "achievements.json")
        out_md = os.path.join(self.tmp, "out", "achievements.md")
        with contextlib.redirect_stdout(io.StringIO()):
            code = achievements.main(
                ["--contract", self.contract_path, "report", self.clones, "--out", out_json, "--markdown", out_md]
            )
        self.assertEqual(code, 0)
        with open(out_json, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["summary"]["repos_checked"], 1)
        self.assertEqual(payload["summary"]["repos_missing"], 1)
        self.assertEqual([row["repo"] for row in payload["repos"]], ["o/one", "o/two"])
        missing = [row for row in payload["repos"] if row["repo"] == "o/two"][0]
        self.assertEqual(missing["state"], "missing")
        self.assertIn("no checkout", missing["reason"])
        with open(out_md, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("# Repository achievements", text)
        self.assertIn("| o/one |", text)
        self.assertIn("Not read: o/two", text)
        self.assertIn("## Achievements", text)
        self.assertIn("Field Guide", text)

    def test_weekly_audit_order_passes_on_a_report_commit(self):
        self.ready(self.one)
        env = os.environ.copy()
        env.update(
            {
                "GIT_AUTHOR_NAME": "ecosystem-report",
                "GIT_AUTHOR_EMAIL": "ecosystem-report@invalid",
                "GIT_COMMITTER_NAME": "ecosystem-report",
                "GIT_COMMITTER_EMAIL": "ecosystem-report@invalid",
            }
        )
        subprocess.run(["git", "init", "-q"], cwd=self.one, check=True, capture_output=True)
        subprocess.run(["git", "add", "."], cwd=self.one, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-q", "-m", "ecosystem-report: refresh the weekly report"],
            cwd=self.one,
            env=env,
            check=True,
            capture_output=True,
        )
        identity = subprocess.run(
            ["git", "log", "-1", "--format=%an <%ae>"],
            cwd=self.one,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        self.assertEqual(identity, "ecosystem-report <ecosystem-report@invalid>")
        out_json = os.path.join(self.tmp, "out", "achievements.json")
        out_md = os.path.join(self.tmp, "out", "achievements.md")
        with contextlib.redirect_stdout(io.StringIO()):
            code = achievements.main(
                [
                    "report",
                    self.clones,
                    "--contract",
                    self.contract_path,
                    "--out",
                    out_json,
                    "--markdown",
                    out_md,
                ]
            )
        self.assertEqual(code, 0)
        with open(out_json, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["summary"]["repos_checked"], 1)
        with open(out_md, encoding="utf-8") as handle:
            self.assertIn("# Repository achievements", handle.read())

    def test_calc_prints_a_card_and_json(self):
        self.ready(self.one)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = achievements.main(["--contract", self.contract_path, "calc", self.one])
        self.assertEqual(code, 0)
        self.assertIn("o/one", out.getvalue())
        self.assertIn("Level", out.getvalue())
        self.assertIn("Next step:", out.getvalue())

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = achievements.main(["--contract", self.contract_path, "calc", self.one, "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["repo"], "o/one")
        self.assertEqual(payload["facts"]["tests"], 0)

    def test_report_refuses_a_missing_clone_folder(self):
        code = achievements.main(
            ["--contract", self.contract_path, "report", os.path.join(self.tmp, "nope"), "--out", os.path.join(self.tmp, "x.json")]
        )
        self.assertEqual(code, 2)

    def test_report_timestamp_is_utc(self):
        report = achievements.build_report(
            self.clones,
            self.contract_path,
            now=dt.datetime(2026, 12, 16, 3, 30, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(report["generated_at"], "2026-12-16T03:30:00Z")


if __name__ == "__main__":
    unittest.main()
