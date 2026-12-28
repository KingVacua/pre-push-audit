"""Tests for the Repository Organizer folder host, adapters and guard (P91)."""

import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import organizer_core as core  # noqa: E402
import repo_organizer as organizer  # noqa: E402

TODAY = "2026-12-24"
REPO = "local/demo"


def capture(argv, fetch=None):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = organizer.main(argv, fetch=fetch, environ={})
    return code, buffer.getvalue().splitlines()


def refuse(_url, _token, optional=False):
    raise AssertionError("the folder host and guard must not call the network")


def write_text(path, text):
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_settings(folder, data):
    path = os.path.join(folder, "organizer.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    return path


def folder_entry(repo=REPO, path="", enabled=True, **extra):
    entry = {"repository": repo, "enabled": enabled, "host": "folder", "path": path}
    entry.update(extra)
    return entry


def settings_with(entries, master=True):
    return {"schema_version": 1, "enabled": master, "repositories": entries}


def make_clean_folder(folder):
    write_text(
        os.path.join(folder, "README.md"),
        "# Demo App\n\nThis app does one clear thing for its users in one place.\n\n"
        "## How to run\n\nRun `make test` to start the app and check the result.\n",
    )
    write_text(os.path.join(folder, "LICENSE"), "MIT License\n")
    write_text(os.path.join(folder, "pyproject.toml"), "[project]\nname = \"demo\"\n")
    write_text(os.path.join(folder, ".github", "ISSUE_TEMPLATE", "bug.md"), "name: bug\n")
    write_text(os.path.join(folder, ".github", "PULL_REQUEST_TEMPLATE.md"), "Thanks.\n")


def make_messy_folder(folder):
    write_text(os.path.join(folder, "README.md"), "# Hi\n")
    write_text(os.path.join(folder, "Makefile"), "test:\n\ttrue\n")
    write_text(os.path.join(folder, "notes.txt"), "some notes\n")
    write_text(os.path.join(folder, "helper.py"), "print('hi')\n")


def github_fetch():
    def fetch(url, token, optional=False):
        if url.endswith("/repos/KingVacua/demo"):
            return {"default_branch": "main"}
        if "/labels?" in url:
            return [
                {"name": name}
                for name in ("bug", "enhancement", "documentation", "question", "help wanted", "good first issue")
            ]
        if "/issues?" in url or "/branches?" in url:
            return []
        if "/contents/.github/ISSUE_TEMPLATE" in url or "/contents/.github/PULL_REQUEST_TEMPLATE.md" in url:
            return {"encoding": "base64", "content": base64.b64encode(b"x").decode("ascii")}
        if "/contents/" in url:
            return [
                {"name": "README.md", "type": "file"},
                {"name": "LICENSE", "type": "file"},
                {"name": "scripts", "type": "dir"},
            ]
        if url.endswith("/readme"):
            return {
                "encoding": "base64",
                "content": base64.b64encode(
                    b"# Demo App\n\nThis app does one clear thing.\n\n## How to run\n\nRun `make test` to start it.\n"
                ).decode("ascii"),
            }
        raise AssertionError("unexpected URL %s" % url)

    return fetch


class FolderHostTest(unittest.TestCase):
    def test_clean_folder_report_has_no_network_and_plain_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            app = os.path.join(folder, "app")
            os.makedirs(app)
            make_clean_folder(app)
            path = write_settings(
                folder, settings_with([folder_entry(path=app)], master=True)
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0, lines)
        text = "\n".join(lines)
        self.assertIn("%s: on - dry run report; no changes written." % REPO, lines)
        self.assertIn("  host: folder", lines)
        self.assertIn("labels to add: none", text)
        self.assertIn("issues with no label: none", text)
        self.assertIn("quiet issues (30 days or more): none", text)
        self.assertIn("quiet branches (30 days or more): none", text)
        self.assertIn("missing templates: none", text)
        self.assertIn("missing plain README: no", text)
        self.assertIn("README how to run section: present", text)
        self.assertIn("top-level files with no clear place: none", text)

    def test_messy_folder_reports_thin_readme_templates_and_stray_files(self):
        with tempfile.TemporaryDirectory() as folder:
            app = os.path.join(folder, "app")
            os.makedirs(app)
            make_messy_folder(app)
            path = write_settings(
                folder, settings_with([folder_entry(path=app)], master=True)
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0, lines)
        text = "\n".join(lines)
        self.assertIn("missing templates: issue template, pull request template", text)
        self.assertIn(
            "missing plain README: yes (README does not say what it does and how to run it)",
            text,
        )
        self.assertIn("README how to run section: missing", text)
        self.assertIn("top-level files with no clear place: helper.py, notes.txt", text)
        self.assertNotIn("Makefile", text)

    def test_folder_report_has_same_shape_as_github_report(self):
        with tempfile.TemporaryDirectory() as folder:
            app = os.path.join(folder, "app")
            os.makedirs(app)
            make_clean_folder(app)
            path = write_settings(
                folder, settings_with([folder_entry(path=app)], master=True)
            )
            folder_code, folder_lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
            gh_path = write_settings(
                tempfile.mkdtemp(dir=folder),
                settings_with(
                    [{"repository": "KingVacua/demo", "enabled": True, "host": "github"}],
                    master=True,
                ),
            )
            gh_code, gh_lines = capture(
                ["--settings", gh_path, "--dry-run", "--today", TODAY],
                fetch=github_fetch(),
            )
        self.assertEqual(folder_code, 0, folder_lines)
        self.assertEqual(gh_code, 0, gh_lines)
        self.assertIn("  host: folder", folder_lines)
        self.assertIn("  host: github", gh_lines)

        def shape(lines):
            return [line.split(":", 1)[0] for line in lines[1:]]

        self.assertEqual(shape(folder_lines), shape(gh_lines))
        shared = [
            "  missing templates: none",
            "  missing plain README: no",
            "  README how to run section: present",
            "  top-level files with no clear place: none",
        ]
        for line in shared:
            self.assertIn(line, folder_lines)
            self.assertIn(line, gh_lines)

    def test_missing_folder_is_refused_with_one_plain_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(
                folder,
                settings_with([folder_entry(path=os.path.join(folder, "missing"))], master=True),
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Repository Organizer: "), lines)
        self.assertIn("does not exist or is not a folder", lines[0])
        self.assertNotIn("Traceback", lines[0])

    def test_folder_host_needs_a_path(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = {"repository": REPO, "enabled": True, "host": "folder"}
            path = write_settings(folder, settings_with([entry], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("needs a folder path", lines[0])

    def test_core_reads_no_network(self):
        with tempfile.TemporaryDirectory() as folder:
            make_clean_folder(folder)
            facts = core.read_folder_facts(folder)
        self.assertEqual(facts["readme_state"], "ok")
        self.assertTrue(facts["how_to_run"])
        self.assertEqual(facts["templates_missing"], [])
        self.assertEqual(facts["top_level_unclear"], [])


class AgentsAllowListTest(unittest.TestCase):
    def test_agents_md_at_repository_root_is_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            app = os.path.join(folder, "app")
            os.makedirs(app)
            make_clean_folder(app)
            write_text(os.path.join(app, "AGENTS.md"), "# AGENTS.md\n\nRules.\n")
            facts = core.read_folder_facts(app)
            path = write_settings(
                folder, settings_with([folder_entry(path=app)], master=True)
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0, lines)
        self.assertEqual(facts["top_level_unclear"], [])
        text = "\n".join(lines)
        self.assertIn("top-level files with no clear place: none", text)
        self.assertNotIn("AGENTS.md", text)

    def test_agents_md_in_subfolder_is_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            app = os.path.join(folder, "app")
            os.makedirs(app)
            make_clean_folder(app)
            write_text(os.path.join(app, "docs", "AGENTS.md"), "# AGENTS.md\n\nRules.\n")
            facts = core.read_folder_facts(app)
            path = write_settings(
                folder, settings_with([folder_entry(path=app)], master=True)
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0, lines)
        self.assertEqual(facts["top_level_unclear"], [])
        text = "\n".join(lines)
        self.assertIn("top-level files with no clear place: none", text)
        self.assertNotIn("AGENTS.md", text)

    def test_real_problem_files_are_still_flagged(self):
        with tempfile.TemporaryDirectory() as folder:
            app = os.path.join(folder, "app")
            os.makedirs(app)
            make_clean_folder(app)
            write_text(os.path.join(app, "AGENTS.md"), "# AGENTS.md\n\nRules.\n")
            write_text(os.path.join(app, ".README.md.swp"), "swap\n")
            write_text(os.path.join(app, "credentials.json"), "{}\n")
            facts = core.read_folder_facts(app)
            path = write_settings(
                folder, settings_with([folder_entry(path=app)], master=True)
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0, lines)
        self.assertEqual(facts["top_level_unclear"], [".README.md.swp", "credentials.json"])
        text = "\n".join(lines)
        self.assertIn(
            "top-level files with no clear place: .README.md.swp, credentials.json",
            text,
        )
        self.assertNotIn("AGENTS.md", text)


class HostSettingTest(unittest.TestCase):
    def test_unknown_host_is_refused_with_one_plain_line(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = {"repository": "KingVacua/demo", "enabled": True, "host": "gitlab"}
            path = write_settings(folder, settings_with([entry], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Repository Organizer: "), lines)
        self.assertIn("host 'gitlab' is not known; use github or folder", lines[0])

    def test_missing_host_defaults_to_github(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = {"repository": "KingVacua/demo", "enabled": False}
            path = write_settings(folder, settings_with([entry], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines, ["KingVacua/demo: off - repository switch is off; nothing to do."])


class WatchedGuardTest(unittest.TestCase):
    def test_watched_repository_without_settings_entry_prints_one_plain_line(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = {"repository": "KingVacua/listed", "enabled": False, "host": "github"}
            path = write_settings(folder, settings_with([entry], master=True))
            watched = os.path.join(folder, "repos.txt")
            write_text(
                watched,
                "# watched\nKingVacua/listed\nKingVacua/watched-new\n",
            )
            code, lines = capture(
                [
                    "--settings",
                    path,
                    "--watched",
                    watched,
                    "--dry-run",
                    "--today",
                    TODAY,
                ],
                fetch=refuse,
            )
        self.assertEqual(code, 0, lines)
        self.assertIn("KingVacua/listed: off - repository switch is off; nothing to do.", lines)
        guard = [
            line
            for line in lines
            if line.startswith("KingVacua/watched-new: not listed for the organizer")
        ]
        self.assertEqual(len(guard), 1, lines)
        self.assertIn("add an entry to the organizer settings", guard[0])
        self.assertFalse(any(line.startswith("KingVacua/listed: not listed") for line in lines))

    def test_guard_line_appears_even_when_master_switch_is_off(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_with([], master=False))
            watched = os.path.join(folder, "repos.txt")
            write_text(watched, "KingVacua/new-repo\n")
            code, lines = capture(
                [
                    "--settings",
                    path,
                    "--watched",
                    watched,
                    "--dry-run",
                    "--today",
                    TODAY,
                ],
                fetch=refuse,
            )
        self.assertEqual(code, 0, lines)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("KingVacua/new-repo: not listed for the organizer", lines[0])


if __name__ == "__main__":
    unittest.main()
