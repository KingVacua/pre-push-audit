"""Tests for rule P46: self-check dispatch target and status-folder guard."""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_all  # noqa: E402
import check_self_check_guard as sg  # noqa: E402

DISPATCH_SCRIPT = '''\
def run(item, report):
    target = item.get("file") or item["workflow"]
    return post(
        "/repos/%s/actions/workflows/%s/dispatches" % (report["repo"], target),
        {}
    )

def write_status(path, text):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
'''

WORKFLOW = """\
name: self-check
on: [workflow_dispatch]
jobs:
  t:
    runs-on: ubuntu-latest
    steps:
      - name: Run self-check
        run: python3 .github/self-check/self_check.py run
      - name: Commit status
        run: |
          git add -A -- status
          git commit -m "update"
"""

TEST_TEXT = """\
class SelfCheckTest:
    def test_a_display_name_with_a_space_never_reaches_the_url(self):
        pass
"""


class SelfCheckGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def fixture(self, with_canonical=False):
        self.write(".github/workflows/self-check.yml", WORKFLOW)
        self.write(".github/self-check/self_check.py", DISPATCH_SCRIPT)
        if with_canonical:
            self.write("scripts/self_check.py", DISPATCH_SCRIPT)
            self.write("tests/test_self_check.py", TEST_TEXT)

    def check(self, repo_name="KingVacua/pre-push-audit"):
        return sg.check(self.tmp, repo_name)

    @staticmethod
    def line_of(text, needle):
        for number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                return number
        raise AssertionError("not found: %s" % needle)

    def test_clean_self_check_copy_passes(self):
        self.fixture(with_canonical=True)
        self.assertEqual(self.check(), [])

    def test_repository_without_self_check_is_skipped(self):
        self.assertEqual(self.check(), [])

    def test_dispatch_from_display_name_fails_k34(self):
        self.fixture(with_canonical=False)
        broken = DISPATCH_SCRIPT.replace(
            'target = item.get("file") or item["workflow"]',
            'target = item.get("name")',
        )
        self.write(".github/self-check/self_check.py", broken)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn(": P46 ", found[0])
        self.assertIn("workflow `file` field", found[0])
        self.assertIn("K-34", found[0])

    def test_missing_dispatch_regression_test_fails_k34(self):
        self.fixture(with_canonical=True)
        self.write("tests/test_self_check.py", "class Empty:\n    pass\n")
        found = self.check()
        self.assertTrue(
            any("display name with a space never reaches the dispatch URL" in item for item in found),
            found,
        )

    def test_missing_referenced_script_fails_k38(self):
        self.fixture()
        workflow = WORKFLOW.replace(
            "      - name: Commit status",
            "      - name: Heal missed schedules\n"
            "        run: python3 .github/self-check/heal_missed_schedules.py\n"
            "      - name: Commit status",
        )
        self.write(".github/workflows/self-check.yml", workflow)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("heal_missed_schedules.py", found[0])
        self.assertIn("does not exist", found[0])
        self.assertIn("K-38", found[0])

    def test_status_staged_without_folder_creation_fails_k38(self):
        self.fixture()
        no_mkdir = DISPATCH_SCRIPT.replace(
            "    folder = os.path.dirname(path)\n"
            "    os.makedirs(folder, exist_ok=True)\n",
            "",
        )
        self.write(".github/self-check/self_check.py", no_mkdir)
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("stages `status`", found[0])
        self.assertIn("mkdir -p", found[0])
        self.assertIn("K-38", found[0])

    def test_status_staged_with_workflow_mkdir_passes(self):
        self.fixture()
        no_mkdir = DISPATCH_SCRIPT.replace(
            "    folder = os.path.dirname(path)\n"
            "    os.makedirs(folder, exist_ok=True)\n",
            "",
        )
        self.write(".github/self-check/self_check.py", no_mkdir)
        workflow = WORKFLOW.replace(
            "          git add -A -- status",
            "          mkdir -p status\n          git add -A -- status",
        )
        self.write(".github/workflows/self-check.yml", workflow)
        self.assertEqual(self.check(), [])

    def test_check_all_includes_p46(self):
        self.fixture()
        self.write(".github/self-check/self_check.py", "pass\n")
        rules = {item[2] for item in check_all.check_repo(self.tmp, "o/r")}
        self.assertIn("P46", rules)

    def test_app_script_named_self_check_without_template_is_skipped(self):
        self.write("scripts/self_check.py", "def main():\n    pass\n")
        self.write("tests/test_self_check.py", "class AppTest:\n    pass\n")
        self.assertEqual(self.check(), [])

    def test_canonical_script_in_template_repo_still_fails_k34(self):
        self.fixture(with_canonical=True)
        self.write("scripts/self_check.py", "pass\n")
        found = self.check()
        self.assertTrue(
            any(
                "scripts/self_check.py" in item
                and "no workflow dispatch URL" in item
                and "K-34" in item
                for item in found
            ),
            found,
        )

    def test_self_break_own_canonical_script_fails_k34(self):
        shutil.copy(
            os.path.join(ROOT, ".github", "workflows", "self-check.yml"),
            self._destination(".github/workflows/self-check.yml"),
        )
        for rel in (
            ".github/self-check/self_check.py",
            ".github/self-check/heal_missed_schedules.py",
            "scripts/self_check.py",
            "tests/test_self_check.py",
        ):
            self.write(rel, self._read(rel))
        broken = self._read("scripts/self_check.py").replace(
            'target = item.get("file") or item["workflow"]',
            'target = item.get("name") or item["workflow"]',
        )
        self.assertNotEqual(broken, self._read("scripts/self_check.py"))
        self.write("scripts/self_check.py", broken)
        found = self.check()
        self.assertTrue(
            any("scripts/self_check.py" in item and "K-34" in item for item in found),
            found,
        )

    def _destination(self, rel):
        path = os.path.join(self.tmp, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    @staticmethod
    def _read(rel):
        with open(os.path.join(ROOT, rel.replace("/", os.sep)), encoding="utf-8") as handle:
            return handle.read()

    def test_clones_option_checks_listed_repos_it_can_read(self):
        self.fixture()
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"o/root": {}, "o/other": {}}}',
        )
        other = os.path.join(self.tmp, "clones", "other")
        os.makedirs(os.path.join(other, ".github", "workflows"))
        with open(
            os.path.join(other, ".github", "workflows", "self-check.yml"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write(
                WORKFLOW.replace(
                    "self-check.py", "missing_self_check.py"
                )
            )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sg.main([self.tmp, "--clones", os.path.join(self.tmp, "clones")])
        self.assertEqual(code, 1)
        self.assertIn("o/other/.github/workflows/self-check.yml", out.getvalue())
        self.assertIn("P46", out.getvalue())


if __name__ == "__main__":
    unittest.main()
