"""Tests for the Repository Organizer switch and dry-run report (P90)."""

import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import repo_organizer as organizer  # noqa: E402

SETTINGS = os.path.join(ROOT, "config", "organizer.json")
REPOS_TXT = os.path.join(ROOT, "uptime", "repos.txt")
TODAY = "2026-12-24"
REPO = "KingVacua/demo"


def capture(argv, fetch=None):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = organizer.main(argv, fetch=fetch, environ={})
    return code, buffer.getvalue().splitlines()


def refuse(_url, _token, optional=False):
    raise AssertionError("an off repository must not call the API")


def write_settings(folder, data):
    path = os.path.join(folder, "organizer.json")
    with open(path, "w", encoding="utf-8") as handle:
        if isinstance(data, str):
            handle.write(data)
        else:
            json.dump(data, handle)
    return path


def settings_for(repos, master=True):
    return {
        "schema_version": 1,
        "enabled": master,
        "repositories": [
            {"repository": name, "enabled": enabled} for name, enabled in repos
        ],
    }


def good_fetch(calls=None):
    def fetch(url, token, optional=False):
        if calls is not None:
            calls.append((url, token))
        if url.endswith("/repos/%s" % REPO):
            return {"default_branch": "main"}
        if "/labels?" in url:
            return [{"name": name} for name in organizer.DEFAULT_LABELS]
        if "/issues?" in url:
            return []
        if "/branches?" in url:
            return [{"name": "main"}]
        if "/contents/" in url or url.endswith("/readme"):
            content = base64.b64encode(
                b"# Demo\n\nThis tool does one thing for the repository. Run make test to start it and check the result.\n"
            ).decode("ascii")
            return {"encoding": "base64", "content": content}
        raise AssertionError("unexpected URL %s" % url)

    return fetch


class ShippedSettingsTest(unittest.TestCase):
    def test_shipped_settings_turn_on_only_the_pilot_and_second_repository(self):
        with open(SETTINGS, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertIs(data["enabled"], True)
        self.assertEqual(data["schema_version"], 1)
        names = [entry["repository"] for entry in data["repositories"]]
        with open(REPOS_TXT, encoding="utf-8") as handle:
            listed = [
                line.strip()
                for line in handle
                if line.strip() and not line.startswith("#")
            ]
        self.assertEqual(names, listed)
        on = [entry["repository"] for entry in data["repositories"] if entry["enabled"]]
        self.assertEqual(on, ["KingVacua/db-hygiene-audit", "KingVacua/pre-push-audit"])

    def test_docs_file_exists_and_readme_links_it(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "REPOSITORY-ORGANIZER.md")))
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("[docs/REPOSITORY-ORGANIZER.md](docs/REPOSITORY-ORGANIZER.md)", text)
        self.assertIn("scripts/repo_organizer.py", text)
        self.assertIn("config/organizer.json", text)


class MissingSettingsTest(unittest.TestCase):
    def test_missing_settings_file_means_off(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = os.path.join(folder, "nope.json")
            code, lines = capture(
                ["--settings", missing, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        self.assertIn("settings file not found", lines[0])
        self.assertIn("off for every repository", lines[0])


class OffTest(unittest.TestCase):
    def test_master_off_prints_one_off_line_per_repository_and_does_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(
                folder,
                settings_for([("KingVacua/one", True), ("KingVacua/two", True)], master=False),
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 2)
        self.assertIn("KingVacua/one: off - master switch is off; nothing to do.", lines)
        self.assertIn("KingVacua/two: off - master switch is off; nothing to do.", lines)
        self.assertFalse(any("labels to add" in line for line in lines))

    def test_repo_off_prints_one_line_and_does_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(
                folder, settings_for([("KingVacua/one", False)], master=True)
            )
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["KingVacua/one: off - repository switch is off; nothing to do."])

    def test_master_on_repo_off_does_not_read_the_repository(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(
                folder,
                settings_for([(REPO, False), ("KingVacua/other", True)], master=True),
            )
            calls = []

            def fetch(url, token, optional=False):
                calls.append(url)
                self.assertIn("KingVacua/other", url)
                if url.endswith("/repos/KingVacua/other"):
                    return {"default_branch": "main"}
                if "/labels?" in url:
                    return []
                if "/issues?" in url or "/branches?" in url:
                    return []
                return None

            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=fetch
            )
        self.assertEqual(code, 0)
        self.assertIn("%s: off - repository switch is off; nothing to do." % REPO, lines)
        self.assertTrue(any(line.startswith("KingVacua/other: on - dry run report") for line in lines))
        self.assertTrue(all("KingVacua/other" in url for url in calls))


class OnReportTest(unittest.TestCase):
    def test_on_repository_prints_the_plain_report_lines(self):
        def fetch(url, token, optional=False):
            if url.endswith("/repos/%s" % REPO):
                return {"default_branch": "main"}
            if "/labels?" in url:
                return [{"name": "bug"}, {"name": "documentation"}]
            if "/issues?" in url:
                return [
                    {
                        "number": 4,
                        "title": "New issue with no label",
                        "labels": [],
                        "updated_at": "2026-12-20T10:00:00Z",
                    },
                    {
                        "number": 2,
                        "title": "Old bug",
                        "labels": [{"name": "bug"}],
                        "updated_at": "2026-11-01T10:00:00Z",
                    },
                    {
                        "number": 9,
                        "title": "A pull request",
                        "labels": [],
                        "updated_at": "2026-10-01T10:00:00Z",
                        "pull_request": {"url": "https://example.invalid/pr/9"},
                    },
                    {
                        "number": 7,
                        "title": "Exactly 30 days quiet",
                        "labels": [{"name": "bug"}],
                        "updated_at": "2026-11-24T10:00:00Z",
                    },
                    {
                        "number": 8,
                        "title": "Only 29 days quiet",
                        "labels": [{"name": "bug"}],
                        "updated_at": "2026-11-25T10:00:00Z",
                    },
                ]
            if "/branches?" in url:
                return [
                    {"name": "main"},
                    {"name": "feature/old"},
                    {"name": "feature/new"},
                ]
            if "/commits?sha=feature%2Fold&per_page=1" in url:
                return [{"commit": {"committer": {"date": "2026-10-01T10:00:00Z"}}}]
            if "/commits?sha=feature%2Fnew&per_page=1" in url:
                return [{"commit": {"committer": {"date": "2026-12-01T10:00:00Z"}}}]
            if "/contents/.github/PULL_REQUEST_TEMPLATE.md" in url:
                return {"encoding": "base64", "content": base64.b64encode(b"x").decode("ascii")}
            if "/contents/" in url or url.endswith("/readme"):
                return None
            raise AssertionError("unexpected URL %s" % url)

        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([(REPO, True)], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=fetch
            )
        self.assertEqual(code, 0, lines)
        text = "\n".join(lines)
        self.assertIn("%s: on - dry run report; no changes written." % REPO, lines)
        self.assertIn(
            "labels to add: enhancement, question, help wanted, good first issue", text
        )
        self.assertNotIn("labels to add: bug", text)
        self.assertIn("issues with no label: #4", text)
        self.assertNotIn("#9", text)
        self.assertIn('quiet issues (30 days or more): #2 "Old bug" last updated 2026-11-01 (53 days)', text)
        self.assertIn('#7 "Exactly 30 days quiet" last updated 2026-11-24 (30 days)', text)
        self.assertNotIn("Only 29 days quiet", text)
        self.assertIn("quiet branches (30 days or more): feature/old last commit 2026-10-01 (84 days)", text)
        self.assertNotIn("feature/new", text)
        self.assertIn("missing templates: issue template", text)
        self.assertNotIn("pull request template", text)
        self.assertIn("missing plain README: yes (no README found)", text)

    def test_branch_names_with_slashes_are_url_encoded(self):
        seen = []

        def fetch(url, token, optional=False):
            seen.append(url)
            if url.endswith("/repos/%s" % REPO):
                return {"default_branch": "main"}
            if "/labels?" in url:
                return [{"name": name} for name in organizer.DEFAULT_LABELS]
            if "/issues?" in url:
                return []
            if "/branches?" in url:
                return [{"name": "main"}, {"name": "fix/old#1+2"}]
            if "/commits?sha=fix%2Fold%231%2B2&per_page=1" in url:
                return [{"commit": {"committer": {"date": "2026-10-01T10:00:00Z"}}}]
            if "/contents/" in url or url.endswith("/readme"):
                return None
            raise AssertionError("unexpected URL %s" % url)

        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([(REPO, True)], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=fetch
            )
        self.assertEqual(code, 0, lines)
        self.assertIn("fix/old#1+2", "\n".join(lines))
        self.assertTrue(
            any("/commits?sha=fix%2Fold%231%2B2&per_page=1" in url for url in seen)
        )

    def test_clean_repository_reports_none_for_every_item(self):
        calls = []
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([(REPO, True)], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY],
                fetch=good_fetch(calls),
            )
        self.assertEqual(code, 0, lines)
        text = "\n".join(lines)
        self.assertIn("labels to add: none", text)
        self.assertIn("issues with no label: none", text)
        self.assertIn("quiet issues (30 days or more): none", text)
        self.assertIn("quiet branches (30 days or more): none", text)
        self.assertIn("missing templates: none", text)
        self.assertIn("missing plain README: no", text)
        self.assertTrue(all("/repos/%s" % REPO in url for url, _token in calls))

    def test_readme_without_run_steps_is_not_plain(self):
        def fetch(url, token, optional=False):
            if url.endswith("/repos/%s" % REPO):
                return {"default_branch": "main"}
            if "/labels?" in url:
                return [{"name": name} for name in organizer.DEFAULT_LABELS]
            if "/issues?" in url or "/branches?" in url:
                return []
            if "/contents/" in url:
                return {"encoding": "base64", "content": base64.b64encode(b"x").decode("ascii")}
            if url.endswith("/readme"):
                return {"encoding": "base64", "content": base64.b64encode(b"Short README.").decode("ascii")}
            raise AssertionError("unexpected URL %s" % url)

        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([(REPO, True)], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=fetch
            )
        self.assertEqual(code, 0, lines)
        self.assertIn(
            "missing plain README: yes (README does not say what it does and how to run it)",
            "\n".join(lines),
        )

    def test_token_is_passed_when_present(self):
        calls = []
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([(REPO, True)], master=True))
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = organizer.main(
                    ["--settings", path, "--dry-run", "--today", TODAY],
                    fetch=good_fetch(calls),
                    environ={"GITHUB_TOKEN": "fake-token"},
                )
        self.assertEqual(code, 0)
        self.assertTrue(calls)
        self.assertTrue(all(token == "fake-token" for _url, token in calls))

    def test_api_error_is_one_plain_line_and_exit_2(self):
        def fetch(url, token, optional=False):
            raise organizer.OrganizerError("GET %s returned HTTP 500." % url)

        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([(REPO, True)], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=fetch
            )
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Repository Organizer: "))
        self.assertIn("HTTP 500", lines[0])
        self.assertNotIn("Traceback", lines[0])


class BadSettingsTest(unittest.TestCase):
    def assert_refused(self, data, needle):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, data)
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", TODAY], fetch=refuse
            )
        self.assertEqual(code, 2, lines)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Repository Organizer: "), lines)
        self.assertIn(needle, lines[0])

    def test_bad_json_is_refused(self):
        self.assert_refused("{not json", "not valid JSON")

    def test_top_level_must_be_object(self):
        self.assert_refused([], "must be a JSON object")

    def test_wrong_schema_version_is_refused(self):
        self.assert_refused(
            {"schema_version": 2, "enabled": False, "repositories": []},
            "schema_version must be 1",
        )

    def test_missing_master_switch_is_refused(self):
        self.assert_refused(
            {"schema_version": 1, "repositories": []}, "master enabled switch"
        )

    def test_master_switch_must_be_bool(self):
        self.assert_refused(
            {"schema_version": 1, "enabled": "yes", "repositories": []},
            "must be true or false",
        )

    def test_repositories_must_be_list(self):
        self.assert_refused(
            {"schema_version": 1, "enabled": True, "repositories": {}},
            "repositories list",
        )

    def test_repository_switch_must_be_bool(self):
        self.assert_refused(
            settings_for([("KingVacua/demo", "yes")], master=True),
            "must be true or false",
        )

    def test_missing_repository_switch_is_refused(self):
        self.assert_refused(
            {
                "schema_version": 1,
                "enabled": True,
                "repositories": [{"repository": "KingVacua/demo"}],
            },
            "must have an enabled switch",
        )

    def test_bad_repository_name_is_refused(self):
        self.assert_refused(
            settings_for([("not a repo", True)], master=True), "must be owner/name"
        )

    def test_duplicate_repository_is_refused(self):
        self.assert_refused(
            settings_for([("KingVacua/demo", False), ("KingVacua/demo", True)], master=True),
            "more than once",
        )

    def test_unknown_top_key_is_refused(self):
        self.assert_refused(
            {
                "schema_version": 1,
                "enabled": False,
                "repositories": [],
                "extra": True,
            },
            "unknown keys: extra",
        )

    def test_unknown_repository_key_is_refused(self):
        self.assert_refused(
            {
                "schema_version": 1,
                "enabled": False,
                "repositories": [{"repository": "KingVacua/demo", "enabled": False, "x": 1}],
            },
            "unknown keys: x",
        )

    def test_bad_today_value_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([], master=True))
            code, lines = capture(
                ["--settings", path, "--dry-run", "--today", "24-12-2026"], fetch=refuse
            )
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertIn("--today must be YYYY-MM-DD", lines[0])


class DryRunWriteTest(unittest.TestCase):
    def test_dry_run_writes_nothing_and_leaves_the_repository_unchanged(self):
        def snapshot(folder):
            result = {}
            for base, _dirs, files in os.walk(folder):
                for name in files:
                    path = os.path.join(base, name)
                    with open(path, "rb") as handle:
                        result[os.path.relpath(path, folder)] = handle.read()
            return result

        before_repo = snapshot(ROOT)
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, settings_for([("KingVacua/demo", False)], master=False))
            before = snapshot(folder)
            result = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "repo_organizer.py"), "--settings", path, "--dry-run", "--today", TODAY],
                capture_output=True,
                text=True,
                timeout=60,
            )
            after = snapshot(folder)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("KingVacua/demo: off - master switch is off; nothing to do.", result.stdout)
        self.assertEqual(after, before)
        self.assertEqual(snapshot(ROOT), before_repo)


if __name__ == "__main__":
    unittest.main()
