"""Tests for rule P47: VacuaInterval registry and reviewed writers."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_vacuainterval_registry as vr  # noqa: E402

PLAIN = """\
name: plain
# Purpose: Test workflow.
# State: live
on: [push]
permissions: contents: read
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo ok
"""

WRITER = """\
name: writer
# Purpose: Test writer workflow.
# State: live
on: [workflow_dispatch]
permissions: contents: read
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: write
    steps:
      - run: git push origin HEAD:main
"""

CALLER = """\
name: caller
# Purpose: Test reusable caller.
# State: live
on: [push]
permissions: contents: read
jobs:
  call:
    uses: ./.github/workflows/reusable.yml
  lane:
    uses: ./.github/workflows/plain.yml
"""

REUSABLE = """\
name: reusable
# Purpose: Test reusable workflow.
# State: live
on:
  workflow_call:
permissions: contents: read
jobs:
  t:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo ok
"""

FAULTS = """\
WRITERS = {
    # Reviewed writer.
    "writer.yml",
}
"""


def make_cards():
    return {
        "plain.yml": {
            "kind": "entrypoint",
            "lane": "test",
            "tier": "self-serve",
            "reads": ["repo"],
            "writes": [],
            "called_by": ["caller.yml"],
        },
        "writer.yml": {
            "kind": "entrypoint",
            "lane": "test",
            "tier": "owner-only",
            "reads": ["repo"],
            "writes": ["branch"],
        },
        "caller.yml": {
            "kind": "reusable-caller",
            "lane": "test",
            "tier": "self-serve",
            "reads": ["repo"],
            "writes": [],
            "may_call": ["reusable.yml", "plain.yml"],
        },
        "reusable.yml": {
            "kind": "reusable",
            "lane": "test",
            "tier": "self-serve",
            "reads": ["repo"],
            "writes": [],
            "called_by": ["caller.yml"],
        },
    }


class VacuaIntervalRegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.workflows = os.path.join(self.tmp, ".github", "workflows")
        self.cards = make_cards()
        self.faults = FAULTS

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def fixture(self):
        self.write(".github/workflows/plain.yml", PLAIN)
        self.write(".github/workflows/writer.yml", WRITER)
        self.write(".github/workflows/caller.yml", CALLER)
        self.write(".github/workflows/reusable.yml", REUSABLE)
        self.write(
            "ecosystem/registry.json",
            json.dumps({"version": 1, "mode": "enforce", "workflows": self.cards}, indent=2),
        )
        self.write("ops/hosted-gate/checks/faults.py", self.faults)

    def check(self, repo_name="KingVacua/VacuaInterval"):
        return vr.check(self.tmp, repo_name)

    def test_clean_registry_passes(self):
        self.fixture()
        self.assertEqual(self.check(), [])

    def test_repository_without_policy_files_is_skipped(self):
        self.write(".github/workflows/plain.yml", PLAIN)
        self.assertEqual(self.check("KingVacua/pre-push-audit"), [])

    def test_missing_registry_card_fails_k32(self):
        del self.cards["plain.yml"]
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("plain.yml" in item and "no card" in item and "K-32" in item for item in found),
            found,
        )

    def test_invalid_registry_card_tier_fails_k32(self):
        self.cards["plain.yml"]["tier"] = "admin"
        self.fixture()
        found = self.check()
        self.assertTrue(
            any(
                "plain.yml" in item
                and "has tier `admin`" in item
                and "K-32" in item
                for item in found
            ),
            found,
        )

    def test_registry_card_missing_kind_and_bad_lists_fails_k32(self):
        del self.cards["plain.yml"]["kind"]
        self.cards["plain.yml"]["reads"] = "repo"
        self.cards["plain.yml"]["writes"] = ["branch", ""]
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("plain.yml" in item and "needs a non-empty `kind`" in item for item in found),
            found,
        )
        self.assertTrue(
            any("plain.yml" in item and "has a `reads` value that is not a list of names" in item for item in found),
            found,
        )
        self.assertTrue(
            any("plain.yml" in item and "has a `writes` value that is not a list of names" in item for item in found),
            found,
        )

    def test_registry_card_missing_reads_list_fails_k32(self):
        del self.cards["plain.yml"]["reads"]
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("plain.yml" in item and "missing the `reads` list" in item for item in found),
            found,
        )

    def test_stale_registry_card_fails_k32(self):
        self.cards["gone.yml"] = make_cards()["plain.yml"]
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("gone.yml" in item and "does not exist" in item and "K-32" in item for item in found),
            found,
        )

    def test_missing_may_call_fails_k32(self):
        self.cards["caller.yml"]["may_call"] = ["plain.yml"]
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("reusable.yml" in item and "may_call does not list" in item for item in found),
            found,
        )

    def test_extra_may_call_fails_k32(self):
        self.cards["caller.yml"]["may_call"].append("writer.yml")
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("writer.yml" in item and "does not call" in item for item in found),
            found,
        )

    def test_called_by_mismatch_fails_k32(self):
        self.cards["reusable.yml"]["called_by"] = []
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("missing direct caller `caller.yml`" in item for item in found),
            found,
        )

    def test_extra_called_by_fails_k32(self):
        self.cards["reusable.yml"]["called_by"].append("plain.yml")
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("lists `plain.yml` in called_by" in item for item in found),
            found,
        )

    def test_workflow_write_scope_missing_from_registry_writes_fails_k32(self):
        self.cards["writer.yml"]["writes"] = []
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("lists no writes" in item and "writer.yml" in item for item in found),
            found,
        )

    def test_missing_reviewed_writer_fails_k32(self):
        self.faults = "WRITERS = set()\n"
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("not in reviewed WRITERS" in item and "writer.yml" in item for item in found),
            found,
        )

    def test_extra_reviewed_writer_fails_k32(self):
        self.faults = 'WRITERS = {"writer.yml", "plain.yml"}\n'
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("reviewed WRITERS lists `plain.yml`" in item for item in found),
            found,
        )

    def test_reviewed_writer_without_contents_write_or_push_fails_k32(self):
        self.write(
            ".github/workflows/writer.yml",
            WRITER.replace("      contents: write\n", "      issues: write\n").replace(
                "      - run: git push origin HEAD:main\n",
                "      - run: echo ok\n",
            ),
        )
        self.write(
            "ecosystem/registry.json",
            json.dumps({"version": 1, "mode": "enforce", "workflows": self.cards}, indent=2),
        )
        self.write("ops/hosted-gate/checks/faults.py", self.faults)
        found = self.check()
        self.assertTrue(
            any("reviewed WRITERS lists `writer.yml`" in item for item in found),
            found,
        )

    def test_invalid_registry_json_fails_k32(self):
        self.fixture()
        self.write("ecosystem/registry.json", '{"workflows": {')
        found = self.check()
        self.assertTrue(
            any("not valid JSON" in item and "ecosystem/registry.json" in item for item in found),
            found,
        )

    def test_missing_writers_set_fails_k32(self):
        self.faults = "# no set here\n"
        self.fixture()
        found = self.check()
        self.assertTrue(
            any("no top-level WRITERS" in item and "K-32" in item for item in found),
            found,
        )

    def test_check_all_includes_p47(self):
        self.faults = "WRITERS = set()\n"
        self.fixture()
        rules = {item[2] for item in check_all.check_repo(self.tmp, "KingVacua/VacuaInterval")}
        self.assertIn("P47", rules)

    def test_self_break_registry_drift_fails_k32(self):
        self.fixture()
        self.assertEqual(self.check(), [])
        broken = json.loads(
            json.dumps({"version": 1, "mode": "enforce", "workflows": self.cards}, indent=2)
        )
        del broken["workflows"]["reusable.yml"]
        self.write("ecosystem/registry.json", json.dumps(broken, indent=2))
        found = self.check()
        self.assertTrue(
            any("reusable.yml" in item and "no card" in item and "K-32" in item for item in found),
            found,
        )

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.fixture()
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"KingVacua/root": {}, "KingVacua/other": {}}}',
        )
        other = os.path.join(self.tmp, "clones", "other")
        os.makedirs(os.path.join(other, ".github", "workflows"))
        os.makedirs(os.path.join(other, "ecosystem"))
        os.makedirs(os.path.join(other, "ops", "hosted-gate", "checks"))
        with open(
            os.path.join(other, ".github", "workflows", "new.yml"),
            "w", encoding="utf-8",
        ) as handle:
            handle.write(PLAIN)
        with open(
            os.path.join(other, "ecosystem", "registry.json"),
            "w", encoding="utf-8",
        ) as handle:
            json.dump({"version": 1, "mode": "enforce", "workflows": {}}, handle)
        with open(
            os.path.join(other, "ops", "hosted-gate", "checks", "faults.py"),
            "w", encoding="utf-8",
        ) as handle:
            handle.write("WRITERS = set()\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = vr.main([self.tmp, "--clones", os.path.join(self.tmp, "clones")])
        self.assertEqual(code, 1)
        self.assertIn("KingVacua/other/.github/workflows/new.yml", out.getvalue())
        self.assertIn("P47", out.getvalue())


if __name__ == "__main__":
    unittest.main()
