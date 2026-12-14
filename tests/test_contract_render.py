"""Tests for the contract writer, the state command and the self-check."""

import json
import os
import subprocess
import sys
import unittest

from contract_fixture import KEEPALIVE, ROOT, ContractCase

sys.path.insert(0, os.path.join(ROOT, "scripts"))

import contract as hub  # noqa: E402

SCRIPT = os.path.join(ROOT, "scripts", "contract.py")


class ContractRenderTest(ContractCase):
    def render(self, root, name, out):
        return hub.render(
            root, name, out, contract=hub.load(self.contract_path), folder=self.templates
        )

    def test_render_writes_the_file_and_a_manifest(self):
        out = os.path.join(self.tmp, "out")
        written, _skipped = self.render(self.one, "o/one", out)
        self.assertEqual(len(written), 2)
        body = hub.read_text(os.path.join(out, "o", "one", ".github", "keepalive.md"))
        self.assertEqual(body, KEEPALIVE.replace("{{repo}}", "o/one"))
        manifest = json.loads(hub.read_text(os.path.join(out, "o", "one", "manifest.json")))
        self.assertEqual(len(manifest["files"]), 2)
        self.assertEqual(manifest["files"][0]["copy_to"], "o/one/.github/keepalive.md")
        self.assertEqual(len(manifest["files"][0]["sha256"]), 64)

    def test_render_never_writes_a_protected_path(self):
        out = os.path.join(self.tmp, "out2")
        _written, skipped = self.render(self.locked, "o/locked", out)
        self.assertFalse(os.path.exists(os.path.join(out, "o", "locked", "data", "notes.md")))
        self.assertTrue(any(state == hub.PROTECTED for _need, state in skipped))

    def test_render_leaves_a_present_file_alone(self):
        self.write(os.path.join(self.one, ".github", "keepalive.md"), KEEPALIVE.replace("{{repo}}", "o/one"))
        written, _skipped = self.render(self.one, "o/one", os.path.join(self.tmp, "out3"))
        self.assertEqual([need["need"] for need, _dest in written], ["dependabot"])

    def test_render_refuses_a_repo_the_contract_does_not_know(self):
        with self.assertRaises(hub.ContractError):
            self.render(self.checkout("stranger"), "o/stranger", os.path.join(self.tmp, "out4"))

    def test_render_command_exit_code_and_dry_run(self):
        out = os.path.join(self.tmp, "out5")
        run = subprocess.run(
            [sys.executable, SCRIPT, "--contract", self.contract_path, "--templates", self.templates,
             "render", self.one, "--repo-name", "o/one", "--out", out, "--dry-run"],
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 0)
        self.assertIn("wrote .github/keepalive.md", run.stdout)
        self.assertFalse(os.path.exists(os.path.join(out, "o", "one", ".github", "keepalive.md")))


class ContractCommandTest(ContractCase):
    def test_state_command_writes_a_file_and_skips_a_plain_folder(self):
        self.write(os.path.join(self.tmp, "clones", "notes", "readme.md"), "not a checkout\n")
        out = os.path.join(self.tmp, "state.json")
        code = hub.main(
            [
                "--contract", self.contract_path,
                "--templates", self.templates,
                "state", os.path.join(self.tmp, "clones"),
                "--out", out,
            ]
        )
        self.assertEqual(code, 1)
        data = json.loads(hub.read_text(out))
        self.assertEqual(data["repos_checked"], 2)
        self.assertEqual(data["open"], 4)
        self.assertEqual(data["messages"][0]["to"], "bot")

    def test_message_command_needs_a_state_file(self):
        run = subprocess.run(
            [sys.executable, SCRIPT, "message", "--state", os.path.join(self.tmp, "gone.json")],
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 1)
        self.assertIn("No state file", run.stdout)

    def test_check_command_catches_a_protected_file_need(self):
        run = subprocess.run(
            [sys.executable, SCRIPT, "--contract", self.contract_path, "--templates", self.templates,
             "check", "--repos", os.path.join(self.tmp, "none.txt")],
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 1)
        self.assertIn("protected", run.stdout)
        self.assertIn("1 problems", run.stdout)

    def test_check_command_passes_on_a_clean_contract(self):
        broken = json.loads(json.dumps(hub.load(self.contract_path)))
        broken["repos"]["o/locked"]["needs"] = ["keepalive"]
        self.save(broken)
        run = subprocess.run(
            [sys.executable, SCRIPT, "--contract", self.contract_path, "--templates", self.templates,
             "check", "--repos", os.path.join(self.tmp, "none.txt")],
            capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 0)
        self.assertIn("0 problems", run.stdout)


if __name__ == "__main__":
    unittest.main()
