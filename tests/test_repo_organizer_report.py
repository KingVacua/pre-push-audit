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

import organizer_core as core  # noqa: E402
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


class ChangeSinceLastReportTest(unittest.TestCase):
    DAY1 = "2026-12-27"
    DAY2 = "2026-12-28"

    def make_workspace(self, folder):
        app = os.path.join(folder, "app")
        os.makedirs(app)
        make_app(app)
        entry = folder_entry()
        entry["path"] = app
        settings = write_settings(folder, settings_with([entry], master=True))
        reports = os.path.join(folder, "saved")
        return app, settings, reports

    def save(self, settings, reports, today):
        code, lines = capture(
            [
                "--settings",
                settings,
                "--dry-run",
                "--save",
                "--reports-dir",
                reports,
                "--today",
                today,
            ],
            fetch=refuse,
        )
        self.assertEqual(code, 0, lines)
        with open(os.path.join(reports, today + ".md"), encoding="utf-8") as handle:
            markdown = handle.read()
        with open(os.path.join(reports, today + ".json"), encoding="utf-8") as handle:
            data = json.load(handle)
        return lines, markdown, data

    def test_a_finding_that_disappears_is_listed_as_fixed(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            write_text(os.path.join(app, "notes.txt"), "stray\n")
            _lines1, _md1, _data1 = self.save(settings, reports, self.DAY1)
            os.remove(os.path.join(app, "notes.txt"))
            lines2, md2, data2 = self.save(settings, reports, self.DAY2)
        change = data2["change"]
        self.assertEqual(change["earlier_report"], self.DAY1)
        self.assertEqual(change["new"], [])
        self.assertEqual(
            change["fixed"],
            [
                {
                    "repository": REPO,
                    "rule": "top-level file with no clear place",
                    "target": "notes.txt",
                }
            ],
        )
        self.assertEqual(change["still_open"], [])
        self.assertIn("## Change since the last report", md2)
        self.assertIn("Fixed since the last report (1):", md2)
        self.assertIn(
            "- %s: top-level file with no clear place - notes.txt" % REPO, md2
        )
        self.assertIn("New findings: none.", md2)
        self.assertIn("Still open: none.", md2)
        # The existing summary line and report lines are still there.
        self.assertIn(
            "Organizer report: 1 repositories read, 0 switched off, 0 findings in total.",
            md2,
        )
        self.assertIn("## %s (host: folder)" % REPO, md2)
        self.assertIn(
            "  top-level files with no clear place: none", md2
        )
        self.assertIn(
            "Organizer report: 1 repositories read, 0 switched off, 0 findings in total.",
            lines2[-1],
        )

    def test_a_finding_that_appears_is_listed_as_new(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            self.save(settings, reports, self.DAY1)
            write_text(os.path.join(app, "credentials.json"), "{}\n")
            _lines2, md2, data2 = self.save(settings, reports, self.DAY2)
        change = data2["change"]
        self.assertEqual(change["earlier_report"], self.DAY1)
        self.assertEqual(
            change["new"],
            [
                {
                    "repository": REPO,
                    "rule": "top-level file with no clear place",
                    "target": "credentials.json",
                }
            ],
        )
        self.assertEqual(change["fixed"], [])
        self.assertEqual(change["still_open"], [])
        self.assertIn("New findings (1):", md2)
        self.assertIn(
            "- %s: top-level file with no clear place - credentials.json" % REPO,
            md2,
        )
        self.assertIn("Fixed since the last report: none.", md2)

    def test_a_finding_that_stays_is_listed_as_still_open(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            write_text(os.path.join(app, "m-stray.txt"), "stray\n")
            self.save(settings, reports, self.DAY1)
            _lines2, md2, data2 = self.save(settings, reports, self.DAY2)
        change = data2["change"]
        self.assertEqual(
            change["still_open"],
            [
                {
                    "repository": REPO,
                    "rule": "top-level file with no clear place",
                    "target": "m-stray.txt",
                }
            ],
        )
        self.assertEqual(change["new"], [])
        self.assertEqual(change["fixed"], [])
        self.assertIn("Still open (1):", md2)
        self.assertIn(
            "- %s: top-level file with no clear place - m-stray.txt" % REPO, md2
        )

    def test_no_earlier_report_says_so_and_lists_every_finding_as_new(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            write_text(os.path.join(app, "notes.txt"), "stray\n")
            write_text(os.path.join(app, "credentials.json"), "{}\n")
            _lines, md, data = self.save(settings, reports, self.DAY2)
        change = data["change"]
        self.assertIsNone(change["earlier_report"])
        self.assertEqual(
            change["note"],
            "No earlier report exists on main. Every finding is listed as new.",
        )
        self.assertIn(
            "No earlier report exists on main. Every finding is listed as new.", md
        )
        targets = [item["target"] for item in change["new"]]
        self.assertEqual(targets, ["credentials.json", "notes.txt"])
        self.assertEqual(change["fixed"], [])
        self.assertEqual(change["still_open"], [])
        self.assertIn("New findings (2):", md)
        self.assertIn("Fixed since the last report: none.", md)
        self.assertIn("Still open: none.", md)
        # The summary line comes right after the title, as before.
        lines = md.splitlines()
        self.assertEqual(lines[0], "# Repository Organizer report - %s" % self.DAY2)
        self.assertEqual(
            lines[2],
            "Organizer report: 1 repositories read, 0 switched off, 2 findings in total.",
        )
        self.assertEqual(lines[4], "## Change since the last report")

    def test_titled_issue_line_and_old_issue_line_match_the_same_issue(self):
        earlier = core.finding_items(
            REPO, ["  issues with no label: #66, #89"]
        )
        current = core.finding_items(
            REPO,
            [
                '  issues with no label: #66 "Fix the login button" '
                "- [open issue #66](https://github.com/owner/repo/issues/66), "
                "#89 (title was not read) "
                "- [open issue #89](https://github.com/owner/repo/issues/89)"
            ],
        )
        change = core.compare_findings(earlier, current)
        self.assertEqual(change["new"], [])
        self.assertEqual(change["fixed"], [])
        self.assertEqual(
            [core.finding_key(item) for item in change["still_open"]],
            [
                (REPO, "issue with no label", "#66"),
                (REPO, "issue with no label", "#89"),
            ],
        )

    def test_matching_uses_rule_and_target_not_line_position(self):
        with tempfile.TemporaryDirectory() as folder:
            app, settings, reports = self.make_workspace(folder)
            write_text(os.path.join(app, "b.txt"), "stray\n")
            self.save(settings, reports, self.DAY1)
            write_text(os.path.join(app, "a.txt"), "stray\n")
            _lines2, _md2, data2 = self.save(settings, reports, self.DAY2)
        change = data2["change"]
        # b.txt moved from the first top-level finding to the second and is
        # still the same finding; a.txt is new.
        self.assertEqual(
            change["still_open"],
            [
                {
                    "repository": REPO,
                    "rule": "top-level file with no clear place",
                    "target": "b.txt",
                }
            ],
        )
        self.assertEqual(
            [item["target"] for item in change["new"]], ["a.txt"]
        )
        self.assertEqual(change["fixed"], [])

    def test_compare_findings_ignores_list_order_and_keeps_issue_numbers(self):
        earlier = core.finding_items(
            REPO,
            [
                "  issues with no label: #66, #89",
                '  quiet issues (30 days or more): #12 "old title" last updated 2026-11-01 (57 days)',
            ],
        )
        current = core.finding_items(
            REPO,
            [
                '  quiet issues (30 days or more): #12 "new title" last updated 2026-11-20 (38 days)',
                "  issues with no label: #89, #66",
            ],
        )
        change = core.compare_findings(earlier, current)
        self.assertEqual(change["new"], [])
        self.assertEqual(change["fixed"], [])
        self.assertEqual(
            [core.finding_key(item) for item in change["still_open"]],
            [
                (REPO, "issue with no label", "#66"),
                (REPO, "issue with no label", "#89"),
                (REPO, "quiet issue", "#12"),
            ],
        )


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
