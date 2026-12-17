"""Tests for rule P48: VacuaInterval privileged writers stay manual."""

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
import check_privileged_writers as pw  # noqa: E402

SECRET_WORKFLOW = """\
# Purpose: Test environment secret writer.
# State: live
name: secret writer
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  maintain:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Store secret
        env:
          GH_TOKEN: ${{ secrets.SECRET_MANAGER_TOKEN }}
        run: |
          python3 projects/BOOK-VACUA/operations_setup/setup_tool.py secret --apply
"""

SECRET_NOTE = (
    "preview reads metadata; apply stores DB_HYGIENE_AUDIT_DATABASE_URL "
    "through SECRET_MANAGER_TOKEN"
)

BRANCH_WORKFLOW = """\
# Purpose: Test branch writer.
# State: live
name: branch writer
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  apply:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: write
    steps:
      - name: Apply approved plan
        env:
          APPLY_TOKEN: ${{ github.token }}
        run: python3 projects/BOOK-VACUA/reconciliation/approved_repair.py
"""

BRANCH_NOTE = (
    "owner-only manual dispatch applies a reviewed plan directly to main "
    "through the GitHub API using GITHUB_TOKEN and uploads a receipt"
)

GATED_WORKFLOW = """\
# Purpose: Test gated branch writer with read-only push checks.
# State: live
name: gated branch writer
on:
  push:
    paths:
      - 'projects/BOOK-VACUA/reconciliation/**'
  pull_request:
    paths:
      - 'projects/BOOK-VACUA/reconciliation/**'
  workflow_dispatch:
    inputs:
      plan:
        required: true
        type: string
permissions:
  contents: read
jobs:
  checks:
    name: Checks
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo checks
  apply:
    needs: checks
    if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: write
    steps:
      - name: Apply
        env:
          APPLY_TOKEN: ${{ github.token }}
        run: python3 projects/BOOK-VACUA/reconciliation/resilient_repair.py
"""

NEW_SECRET_WORKFLOW = """\
# Purpose: Test an unmarked secret writer.
# State: live
name: new secret writer
on: [push, workflow_dispatch]
permissions:
  contents: read
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Write secret
        env:
          GH_TOKEN: ${{ secrets.NEW_SECRET_TOKEN }}
        run: gh secret set MY_NEW_SECRET --env prod
"""

NEW_MAIN_WORKFLOW = """\
# Purpose: Test an unmarked main API writer.
# State: live
name: new main writer
on: [pull_request, workflow_dispatch]
permissions:
  contents: write
jobs:
  write:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Update main through the API
        env:
          GH_TOKEN: ${{ secrets.MAIN_API_TOKEN }}
        run: |
          gh api --method PATCH repos/o/r/git/refs/heads/main -f sha="$GITHUB_SHA"
"""

FAULTS = "WRITERS = set()\n"


def make_cards(workflows):
    cards = {}
    for name, card in workflows.items():
        cards[name] = card
    return cards


class PrivilegedWritersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.files = {
            "secret.yml": SECRET_WORKFLOW,
            "branch.yml": BRANCH_WORKFLOW,
        }
        self.cards = {
            "secret.yml": {
                "kind": "entrypoint",
                "lane": "hygiene",
                "tier": "owner-only",
                "reads": ["repo"],
                "writes": ["environment-secret", "artifact"],
                "note": SECRET_NOTE,
            },
            "branch.yml": {
                "kind": "entrypoint",
                "lane": "repair",
                "tier": "owner-only",
                "reads": ["repo"],
                "writes": ["branch", "artifact"],
                "note": BRANCH_NOTE,
            },
        }

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def fixture(self):
        for name, text in self.files.items():
            self.write(".github/workflows/" + name, text)
        self.write(
            "ecosystem/registry.json",
            json.dumps({"version": 1, "mode": "enforce", "workflows": self.cards}, indent=2),
        )
        self.write("ops/hosted-gate/checks/faults.py", FAULTS)

    def check(self, repo_name="KingVacua/VacuaInterval"):
        return pw.check(self.tmp, repo_name)

    def assert_finding(self, found, *needles):
        self.assertTrue(
            any(all(needle in item for needle in needles) for item in found),
            "no finding with %r in %r" % (needles, found),
        )

    def test_clean_owner_only_dispatch_workflows_pass(self):
        self.fixture()
        self.assertEqual(self.check(), [])

    def test_gated_write_job_with_push_and_pull_request_checks_passes(self):
        self.files = {"gated-branch.yml": GATED_WORKFLOW}
        self.cards = {
            "gated-branch.yml": {
                "kind": "entrypoint",
                "lane": "repair",
                "tier": "owner-only",
                "reads": ["repo"],
                "writes": ["branch", "artifact"],
                "note": BRANCH_NOTE,
            }
        }
        self.fixture()
        self.assertEqual(self.check(), [])

    def test_self_break_push_trigger_fails_trigger_rule(self):
        self.files = {
            "secret.yml": SECRET_WORKFLOW.replace(
                "on:\n  workflow_dispatch:", "on:\n  workflow_dispatch:\n  push:"
            )
        }
        self.cards = {"secret.yml": self.cards["secret.yml"]}
        self.fixture()
        found = self.check()
        self.assert_finding(found, "secret.yml", "push", "without `if:")
        self.assert_finding(found, "P48", "K-32")

    def test_self_break_pull_request_trigger_fails_trigger_rule(self):
        self.files = {
            "secret.yml": SECRET_WORKFLOW.replace(
                "on:\n  workflow_dispatch:", "on:\n  workflow_dispatch:\n  pull_request:"
            )
        }
        self.cards = {"secret.yml": self.cards["secret.yml"]}
        self.fixture()
        found = self.check()
        self.assert_finding(found, "secret.yml", "pull_request", "without `if:")

    def test_self_break_schedule_trigger_fails_trigger_rule(self):
        self.files = {
            "secret.yml": SECRET_WORKFLOW.replace(
                "on:\n  workflow_dispatch:",
                "on:\n  workflow_dispatch:\n  schedule:\n    - cron: '0 3 * * *'",
            )
        }
        self.cards = {"secret.yml": self.cards["secret.yml"]}
        self.fixture()
        found = self.check()
        self.assert_finding(found, "secret.yml", "schedule")

    def test_self_break_workflow_run_trigger_fails_trigger_rule(self):
        self.files = {
            "secret.yml": SECRET_WORKFLOW.replace(
                "on:\n  workflow_dispatch:",
                "on:\n  workflow_dispatch:\n  workflow_run:\n    workflows: ['ci']",
            )
        }
        self.cards = {"secret.yml": self.cards["secret.yml"]}
        self.fixture()
        found = self.check()
        self.assert_finding(found, "secret.yml", "workflow_run")

    def test_self_break_missing_dispatch_trigger_fails_trigger_rule(self):
        self.files = {
            "secret.yml": SECRET_WORKFLOW.replace(
                "on:\n  workflow_dispatch:", "on:\n  workflow_dispatch:\n  push:"
            ).replace("on:\n  workflow_dispatch:\n  push:", "on:\n  push:")
        }
        self.cards = {"secret.yml": self.cards["secret.yml"]}
        self.fixture()
        found = self.check()
        self.assert_finding(found, "secret.yml", "workflow_dispatch")

    def test_self_break_tier_not_owner_only_fails_with_permissions_evidence(self):
        self.cards["secret.yml"]["tier"] = "self-serve"
        self.fixture()
        found = self.check()
        self.assert_finding(
            found,
            "secret.yml",
            "registry tier is `self-serve`",
            "set the tier to owner-only",
            "permissions block",
            "permissions: contents: read",
        )

    def test_self_break_branch_tier_not_owner_only_fails(self):
        self.cards["branch.yml"]["tier"] = "auto-fix-review"
        self.fixture()
        found = self.check()
        self.assert_finding(
            found, "branch.yml", "registry tier is `auto-fix-review`", "owner-only"
        )

    def test_self_break_missing_review_note_fails_note_rule(self):
        del self.cards["secret.yml"]["note"]
        self.fixture()
        found = self.check()
        self.assert_finding(found, "secret.yml", "has no plain review note")

    def test_self_break_review_note_missing_token_fails_note_rule(self):
        self.cards["branch.yml"]["note"] = (
            "owner-only manual dispatch applies a reviewed plan directly to main "
            "through the GitHub API and uploads a receipt"
        )
        self.fixture()
        found = self.check()
        self.assert_finding(
            found,
            "branch.yml",
            "review note does not name the token or secret it uses",
            "GITHUB_TOKEN",
        )

    def test_self_break_review_note_missing_write_name_fails_note_rule(self):
        self.cards["secret.yml"]["note"] = "apply stores data using SECRET_MANAGER_TOKEN"
        self.fixture()
        found = self.check()
        self.assert_finding(
            found,
            "secret.yml",
            "review note",
            "does not name the environment secret it writes",
        )

    def test_self_break_review_note_comment_is_accepted(self):
        del self.cards["secret.yml"]["note"]
        self.files["secret.yml"] = SECRET_WORKFLOW.replace(
            "# State: live",
            "# State: live\n# Review note: apply stores DB_HYGIENE_AUDIT_DATABASE_URL using SECRET_MANAGER_TOKEN",
        )
        self.fixture()
        self.assertEqual(self.check(), [])

    def test_self_break_new_secret_writer_without_marks_fails(self):
        self.files = {"new-secret.yml": NEW_SECRET_WORKFLOW}
        self.cards = {
            "new-secret.yml": {
                "kind": "entrypoint",
                "lane": "hygiene",
                "tier": "self-serve",
                "reads": ["repo"],
                "writes": [],
            }
        }
        self.fixture()
        found = self.check()
        self.assert_finding(found, "new-secret.yml", "secret write", "owner-only")
        self.assert_finding(found, "new-secret.yml", "review note")
        self.assert_finding(found, "new-secret.yml", "push")
        self.assert_finding(found, "new-secret.yml", "permissions block", "contents: read")

    def test_self_break_new_main_api_writer_without_marks_fails(self):
        self.files = {"new-main.yml": NEW_MAIN_WORKFLOW}
        self.cards = {
            "new-main.yml": {
                "kind": "entrypoint",
                "lane": "repair",
                "tier": "self-serve",
                "reads": ["repo"],
                "writes": [],
            }
        }
        self.fixture()
        found = self.check()
        self.assert_finding(found, "new-main.yml", "GitHub API update to `main`", "owner-only")
        self.assert_finding(found, "new-main.yml", "review note")
        self.assert_finding(found, "new-main.yml", "pull_request")

    def test_self_break_branch_write_card_marks_workflow_privileged(self):
        self.files["branch.yml"] = BRANCH_WORKFLOW.replace(
            "on:\n  workflow_dispatch:", "on:\n  workflow_dispatch:\n  push:"
        )
        self.fixture()
        found = self.check()
        self.assert_finding(found, "branch.yml", "branch", "push")

    def test_repository_without_policy_files_is_skipped(self):
        self.write(".github/workflows/secret.yml", SECRET_WORKFLOW)
        self.assertEqual(self.check("KingVacua/pre-push-audit"), [])

    def test_check_all_includes_p48(self):
        self.cards["secret.yml"]["tier"] = "self-serve"
        self.fixture()
        rules = {item[2] for item in check_all.check_repo(self.tmp, "KingVacua/VacuaInterval")}
        self.assertIn("P48", rules)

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
            os.path.join(other, ".github", "workflows", "secret.yml"),
            "w", encoding="utf-8",
        ) as handle:
            handle.write(SECRET_WORKFLOW.replace("on:\n  workflow_dispatch:", "on:\n  push:"))
        with open(
            os.path.join(other, "ecosystem", "registry.json"),
            "w", encoding="utf-8",
        ) as handle:
            json.dump(
                {
                    "version": 1,
                    "mode": "enforce",
                    "workflows": {
                        "secret.yml": {
                            "kind": "entrypoint",
                            "lane": "hygiene",
                            "tier": "owner-only",
                            "reads": ["repo"],
                            "writes": ["environment-secret"],
                            "note": SECRET_NOTE,
                        }
                    },
                },
                handle,
            )
        with open(
            os.path.join(other, "ops", "hosted-gate", "checks", "faults.py"),
            "w", encoding="utf-8",
        ) as handle:
            handle.write(FAULTS)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pw.main([self.tmp, "--clones", os.path.join(self.tmp, "clones")])
        self.assertEqual(code, 1)
        self.assertIn("KingVacua/other/.github/workflows/secret.yml", out.getvalue())
        self.assertIn("P48", out.getvalue())


if __name__ == "__main__":
    unittest.main()
