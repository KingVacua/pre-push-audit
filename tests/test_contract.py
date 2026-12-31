"""Tests for the repo contract: its schema, its plan, and its messages."""

import datetime as dt
import json
import os
import subprocess
import sys
import unittest

from contract_fixture import DEPENDABOT, KEEPALIVE, ROOT, ContractCase

sys.path.insert(0, os.path.join(ROOT, "scripts"))

import contract as hub  # noqa: E402


class ContractSchemaTest(ContractCase):
    def test_the_shipped_contract_is_consistent(self):
        self.assertEqual(hub.check(os.path.join(ROOT, "contract", "contract.json")), [])

    def test_every_repo_the_audit_checks_is_in_the_shipped_contract(self):
        shipped = hub.load(os.path.join(ROOT, "contract", "contract.json"))
        self.assertEqual(hub.registered_repos(shipped), [])

    def test_a_documented_exclusion_needs_a_reason_and_follow_up(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["excluded"] = {"KingVacua/new-repo": {"reason": "not covered yet"}}
        self.save(broken)
        problems = hub.check(self.contract_path)
        self.assertTrue(any("follow_up" in problem for problem in problems))

    def test_a_repo_cannot_be_listed_and_excluded(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        name = next(iter(broken["repos"]))
        broken["excluded"] = {name: {"reason": "why", "follow_up": "when"}}
        self.save(broken)
        problems = hub.check(self.contract_path)
        self.assertTrue(any("both" in problem for problem in problems))

    def test_an_unknown_need_reference_is_a_problem(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["repos"]["o/one"]["needs"].append("nope")
        self.save(broken)
        self.assertTrue(any("nope" in problem for problem in hub.check(self.contract_path)))

    def test_an_absolute_path_is_a_problem(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["needs"]["keepalive"]["path"] = "/etc/passwd"
        self.save(broken)
        self.assertTrue(any("relative" in problem for problem in hub.check(self.contract_path)))

    def test_a_protected_path_that_a_tool_would_write_is_a_problem(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["repos"]["o/locked"]["needs"].append("dependabot")
        self.save(broken)
        self.assertTrue(any("protected" in problem for problem in hub.check(self.contract_path)))

    def test_a_wrong_writer_is_a_problem(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["needs"]["keepalive"]["who"] = "nobody"
        self.save(broken)
        self.assertTrue(any("who must be" in problem for problem in hub.check(self.contract_path)))

    def test_a_broken_contract_fails_loudly(self):
        self.write(self.contract_path, "{not json")
        script = os.path.join(ROOT, "scripts", "contract.py")
        run = subprocess.run(
            [sys.executable, script, "--contract", self.contract_path, "--templates", self.templates,
             "check"],
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 1)
        self.assertIn("not JSON", run.stdout)


class ContractPlanTest(ContractCase):
    def test_plan_flags_every_missing_file(self):
        result = self.plan(self.one, "o/one")
        self.assertEqual(self.states(result)["keepalive"], hub.MISSING)
        self.assertEqual(self.states(result)["dependabot"], hub.MISSING)
        self.assertEqual(result["open"], 2)
        keepalive = [need for need in result["needs"] if need["need"] == "keepalive"][0]
        self.assertEqual(keepalive["rule"], "P18")
        self.assertEqual(keepalive["when"], "weekly")
        self.assertEqual(keepalive["who"], "bot")
        self.assertIn(".github/keepalive.md", keepalive["action"])
        self.assertIn("contract/templates/keepalive.md", keepalive["action"])

    def test_plan_passes_when_the_file_matches_the_template(self):
        self.write(os.path.join(self.one, ".github", "keepalive.md"), KEEPALIVE.replace("{{repo}}", "o/one"))
        result = self.plan(self.one, "o/one")
        self.assertEqual(self.states(result)["keepalive"], hub.PRESENT)
        self.assertEqual(result["open"], 1)

    def test_plan_flags_a_file_that_drifted_from_the_template(self):
        self.write(os.path.join(self.one, ".github", "keepalive.md"), "old text\n")
        result = self.plan(self.one, "o/one")
        self.assertEqual(self.states(result)["keepalive"], hub.DIFFERS)
        need = [item for item in result["needs"] if item["need"] == "keepalive"][0]
        self.assertIn("not the current template", need["action"])

    def test_a_need_without_compare_is_present_whatever_its_text(self):
        self.write(os.path.join(self.one, ".github", "dependabot.yml"), "version: 2\n# tuned\n")
        self.assertEqual(self.states(self.plan(self.one, "o/one"))["dependabot"], hub.PRESENT)

    def test_plan_hides_rule_and_setting_needs_unless_asked(self):
        self.assertNotIn("workflow-check", self.states(self.plan(self.one, "o/one")))
        full = self.plan(self.one, "o/one", include_all=True)
        self.assertEqual(self.states(full)["workflow-check"], hub.COVERED)
        self.assertEqual(self.states(full)["alerts"], hub.OWNER)

    def test_plan_marks_a_repo_the_contract_does_not_know(self):
        result = self.plan(self.checkout("stranger"), "o/stranger")
        self.assertFalse(result["registered"])
        self.assertEqual(result["open"], 1)
        self.assertIn("contract/contract.json", result["needs"][0]["action"])

    def test_plan_names_a_file_by_its_contract_name(self):
        self.assertEqual(self.plan(self.one, "O/One")["repo"], "o/one")

    def test_a_protected_path_is_reported_and_never_written(self):
        result = self.plan(self.locked, "o/locked")
        self.assertEqual(self.states(result)["data-notes"], hub.PROTECTED)
        need = [item for item in result["needs"] if item["need"] == "data-notes"][0]
        self.assertIn("Do not touch it", need["action"])

    def test_plan_command_exit_code(self):
        script = os.path.join(ROOT, "scripts", "contract.py")
        run = subprocess.run(
            [sys.executable, script, "--contract", self.contract_path, "--templates", self.templates,
             "plan", self.one, "--repo-name", "o/one"],
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 1)
        self.assertIn("missing", run.stdout)
        self.assertIn("2 open, 0 present", run.stdout)


class ContractMessageTest(ContractCase):
    def test_messages_say_who_writes_what_and_by_when(self):
        plans = [self.plan(self.one, "o/one"), self.plan(self.locked, "o/locked")]
        notes = hub.messages(plans, dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(len(notes), 1)
        note = notes[0]
        self.assertEqual(note["to"], "bot")
        self.assertEqual(note["when"], "weekly")
        self.assertEqual(note["due"], "2026-12-21T09:11Z")
        self.assertEqual(note["count"], 4)
        self.assertIn("o/one/.github/keepalive.md", note["text"])
        self.assertIn("render", note["text"])

    def test_messages_stay_quiet_when_the_repo_is_ready(self):
        self.write(os.path.join(self.one, ".github", "keepalive.md"), KEEPALIVE.replace("{{repo}}", "o/one"))
        self.write(os.path.join(self.one, ".github", "dependabot.yml"), DEPENDABOT.replace("{{owner}}", "o").replace("{{name}}", "one"))
        self.assertEqual(hub.messages([self.plan(self.one, "o/one")]), [])

    def test_state_file_lists_every_open_need_once(self):
        plans = [self.plan(self.one, "o/one"), self.plan(self.locked, "o/locked")]
        data = hub.state(plans, now=dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(data["repos_checked"], 2)
        self.assertEqual(data["repos_ready"], 0)
        self.assertEqual(data["open"], 4)
        self.assertEqual(
            sorted(item["path"] for item in data["needs"]),
            [".github/dependabot.yml", ".github/keepalive.md", ".github/keepalive.md", "data/notes.md"],
        )
        self.assertEqual(data["generated_at"], "2026-12-14T12:00:00Z")
        self.assertEqual(data["messages"][0]["due"], "2026-12-21T09:11Z")

    def test_next_monday_is_the_same_day_before_the_run(self):
        monday_early = dt.datetime(2026, 12, 14, 8, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(hub.next_monday(monday_early), "2026-12-14T09:11Z")
        monday_late = dt.datetime(2026, 12, 14, 10, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(hub.next_monday(monday_late), "2026-12-21T09:11Z")


if __name__ == "__main__":
    unittest.main()
