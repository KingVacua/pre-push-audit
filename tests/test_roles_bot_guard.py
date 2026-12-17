"""Break tests for P49: Dependabot must be a member when roles.json gates PRs."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import check_roles_bot  # noqa: E402

ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "editor": {"title": "Editor", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["script.write"]},
    },
    "members": {"KingVacua": {"role": "founder"}},
}


class RolesBotGuardTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        (self.repo / "scripts").mkdir(parents=True)
        (self.repo / ".github").mkdir()
        (self.repo / "scripts" / "roles_check.py").write_text("# role check\n", encoding="utf-8")
        (self.repo / ".github" / "dependabot.yml").write_text("version: 2\n", encoding="utf-8")
        self.write_roles(ROLES)

    def write_roles(self, data):
        (self.repo / "roles.json").write_text(json.dumps(data), encoding="utf-8")

    def test_missing_dependabot_member_fails_with_k39(self):
        findings = check_roles_bot.check_findings(self.repo, "KingVacua/Fixture")
        self.assertEqual(len(findings), 1)
        self.assertIn("P49", findings[0][2])
        self.assertIn("dependabot[bot]", findings[0][3])
        self.assertIn("K-39", findings[0][3])
        self.assertTrue(check_roles_bot.check(self.repo, "KingVacua/Fixture"))

    def test_dependabot_with_star_role_passes(self):
        data = json.loads(json.dumps(ROLES))
        data["members"]["dependabot[bot]"] = {"role": "editor"}
        self.write_roles(data)
        self.assertEqual(check_roles_bot.check_findings(self.repo, "KingVacua/Fixture"), [])

    def test_dependabot_role_without_star_fails(self):
        data = json.loads(json.dumps(ROLES))
        data["members"]["dependabot[bot]"] = {"role": "writer"}
        self.write_roles(data)
        findings = check_roles_bot.check_findings(self.repo, "KingVacua/Fixture")
        self.assertEqual(len(findings), 1)
        self.assertIn("without '*'", findings[0][3])
        self.assertIn("K-39", findings[0][3])

    def test_no_dependabot_config_is_skipped(self):
        (self.repo / ".github" / "dependabot.yml").unlink()
        self.assertEqual(check_roles_bot.check_findings(self.repo, "KingVacua/Fixture"), [])

    def test_no_roles_check_is_skipped(self):
        (self.repo / "scripts" / "roles_check.py").unlink()
        self.assertEqual(check_roles_bot.check_findings(self.repo, "KingVacua/Fixture"), [])


if __name__ == "__main__":
    unittest.main()
