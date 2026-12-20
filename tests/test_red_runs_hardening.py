"""Adversarial tests for scripts/red_runs.py and scripts/quota_failure.py."""

import ast
import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import quota_failure  # noqa: E402
import red_runs  # noqa: E402

NOW = dt.datetime(2026, 12, 17, 10, 37, 6, tzinfo=dt.timezone.utc)
MAIN_SHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_SHA = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
K39_LOG = (
    "roles.json: member 'dependabot[bot]' is not listed (missing role)\n"
    "Process completed with exit code 1.\n"
)
NEW_LOG = "Error: brand new check failed in widget parser\nProcess completed with exit code 1.\n"


def make_run(run_id, conclusion="failure", status="completed", created_at="2026-12-16T10:00:00Z", **extra):
    run = {
        "id": run_id,
        "name": "ci",
        "path": ".github/workflows/ci.yml",
        "event": "push",
        "head_branch": "work-branch",
        "head_sha": OTHER_SHA,
        "status": status,
        "conclusion": conclusion,
        "created_at": created_at,
        "html_url": "https://github.com/KingVacua/example/actions/runs/%s" % run_id,
    }
    run.update(extra)
    return run


def make_repo(repo, runs=None, main_head=MAIN_SHA, jobs=None, logs=None, annotations=None, **extra):
    data = {
        "repo": repo,
        "main_head": main_head,
        "runs": [make_run(7001)] if runs is None else runs,
        "jobs": {"7001": [{"id": 9701, "name": "checks", "conclusion": "failure"}]} if jobs is None else jobs,
        "logs": {"9701": K39_LOG} if logs is None else logs,
    }
    if annotations is not None:
        data["annotations"] = annotations
    data.update(extra)
    return data


class RedRunsHarness(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.counter = 0

    def path(self, name):
        return os.path.join(self.temp.name, name)

    def make_fixture(self, repos, issues_marker=None, raw_files=None):
        self.counter += 1
        folder = self.path("fixture-%d" % self.counter)
        os.makedirs(os.path.join(folder, "runs"))
        with open(os.path.join(folder, "repos.txt"), "w", encoding="utf-8") as handle:
            for repo in repos:
                handle.write(repo + "\n")
        for repo, data in repos.items():
            if data is None and raw_files and repo in raw_files:
                continue
            filename = os.path.join(folder, "runs", repo.replace("/", "__") + ".json")
            if raw_files and repo in raw_files:
                value = raw_files[repo]
                if isinstance(value, bytes):
                    with open(filename, "wb") as handle:
                        handle.write(value)
                elif value == "<dir>":
                    os.makedirs(filename)
                else:
                    with open(filename, "w", encoding="utf-8") as handle:
                        handle.write(value)
            elif isinstance(data, str):
                with open(filename, "w", encoding="utf-8") as handle:
                    handle.write(data)
            elif data is not None:
                with open(filename, "w", encoding="utf-8") as handle:
                    json.dump(data, handle)
        if issues_marker is not None:
            issues_path = os.path.join(folder, "issues.json")
            if issues_marker == "<dir>":
                os.makedirs(issues_path)
            elif isinstance(issues_marker, bytes):
                with open(issues_path, "wb") as handle:
                    handle.write(issues_marker)
            elif isinstance(issues_marker, str):
                with open(issues_path, "w", encoding="utf-8") as handle:
                    handle.write(issues_marker)
            else:
                with open(issues_path, "w", encoding="utf-8") as handle:
                    json.dump(issues_marker, handle)
        return folder

    def invoke(self, fixture, extra=None, now=NOW, repos_file=None):
        args = [
            "--fixture",
            fixture,
            "--repos-file",
            repos_file or os.path.join(fixture, "repos.txt"),
            "--days",
            "7",
        ] + list(extra or [])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = red_runs.main(args, now=now)
        return code, out.getvalue(), err.getvalue()

    def subprocess_cli(self, args, env=None):
        run_env = dict(os.environ)
        run_env["PYTHONDONTWRITEBYTECODE"] = "1"
        run_env.update(env or {})
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "red_runs.py")] + list(args),
            cwd=self.temp.name,
            env=run_env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def snapshot(self, folder):
        result = {}
        for root, dirs, files in os.walk(folder):
            for name in sorted(dirs):
                full = os.path.join(root, name)
                result[os.path.relpath(full, folder) + "/"] = ("dir", os.stat(full).st_mtime_ns)
            for name in sorted(files):
                full = os.path.join(root, name)
                with open(full, "rb") as handle:
                    body = handle.read()
                result[os.path.relpath(full, folder)] = (body, os.stat(full).st_mtime_ns)
        return result

    def assert_plain_error(self, text, output_paths=()):
        lines = text.splitlines()
        self.assertEqual(len(lines), 1, text)
        self.assertTrue(lines[0].startswith("Error:"), text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("usage:", text.lower())
        self.assertLess(len(lines[0]), 400)
        for path in output_paths:
            self.assertFalse(os.path.exists(path), path)

    def test_required_input_files_fail_plainly(self):
        fixture = self.make_fixture({"KingVacua/Good": make_repo("KingVacua/Good")})
        missing = self.path("missing-file")
        empty = self.path("empty-file")
        open(empty, "w", encoding="utf-8").close()
        bad_utf8 = self.path("bad-utf8")
        with open(bad_utf8, "wb") as handle:
            handle.write(b"\xff\xfe\x00")
        directory = self.path("a-directory")
        os.makedirs(directory)
        cases = [
            ({"--repos-file": missing}, "missing repos"),
            ({"--repos-file": empty}, "empty repos"),
            ({"--repos-file": directory}, "unreadable repos"),
            ({"--repos-file": bad_utf8}, "non-text repos"),
            ({"--causes": missing}, "missing causes"),
            ({"--causes": empty}, "empty causes"),
            ({"--causes": directory}, "unreadable causes"),
            ({"--causes": bad_utf8}, "non-text causes"),
        ]
        for extra, label in cases:
            with self.subTest(label=label):
                md, js = self.path("out-%s.md" % label.replace(" ", "-")), self.path("out-%s.json" % label.replace(" ", "-"))
                args = {
                    "--fixture": fixture,
                    "--repos-file": os.path.join(fixture, "repos.txt"),
                    "--days": "7",
                    "--write": md,
                    "--json": js,
                }
                for flag, value in extra.items():
                    args[flag] = value
                argv = []
                for flag, value in args.items():
                    argv.extend([flag, value])
                result = self.subprocess_cli(argv)
                self.assertNotEqual(result.returncode, 0, label)
                self.assert_plain_error(result.stderr, (md, js))
                self.assertEqual(result.stdout, "")
        for label, extra in [
            ("missing fixture", ["--fixture", missing, "--repos-file", os.path.join(fixture, "repos.txt")]),
        ]:
            with self.subTest(label=label):
                md = self.path("out-missing-fixture.md")
                result = self.subprocess_cli(extra + ["--write", md])
                self.assertNotEqual(result.returncode, 0)
                self.assert_plain_error(result.stderr, (md,))

    def test_fixture_json_problems_give_one_line_and_keep_good_report(self):
        good = make_repo("KingVacua/Good")
        fixtures = [
            ("missing", {"KingVacua/Bad": None}, None),
            ("empty", {"KingVacua/Bad": ""}, None),
            ("non-json", {"KingVacua/Bad": "not json {"}, None),
            ("truncated", {"KingVacua/Bad": '{"repo": "KingVacua/Bad", "runs": ['}, None),
            ("unreadable", {"KingVacua/Bad": None}, {"KingVacua/Bad": "<dir>"}),
        ]
        for label, bad_spec, raw in fixtures:
            with self.subTest(label=label):
                repos = {"KingVacua/Good": good}
                repos.update(bad_spec)
                fixture = self.make_fixture(repos, raw_files=raw)
                md, js = self.path("bad-%s.md" % label), self.path("bad-%s.json" % label)
                code, out, err = self.invoke(fixture, ["--write", md, "--json", js])
                self.assertNotEqual(code, 0, label)
                lines = err.splitlines()
                self.assertEqual(len(lines), 1, err)
                self.assertTrue(lines[0].startswith("Error:"), err)
                self.assertNotIn("Traceback", out + err)
                with open(js, encoding="utf-8") as handle:
                    report = json.load(handle)
                repos_seen = {group["repo"] for group in report["groups"]}
                self.assertIn("KingVacua/Good", repos_seen, label)
                skipped = {item["repo"] for item in report["skipped_repos"]}
                self.assertIn("KingVacua/Bad", skipped, label)
                self.assertTrue(os.path.exists(md), label)

    def test_optional_issues_json_problems_give_empty_report(self):
        for label, issues_marker in [
            ("missing", None),
            ("empty", ""),
            ("non-json", "not json"),
            ("truncated", '{"number": '),
            ("wrong-type", {"not": "a list"}),
            ("unreadable", "<dir>"),
        ]:
            with self.subTest(label=label):
                fixture = self.make_fixture(
                    {"KingVacua/Good": make_repo("KingVacua/Good")},
                    issues_marker=issues_marker,
                )
                js = self.path("issues-%s.json" % label)
                code, out, err = self.invoke(fixture, ["--issues", "--json", js])
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("Traceback", out + err)
                with open(js, encoding="utf-8") as handle:
                    report = json.load(handle)
                self.assertEqual(report["issue_actions"], [])
                self.assertEqual(report["included_runs"], 1)

    def test_wrong_shapes_and_duplicate_ids_do_not_hide_good_runs(self):
        shapes = "KingVacua/Shapes"
        good_run = make_run("7002", log=None)
        good_run["name"] = "ci"
        malformed_runs = [
            make_run("7002", status="in_progress"),
            good_run,
            None,
            "not a map",
            dict(good_run),
            make_run(7003, conclusion=None),
            make_run(7004, status="in_progress"),
            make_run(7005, conclusion="cancelled"),
            make_run(7006, conclusion="skipped"),
            make_run(["bad-id"]),
        ]
        shapes_data = make_repo(
            shapes,
            runs=malformed_runs,
            jobs={"7002": [{"id": "9002", "name": "checks", "conclusion": "failure"}, "bad"]},
            logs={"9002": NEW_LOG},
            annotations=["not a map"],
        )
        fixture = self.make_fixture(
            {
                "KingVacua/Good": make_repo("KingVacua/Good"),
                shapes: shapes_data,
            }
        )
        js = self.path("shapes.json")
        code, out, err = self.invoke(fixture, ["--json", js])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("Traceback", out + err)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        groups = {group["repo"]: group for group in report["groups"]}
        self.assertIn("KingVacua/Good", groups)
        self.assertIn(shapes, groups)
        self.assertEqual(groups[shapes]["run_ids"], ["7002"])
        self.assertEqual(report["runs_collected"], 2)
        self.assertEqual(report["included_runs"], 2)

    def test_wrong_top_level_and_null_maps_keep_other_reports(self):
        good = make_repo("KingVacua/Good")
        cases = [
            ("top-list", ["not", "a", "map"], 1),
            (
                "nulls",
                {
                    "repo": "KingVacua/Bad",
                    "main_head": None,
                    "runs": None,
                    "jobs": None,
                    "logs": None,
                    "annotations": None,
                },
                0,
            ),
            (
                "wrong-maps",
                {
                    "repo": "KingVacua/Bad",
                    "main_head": MAIN_SHA,
                    "runs": [make_run(7010)],
                    "jobs": ["not", "a", "map"],
                    "logs": ["not", "a", "map"],
                    "annotations": ["not", "a", "map"],
                },
                0,
            ),
        ]
        for label, bad_data, expected_code in cases:
            with self.subTest(label=label):
                fixture = self.make_fixture({"KingVacua/Good": good, "KingVacua/Bad": bad_data})
                js = self.path("shape-%s.json" % label)
                code, out, err = self.invoke(fixture, ["--json", js])
                self.assertEqual(code, expected_code, out + err)
                self.assertNotIn("Traceback", out + err)
                with open(js, encoding="utf-8") as handle:
                    report = json.load(handle)
                repos_seen = {group["repo"] for group in report["groups"]}
                self.assertIn("KingVacua/Good", repos_seen, label)
                if label == "top-list":
                    self.assertTrue(err.splitlines()[0].startswith("Error:"), err)

    def test_duplicate_check_name_is_read_once(self):
        repo = "KingVacua/CheckDup"
        data = make_repo(
            repo,
            jobs={"7001": []},
            logs={},
            annotations={
                "7001": [
                    {"name": "checks", "message": "Error: first check message"},
                    {"name": "checks", "message": "Error: second check message"},
                ]
            },
        )
        fixture = self.make_fixture({repo: data})
        js = self.path("checkdup.json")
        code, out, err = self.invoke(fixture, ["--json", js])
        self.assertEqual(code, 0, out + err)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        group = report["groups"][0]
        self.assertIn("first check message", group["key_line"])
        self.assertNotIn("second check message", group["key_line"])

    def test_quota_failure_wrong_shapes_and_duplicate_check_names(self):
        class Client:
            def __init__(self, jobs, logs):
                self.jobs = jobs
                self.logs = logs
                self.downloaded = []

            def get(self, path):
                return self.jobs

            def download(self, path):
                job_id = path.split("/")[-2]
                self.downloaded.append(job_id)
                return self.logs.get(job_id, b"")

        run = {"id": 100}
        self.assertEqual(quota_failure.classify_run(Client(None, {}), "o/r", run), (False, ""))
        self.assertEqual(quota_failure.classify_run(Client({"jobs": "bad"}, {}), "o/r", run), (False, ""))
        duplicate_mixed = {
            "jobs": [
                {"id": 1, "name": "checks", "conclusion": "failure"},
                {"id": 2, "name": "checks", "conclusion": "failure"},
            ]
        }
        mixed = Client(duplicate_mixed, {"1": b"HTTP 403 rate limit exceeded\n", "2": b"Error: real break\n"})
        self.assertEqual(quota_failure.classify_run(mixed, "o/r", run), (False, ""))
        duplicate_same = {
            "jobs": [
                {"id": 1, "name": "checks", "conclusion": "failure"},
                {"id": "1", "name": "checks", "conclusion": "failure"},
            ]
        }
        same = Client(duplicate_same, {"1": b"HTTP 403 rate limit exceeded\n"})
        self.assertEqual(quota_failure.classify_run(same, "o/r", run), (True, "HTTP 403 rate limit exceeded"))
        self.assertEqual(same.downloaded, ["1"])
        broken_log = Client(
            {"jobs": [{"id": 1, "name": "checks", "conclusion": "failure"}]},
            {"1": {"not": "bytes"}},
        )
        self.assertEqual(quota_failure.classify_run(broken_log, "o/r", run), (False, ""))

    def test_bad_arguments_give_one_error_line_and_no_output(self):
        fixture = self.make_fixture({"KingVacua/Good": make_repo("KingVacua/Good")})
        cases = [
            ("bad-since", ["--since", "not-a-date"]),
            ("bad-until", ["--until", "2026-02-31"]),
            ("range-reversed", ["--since", "2026-12-12", "--until", "2026-12-10"]),
            ("unknown-flag", ["--bogus"]),
            ("missing-value", ["--days"]),
            ("bad-days", ["--days", "nope"]),
            ("long-days", ["--days", "9" * 5000]),
            ("long-repo", ["--repo", "A" * 100000]),
            ("long-assignee", ["--assignee", "B" * 100000]),
            ("long-fixture", ["--fixture", "C" * 100000]),
        ]
        for label, extra in cases:
            with self.subTest(label=label):
                md, js = self.path("badargs-%s.md" % label), self.path("badargs-%s.json" % label)
                base = [
                    "--fixture",
                    fixture,
                    "--repos-file",
                    os.path.join(fixture, "repos.txt"),
                    "--days",
                    "7",
                    "--write",
                    md,
                    "--json",
                    js,
                ]
                if label in ("long-fixture", "bad-since", "bad-until", "range-reversed"):
                    # These flags override earlier values, so put them last.
                    pass
                argv = base + ["--repo", "KingVacua/pre-push-audit", "--assignee", "KingVacua"] + extra
                result = self.subprocess_cli(argv)
                self.assertNotEqual(result.returncode, 0, label)
                lines = result.stderr.splitlines()
                self.assertEqual(len(lines), 1, result.stderr)
                self.assertTrue(lines[0].startswith("Error:"), lines[0])
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn("usage:", result.stderr.lower())
                self.assertLess(len(lines[0]), 400)
                self.assertEqual(result.stdout, "", label)
                self.assertFalse(os.path.exists(md), label)
                self.assertFalse(os.path.exists(js), label)
        for label, extra in [
            ("long-write", ["--write", "D" * 100000]),
            ("long-json", ["--json", "E" * 100000]),
            ("empty-write", ["--write", ""]),
        ]:
            with self.subTest(label=label):
                argv = [
                    "--fixture",
                    fixture,
                    "--repos-file",
                    os.path.join(fixture, "repos.txt"),
                    "--days",
                    "7",
                ] + extra
                result = self.subprocess_cli(argv)
                self.assertNotEqual(result.returncode, 0, label)
                lines = result.stderr.splitlines()
                self.assertEqual(len(lines), 1, result.stderr)
                self.assertTrue(lines[0].startswith("Error:"), lines[0])
                self.assertEqual(result.stdout, "")

    def test_valid_since_and_until_window(self):
        repo = "KingVacua/Window"
        runs = [
            make_run(7001, created_at="2026-12-10T10:00:00Z"),
            make_run(7002, created_at="2026-12-15T10:00:00Z"),
        ]
        jobs = {
            "7001": [{"id": 9701, "name": "checks", "conclusion": "failure"}],
            "7002": [{"id": 9702, "name": "checks", "conclusion": "failure"}],
        }
        logs = {"9701": K39_LOG, "9702": NEW_LOG}
        fixture = self.make_fixture({repo: make_repo(repo, runs=runs, jobs=jobs, logs=logs)})
        js = self.path("window.json")
        code, out, err = self.invoke(
            fixture,
            ["--json", js, "--since", "2026-12-14", "--until", "2026-12-16"],
        )
        self.assertEqual(code, 0, out + err)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["included_runs"], 1)
        self.assertEqual(report["groups"][0]["run_ids"], [7002])
        self.assertEqual(report["window_start"], "2026-12-14T00:00:00Z")
        self.assertEqual(report["window_end"], "2026-12-16T00:00:00Z")

    def repo_with_runs(self, repo, run_ids):
        runs = [make_run(run_id) for run_id in run_ids]
        jobs = {
            str(run_id): [{"id": 9000 + run_id, "name": "checks", "conclusion": "failure"}]
            for run_id in run_ids
        }
        logs = {str(9000 + run_id): K39_LOG for run_id in run_ids}
        return make_repo(repo, runs=runs, jobs=jobs, logs=logs)

    def test_same_failure_text_across_repos_is_one_shared_cause(self):
        one_repo = "KingVacua/One"
        fixture_one = self.make_fixture(
            {one_repo: self.repo_with_runs(one_repo, [7001, 7002, 7003])}
        )
        three_repos = {
            "KingVacua/One": self.repo_with_runs("KingVacua/One", [7001]),
            "KingVacua/Two": self.repo_with_runs("KingVacua/Two", [7002]),
            "KingVacua/Three": self.repo_with_runs("KingVacua/Three", [7003]),
        }
        fixture_three = self.make_fixture(three_repos)
        one_json, three_json = self.path("one.json"), self.path("three.json")
        code, out, err = self.invoke(fixture_one, ["--json", one_json])
        self.assertEqual(code, 0, out + err)
        code, out, err = self.invoke(fixture_three, ["--json", three_json])
        self.assertEqual(code, 0, out + err)
        with open(one_json, encoding="utf-8") as handle:
            one = json.load(handle)
        with open(three_json, encoding="utf-8") as handle:
            three = json.load(handle)
        self.assertEqual(one["top_cause"], three["top_cause"])
        self.assertEqual(one["top_cause"]["runs"], 3)
        self.assertIn("K-39", one["top_cause"]["display"])
        self.assertEqual(len(one["groups"]), 1)
        self.assertEqual(len(three["groups"]), 3)

    def test_cause_lines_with_bad_or_unknown_k_numbers_become_unknown_cause(self):
        repo = "KingVacua/Causes"
        log_lines = [
            "Cause: roles check failed with no id\n",
            "Cause: K-999 unknown cause line\n",
            "Cause: K-abc malformed cause line\n",
            "Cause: K- malformed cause line\n",
            "Cause (K-39): roles check known line\n",
        ]
        runs, jobs, logs = [], {}, {}
        for index, line in enumerate(log_lines, start=7001):
            runs.append(make_run(index))
            jobs[str(index)] = [{"id": 9700 + index, "name": "checks", "conclusion": "failure"}]
            logs[str(9700 + index)] = line
        fixture = self.make_fixture({repo: make_repo(repo, runs=runs, jobs=jobs, logs=logs)})
        js = self.path("cause-lines.json")
        code, out, err = self.invoke(fixture, ["--json", js])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("Traceback", out + err)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["included_runs"], 5)
        unknown = [group for group in report["groups"] if "unknown cause" in group["cause"]]
        known = [group for group in report["groups"] if "K-39" in group["cause"]]
        self.assertEqual(len(unknown), 4, [group["cause"] for group in report["groups"]])
        self.assertEqual(len(known), 1, [group["cause"] for group in report["groups"]])
        for group in unknown:
            self.assertTrue(group["new"])
            self.assertEqual(group["known_causes"], [])
            self.assertIn("unknown cause", group["cause"])
        self.assertIn("K-39", known[0]["known_causes"])

    def test_known_pattern_missing_from_causes_file_is_unknown_cause(self):
        causes = self.path("causes.md")
        with open(causes, "w", encoding="utf-8") as handle:
            handle.write(
                "## 2026-12-17 - roles missing (K-39) - KingVacua/example\n"
                "Symptom: roles fail\n"
                "\n"
                "## 2026-12-17 - malformed (K-abc) - KingVacua/example\n"
                "Symptom: broken id\n"
                "\n"
                "## 2026-12-17 - missing id - KingVacua/example\n"
                "Symptom: no id\n"
            )
        loaded = red_runs.load_causes(causes)
        self.assertIn("K-39", loaded)
        repo = "KingVacua/Causes"
        fixture = self.make_fixture(
            {repo: make_repo(repo, logs={"9701": "Site payload fixture stale for repo\n"})}
        )
        js = self.path("missing-cause.json")
        code, out, err = self.invoke(fixture, ["--json", js, "--causes", causes])
        self.assertEqual(code, 0, out + err)
        with open(js, encoding="utf-8") as handle:
            report = json.load(handle)
        group = report["groups"][0]
        self.assertIn("unknown cause", group["cause"])
        self.assertTrue(group["new"])
        self.assertEqual(group["known_causes"], [])

    def test_two_cli_runs_are_byte_identical_and_json_keys_sorted(self):
        repos = {
            "KingVacua/Good": make_repo("KingVacua/Good"),
            "KingVacua/Other": make_repo(
                "KingVacua/Other",
                runs=[make_run(7002, created_at="2026-12-16T09:00:00Z")],
                logs={"9701": NEW_LOG},
            ),
        }
        fixture = self.make_fixture(repos)
        outputs = []
        clock_wrapper = (
            "import datetime as dt, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import red_runs\n"
            "fixed = dt.datetime.fromisoformat(sys.argv[2])\n"
            "class FixedDateTime(dt.datetime):\n"
            "    @classmethod\n"
            "    def now(cls, tz=None):\n"
            "        return fixed if tz is None else fixed.astimezone(tz)\n"
            "red_runs.dt.datetime = FixedDateTime\n"
            "raise SystemExit(red_runs.main(sys.argv[3:]))\n"
        )
        for index in range(2):
            md, js = self.path("stable-%d.md" % index), self.path("stable-%d.json" % index)
            run_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            run_env.update({"GH_TOKEN": "secret-token", "GITHUB_TOKEN": "other-secret"})
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    clock_wrapper,
                    os.path.join(ROOT, "scripts"),
                    "2026-12-17T10:00:0%dZ" % index,
                    "--fixture",
                    fixture,
                    "--repos-file",
                    os.path.join(fixture, "repos.txt"),
                    "--days",
                    "7",
                    "--write",
                    md,
                    "--json",
                    js,
                ],
                cwd=self.temp.name,
                env=run_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("Traceback", result.stdout + result.stderr)
            with open(md, "rb") as handle:
                md_bytes = handle.read()
            with open(js, "rb") as handle:
                js_bytes = handle.read()
            outputs.append((md_bytes, js_bytes, result.stdout))
        self.assertEqual(outputs[0][0], outputs[1][0])
        self.assertEqual(outputs[0][1], outputs[1][1])
        self.assertEqual(outputs[0][2], outputs[1][2])
        js_text = outputs[0][1].decode("utf-8")
        parsed = json.loads(js_text)

        def check_order(value, path="root"):
            if isinstance(value, dict):
                self.assertEqual(list(value.keys()), sorted(value.keys()), path)
                for key, item in value.items():
                    check_order(item, path + "." + str(key))
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    check_order(item, "%s[%d]" % (path, index))

        check_order(parsed)
        self.assertEqual(json.dumps(parsed, indent=2, sort_keys=True) + "\n", js_text)

    def test_warnings_go_to_stderr_when_json_is_used(self):
        fixture = self.make_fixture(
            {"KingVacua/Good": make_repo("KingVacua/Good"), "KingVacua/Bad": None}
        )
        js = self.path("warnings.json")
        code, out, err = self.invoke(fixture, ["--json", js])
        self.assertNotEqual(code, 0)
        self.assertIn("Red runs audit:", out)
        self.assertNotIn("KingVacua/Bad", out)
        self.assertNotIn("Not read", out)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("KingVacua/Bad", err)

    def test_fixture_mode_no_network_token_or_extra_writes(self):
        fixture = self.make_fixture({"KingVacua/Good": make_repo("KingVacua/Good")})
        before = self.snapshot(fixture)
        work = self.path("work")
        os.makedirs(work)
        before_work = self.snapshot(work)
        md, js = self.path("only-output.md"), self.path("only-output.json")
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            with mock.patch("urllib.request.build_opener", side_effect=AssertionError("network used")):
                with mock.patch.object(red_runs, "Client", side_effect=AssertionError("client used")):
                    with mock.patch.object(red_runs, "_github_token", side_effect=AssertionError("token read")):
                        with mock.patch.dict(
                            os.environ,
                            {"GH_TOKEN": "secret", "GITHUB_TOKEN": "secret"},
                        ):
                            code, out, err = self.invoke(
                                fixture, ["--write", md, "--json", js]
                            )
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.snapshot(fixture), before)
        self.assertEqual(self.snapshot(work), before_work)
        self.assertTrue(os.path.exists(md))
        self.assertTrue(os.path.exists(js))
        self.assertEqual(
            sorted(name for name in os.listdir(self.temp.name) if name.startswith(".red-runs-")),
            [],
        )

    def test_quota_failure_has_no_network_env_or_write_side_effects(self):
        source_path = os.path.join(ROOT, "scripts", "quota_failure.py")
        with open(source_path, encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for banned in ("os", "urllib", "socket", "requests", "http", "subprocess"):
            self.assertNotIn(banned, imported)
        for banned in ("environ", "getenv", "urlopen", "write_text", "write_bytes", "open("):
            self.assertNotIn(banned, source)

        self.assertTrue(quota_failure.is_rate_limit_failure("HTTP 403 rate limit exceeded\n"))
        self.assertEqual(quota_failure.decode_log({"bad": "shape"}), "")
        self.assertEqual(quota_failure.decode_log(b"PK\x03\x04broken"), "")
        work = self.path("quota-work")
        os.makedirs(work)
        before = self.snapshot(work)
        with mock.patch("builtins.open", side_effect=AssertionError("file used")):
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
                with mock.patch("os.environ.get", side_effect=AssertionError("env read")):
                    self.assertTrue(quota_failure.is_rate_limit_failure("HTTP 429 rate limit exceeded\n"))
                    self.assertEqual(quota_failure.quota_skip_line("o/r run 1").count("\n"), 0)
        self.assertEqual(self.snapshot(work), before)


if __name__ == "__main__":
    unittest.main()
