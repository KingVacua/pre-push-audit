"""Tests for rule P42: commands and paths in the main docs match the repository."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import check_all  # noqa: E402
import check_doc_commands as dc  # noqa: E402

EXAMPLE_SCRIPT = """import argparse

parser = argparse.ArgumentParser()
parser.add_argument("--site")
parser.add_argument("--month")
parser.add_argument("--email")
parser.add_argument("--markdown")
parser.add_argument("--dry-run", action="store_true")
parser.parse_args()
"""


class DocCommandsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.write("scripts/example.py", EXAMPLE_SCRIPT)
        self.write("docs/guide.md", "# Guide\n")
        self.write("tests/test_example.py", "# test\n")
        self.write("plans/knowledge/ci-causes.md", "# Causes\n")
        self.write("reports/sample.md", "# Sample\n")
        self.write(".github/workflows/ci.yml", "name: ci\non: push\n")
        self.write("uptime/repos.txt", "KingVacua/pre-push-audit\nKingVacua/Orca\n")
        self.write("README.md", "# Docs\n")

    def write(self, rel, text):
        path = os.path.join(self.root, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def check(self):
        return dc.check(self.root, "KingVacua/pre-push-audit")

    def run_script(self):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPTS, "check_doc_commands.py"),
                self.root,
                "--repo-name",
                "KingVacua/pre-push-audit",
            ],
            capture_output=True,
            text=True,
        )

    def test_good_doc_passes(self):
        self.write(
            "README.md",
            "# Docs\n\n"
            "Run `python3 scripts/example.py --site example --month 2026-12 --dry-run`.\n"
            "See `docs/guide.md`, `tests/test_example.py`, "
            "`plans/knowledge/ci-causes.md` and `reports/sample.md`.\n"
            "Workflow `.github/workflows/ci.yml` and repo `KingVacua/Orca`.\n",
        )
        self.assertEqual(self.check(), [])

    def test_placeholder_fenced_command_passes(self):
        self.write(
            "README.md",
            "# Docs\n\n"
            "```sh\n"
            "python3 scripts/example.py --site <site> --month YYYY-MM "
            "--email your-email@example.com --dry-run\n"
            "```\n"
            "The report lands in `reports/<YYYY-MM>.md`.\n",
        )
        self.assertEqual(self.check(), [])

    def test_placeholder_inline_command_passes(self):
        self.write(
            "README.md",
            "Run `python3 scripts/example.py --site <site> --month YYYY-MM`.\n",
        )
        self.assertEqual(self.check(), [])

    def test_placeholder_block_still_checks_script_name(self):
        self.write(
            "README.md",
            "```sh\npython3 scripts/missing.py --site <site>\n```\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:2: P42", found[0])
        self.assertIn("scripts/missing.py", found[0])
        self.assertIn("does not exist", found[0])

    def test_placeholder_block_still_checks_flags(self):
        self.write(
            "README.md",
            "```sh\npython3 scripts/example.py --bogus <site>\n```\n",
        )
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:2: P42", found[0])
        self.assertIn("--bogus", found[0])
        self.assertIn("does not accept", found[0])

    def test_missing_script_fails(self):
        self.write("README.md", "Run `python3 scripts/missing.py`.\n")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:1: P42", found[0])
        self.assertIn("script `scripts/missing.py` does not exist", found[0])

    def test_missing_path_fails(self):
        self.write("README.md", "See `docs/missing.md`.\n")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:1: P42", found[0])
        self.assertIn("path `docs/missing.md` does not exist", found[0])

    def test_missing_flag_fails(self):
        self.write("README.md", "Run `python3 scripts/example.py --bogus`.\n")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:1: P42", found[0])
        self.assertIn("flag `--bogus`", found[0])
        self.assertIn("does not accept", found[0])

    def test_missing_workflow_fails(self):
        self.write("README.md", "Workflow `.github/workflows/missing.yml`.\n")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:1: P42", found[0])
        self.assertIn("workflow `.github/workflows/missing.yml` does not exist", found[0])

    def test_missing_repo_fails(self):
        self.write("README.md", "Repo `KingVacua/missing`.\n")
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("README.md:1: P42", found[0])
        self.assertIn("repository `KingVacua/missing` is not in `uptime/repos.txt`", found[0])

    def test_help_flag_passes(self):
        self.write("README.md", "Run `python3 scripts/example.py --help`.\n")
        self.assertEqual(self.check(), [])

    def test_output_path_and_run_artifact_are_skipped(self):
        self.write(
            "README.md",
            "Run `python3 scripts/example.py --markdown reports/new.md`.\n"
            "The workflow writes `reports/new.md` in the run.\n"
            "The workflow uploads `reports/other.md` as an artifact.\n",
        )
        self.assertEqual(self.check(), [])

    def test_other_repo_workflow_is_skipped(self):
        self.write(
            "README.md",
            "`KingVacua/Orca` uses `.github/workflows/other.yml`.\n",
        )
        self.assertEqual(self.check(), [])

    def test_path_about_another_repo_in_context_is_skipped(self):
        self.write(
            "README.md",
            "The working code is in `KingVacua/Orca`.\n"
            "Its `docs/missing.md` lists what is implemented.\n",
        )
        self.assertEqual(self.check(), [])

    def test_missing_docs_are_skipped(self):
        os.remove(os.path.join(self.root, "README.md"))
        self.assertEqual(self.check(), [])

    def write_contract(self):
        self.write(
            "contract/contract.json",
            '{"schema_version": 1, "repos": {"KingVacua/pre-push-audit": {}, "KingVacua/Orca": {}}}',
        )

    def run_clones(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dc.main(
                [
                    self.root,
                    "--repo-name",
                    "KingVacua/pre-push-audit",
                    "--clones",
                    os.path.join(self.root, "clones"),
                ]
            )
        return code, out.getvalue()

    def test_clones_clean_checkout_passes(self):
        self.write_contract()
        self.write("clones/Orca/README.md", "# Orca\n\nSee `docs/guide.md`.\n")
        self.write("clones/Orca/docs/guide.md", "# Guide\n")
        code, output = self.run_clones()
        self.assertEqual(code, 0, output)
        self.assertIn("KingVacua/pre-push-audit: 0 findings", output)
        self.assertIn("KingVacua/Orca: 0 findings", output)

    def test_clones_missing_script_fails(self):
        self.write_contract()
        self.write("clones/Orca/README.md", "Run `python3 scripts/missing.py`.\n")
        code, output = self.run_clones()
        self.assertEqual(code, 1, output)
        self.assertIn("KingVacua/Orca: 1 findings", output)
        self.assertIn(
            "KingVacua/Orca/README.md:1: P42 script `scripts/missing.py` does not exist.",
            output,
        )

    def test_clones_placeholder_example_passes(self):
        self.write_contract()
        self.write("clones/Orca/scripts/example.py", EXAMPLE_SCRIPT)
        self.write(
            "clones/Orca/README.md",
            "```sh\n"
            "python3 scripts/example.py --site <site> --month YYYY-MM --dry-run\n"
            "```\n",
        )
        code, output = self.run_clones()
        self.assertEqual(code, 0, output)
        self.assertIn("KingVacua/Orca: 0 findings", output)

    def test_no_clones_output_has_no_checkout_summary(self):
        self.write("README.md", "See `docs/guide.md`.\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dc.main([self.root, "--repo-name", "KingVacua/pre-push-audit"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(out.getvalue(), "0 findings\n")

    def test_script_exit_codes(self):
        self.write("README.md", "See `docs/guide.md`.\n")
        ok = self.run_script()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("0 findings", ok.stdout)
        self.write("README.md", "See `docs/missing.md`.\n")
        bad = self.run_script()
        self.assertEqual(bad.returncode, 1)
        self.assertIn("README.md:1: P42", bad.stdout)
        self.assertIn("1 findings", bad.stdout)

    def test_check_all_includes_p42(self):
        self.write("README.md", "See `docs/missing.md`.\n")
        rules = {
            finding[2]
            for finding in check_all.check_repo(
                self.root,
                "o/r",
                include_state=False,
                include_freshness=False,
            )
        }
        self.assertIn("P42", rules)

    def test_shipped_docs_pass(self):
        self.assertEqual(dc.check(ROOT, "KingVacua/pre-push-audit"), [])

    def test_checker_workflow_runs_the_doc_check(self):
        with open(
            os.path.join(ROOT, ".github", "workflows", "check-workflows.yml"),
            encoding="utf-8",
        ) as handle:
            workflow = handle.read()
        self.assertIn("python3 scripts/check_doc_commands.py", workflow)


if __name__ == "__main__":
    unittest.main()
