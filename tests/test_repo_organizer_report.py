"""Tests for the Repository Organizer saved daily report and workflow (P92)."""

import contextlib
import datetime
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

REPO = "local/demo"


def refuse(_url, _token, optional=False):
    raise AssertionError("the folder host and report must not call the network")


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


def settings_with(entries, master=True):
    return {"schema_version": 1, "enabled": master, "repositories": entries}


def folder_entry(enabled=True, path=""):
    return {
        "repository": REPO,
        "enabled": enabled,
        "host": "folder",
        "path": path,
    }


def make_app(folder):
    write_text(
        os.path.join(folder, "README.md"),
        "# Demo App\n\nThis app does one clear thing for its users in one place.\n\n"
        "## How to run\n\nRun `make test` to start the app and check the result.\n",
    )
    write_text(os.path.join(folder, "LICENSE"), "MIT License\n")
    write_text(os.path.join(folder, "pyproject.toml"), "[project]\nname = \"demo\"\n")
    write_text(os.path.join(folder, ".github", "ISSUE_TEMPLATE", "bug.md"), "name: bug\n")
    write_text(os.path.join(folder, ".github", "PULL_REQUEST_TEMPLATE.md"), "Thanks.\n")


def snapshot(folder):
    result = {}
    for base, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                result[os.path.relpath(path, folder)] = handle.read()
    return result


def capture(argv, fetch=None):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = organizer.main(argv, fetch=fetch, environ={})
    return code, buffer.getvalue().splitlines()


class SaveReportTest(unittest.TestCase):
    def make_workspace(self, folder):
        app = os.path.join(folder, "app")
        os.makedirs(app)
        make_app(app)
        entry = folder_entry()
        entry["path"] = app
        settings = write_settings(folder, settings_with([entry], master=True))
        reports = os.path.join(folder, "saved")
        return app, settings, reports

    def test_save_writes_both_files_with_todays_date_and_json_parses(self):
        with tempfile.TemporaryDirectory() as folder:
            _app, settings, reports = self.make_workspace(folder)
            code, lines = capture(
                ["--settings", settings, "--dry-run", "--save", "--reports-dir", reports],
                fetch=refuse,
            )
            today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            md_path = os.path.join(reports, today + ".md")
            json_path = os.path.join(reports, today + ".json")
            self.assertTrue(os.path.isfile(md_path), lines)
            self.assertTrue(os.path.isfile(json_path), lines)
            with open(md_path, encoding="utf-8") as handle:
                markdown = handle.read()
            with open(json_path, encoding="utf-8") as handle:
                data = json.load(handle)
        self.assertEqual(code, 0, lines)
        self.assertIn("# Repository Organizer report - %s" % today, markdown)
        self.assertIn("## %s (host: folder)" % REPO, markdown)
        self.assertIn("%s: on - dry run report; no changes written." % REPO, markdown)
        self.assertEqual(data["date"], today)
        self.assertEqual(data["repositories"][0]["repository"], REPO)
        self.assertEqual(data["repositories"][0]["host"], "folder")
        self.assertEqual(data["summary"]["repositories_read"], 1)
        self.assertEqual(data["summary"]["repositories_off"], 0)
        self.assertIn(
            "Organizer report: 1 repositories read, 0 switched off,",
            lines[-1],
        )

    def test_dry_run_save_still_touches_no_repository(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            before_app = snapshot(app)
            before_settings = snapshot(folder)
            result = subprocess.run(
                [
                    sys.executable,
                    os.path.join(SCRIPTS, "repo_organizer.py"),
                    "--settings",
                    settings,
                    "--dry-run",
                    "--save",
                    "--reports-dir",
                    reports,
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            after_app = snapshot(app)
            saved = sorted(os.listdir(reports)) if os.path.isdir(reports) else []
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(after_app, before_app)
        self.assertEqual(len(saved), 2, saved)
        for rel in before_settings:
            self.assertNotIn(rel, before_app)

    def test_second_run_same_day_replaces_the_days_file(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            code1, lines1 = capture(
                ["--settings", settings, "--dry-run", "--save", "--reports-dir", reports],
                fetch=refuse,
            )
            with open(settings, "w", encoding="utf-8") as handle:
                json.dump(
                    settings_with([folder_entry(enabled=False, path=app)], master=True),
                    handle,
                )
            code2, lines2 = capture(
                ["--settings", settings, "--dry-run", "--save", "--reports-dir", reports],
                fetch=refuse,
            )
            names = sorted(os.listdir(reports))
            today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            with open(os.path.join(reports, today + ".json"), encoding="utf-8") as handle:
                data = json.load(handle)
        self.assertEqual(code1, 0, lines1)
        self.assertEqual(code2, 0, lines2)
        self.assertEqual(names, [today + ".json", today + ".md"])
        self.assertEqual(data["date"], today)
        self.assertEqual(data["summary"]["repositories_read"], 0)
        self.assertEqual(data["summary"]["repositories_off"], 1)
        self.assertEqual(data["repositories"][0]["state"], "off")
        self.assertNotIn("on - dry run report", data["repositories"][0]["lines"][0])


class WorkflowRulesTest(unittest.TestCase):
    WORKFLOW = os.path.join(ROOT, ".github", "workflows", "organizer-report.yml")

    def test_workflow_runs_daily_and_opens_a_pull_request_without_main_push(self):
        self.assertTrue(os.path.isfile(self.WORKFLOW))
        with open(self.WORKFLOW, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("cron: '07 12 * * *'", text)
        self.assertIn("python3 scripts/repo_organizer.py --dry-run --save", text)
        self.assertIn("gh pr create", text)
        self.assertNotIn("HEAD:main", text)
        self.assertNotIn("origin main", text)

    def test_workflow_prints_the_report_error_when_the_report_command_fails(self):
        with open(self.WORKFLOW, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(
            'if ! output="$(python3 scripts/repo_organizer.py --dry-run --save)"; then',
            text,
        )
        self.assertIn('printf \'%s\\n\' "$output"', text)

    def test_workflow_file_passes_the_repo_workflow_rules(self):
        commands = [
            ("check_workflows.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_state.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_yaml.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_permissions.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_timeouts.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_git.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_shell.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_arguments.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_workflow_paths.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("check_scheduled_concurrency.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("schedule_map.py", [".", "--repo-name", "KingVacua/pre-push-audit"]),
            ("operations_check.py", ["--root", "."]),
        ]
        for script, args in commands:
            result = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, script)] + args,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(
                result.returncode,
                0,
                "%s failed:\n%s\n%s" % (script, result.stdout, result.stderr),
            )


if __name__ == "__main__":
    unittest.main()
