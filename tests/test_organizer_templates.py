"""Tests for the Repository Organizer template preview and write switch."""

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
import organizer_templates as templates  # noqa: E402
import repo_organizer as organizer  # noqa: E402

REPO = "KingVacua/pre-push-audit"
OTHER_REPO = "KingVacua/db-hygiene-audit"
TODAY = "2026-12-28"
BRANCH = "organizer-templates-%s" % TODAY
BASE_SHA = "a" * 40
TREE_SHA = "b" * 40
NEW_TREE_SHA = "c" * 40
NEW_COMMIT_SHA = "d" * 40
SETTINGS = os.path.join(ROOT, "config", "organizer.json")


def write_settings(folder, allow=True, repo=REPO, enabled=True, master=True):
    path = os.path.join(folder, "organizer.json")
    data = {
        "schema_version": 1,
        "enabled": master,
        "allow_template_pull_requests": allow,
        "repositories": [{"repository": repo, "enabled": enabled, "host": "github"}],
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    return path


def refuse(_method, _path, _fields=None):
    raise AssertionError("this mode must not call the host")


def snapshot(folder):
    result = {}
    for base, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                result[os.path.relpath(path, folder)] = handle.read()
    return result


class FakeHost:
    """One fake GitHub host for the template write path."""

    def __init__(self, existing=(), branch_exists=False):
        self.existing = set(existing)
        self.branch_exists = branch_exists
        self.calls = []

    def __call__(self, method, path, fields=None):
        self.calls.append((method, path, fields))
        if method == "GET" and "/contents/" in path:
            rel = path.split("/contents/", 1)[1]
            if rel in self.existing:
                return {"type": "file", "path": rel}
            if rel == ".github/ISSUE_TEMPLATE" and any(
                item.startswith(".github/ISSUE_TEMPLATE/") for item in self.existing
            ):
                return [{"type": "file"}]
            return None
        if method == "GET" and path == "/repos/%s" % REPO:
            return {"default_branch": "main"}
        if method == "GET" and path == "/repos/%s/git/ref/heads/%s" % (REPO, BRANCH):
            if self.branch_exists:
                return {"ref": "refs/heads/%s" % BRANCH, "object": {"sha": "e" * 40}}
            return None
        if method == "GET" and path == "/repos/%s/git/ref/heads/main" % REPO:
            return {"object": {"sha": BASE_SHA}}
        if method == "GET" and path == "/repos/%s/git/commits/%s" % (REPO, BASE_SHA):
            return {"tree": {"sha": TREE_SHA}}
        if method == "POST" and path == "/repos/%s/git/trees" % REPO:
            return {"sha": NEW_TREE_SHA}
        if method == "POST" and path == "/repos/%s/git/commits" % REPO:
            return {"sha": NEW_COMMIT_SHA}
        if method == "POST" and path == "/repos/%s/git/refs" % REPO:
            return {"ref": fields["ref"], "object": {"sha": fields["sha"]}}
        if method == "POST" and path == "/repos/%s/pulls" % REPO:
            return {
                "number": 17,
                "html_url": "https://example.invalid/pr/17",
                "state": "open",
            }
        raise AssertionError("unexpected API call: %s %s" % (method, path))


def run(argv, api_call=None):
    lines = []
    code = templates.main(
        argv,
        api_call=api_call,
        out=lines.append,
        environ={},
    )
    return code, lines


class PreviewTest(unittest.TestCase):
    def test_preview_writes_nothing_and_prints_both_templates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, allow=False)
            before = snapshot(folder)
            code, lines = run(
                ["--preview", "--repo", REPO, "--settings", path],
                api_call=refuse,
            )
            after = snapshot(folder)
        self.assertEqual(code, 0, lines)
        self.assertEqual(after, before)
        text = "\n".join(lines)
        self.assertIn("template preview for %s" % REPO, text)
        self.assertIn("no file is written and no pull request is opened", text)
        self.assertIn("Write switch allow_template_pull_requests: off", text)
        for item in templates.TEMPLATE_FILES:
            self.assertIn("Path: %s" % item["path"], text)
            self.assertIn("--- begin %s ---" % item["path"], text)
            for content_line in item["content"].strip("\n").splitlines():
                self.assertIn(content_line, lines)
        self.assertIn("name: Issue", lines)
        self.assertIn("## What is wrong or what do you want", lines)
        self.assertIn("## How it was checked", lines)

    def test_preview_works_for_both_live_repositories_with_the_shipped_config(self):
        for repo in (REPO, OTHER_REPO):
            with self.subTest(repo=repo):
                code, lines = run(
                    ["--preview", "--repo", repo, "--settings", SETTINGS],
                    api_call=refuse,
                )
                self.assertEqual(code, 0, lines)
                text = "\n".join(lines)
                self.assertIn(repo, text)
                for item in templates.TEMPLATE_FILES:
                    self.assertIn("Path: %s" % item["path"], text)
                self.assertIn(
                    "Write switch allow_template_pull_requests: off", text
                )


class WriteSwitchTest(unittest.TestCase):
    def test_switch_off_refuses_plainly_with_no_host_call(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, allow=False)
            host = FakeHost()
            code, lines = run(
                [
                    "--write",
                    "--repo",
                    REPO,
                    "--settings",
                    path,
                    "--today",
                    TODAY,
                ],
                api_call=host,
            )
        self.assertEqual(code, 2, lines)
        self.assertEqual(host.calls, [])
        text = "\n".join(lines)
        self.assertIn("template pull requests are off", text)
        self.assertIn("allow_template_pull_requests is false", text)
        self.assertNotIn("opened pull request", text)

    def test_switch_on_opens_exactly_one_pull_request(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, allow=True)
            host = FakeHost()
            code, lines = run(
                [
                    "--write",
                    "--repo",
                    REPO,
                    "--settings",
                    path,
                    "--today",
                    TODAY,
                ],
                api_call=host,
            )
        self.assertEqual(code, 0, lines)
        pulls = [
            call
            for call in host.calls
            if call[0] == "POST" and call[1].endswith("/pulls")
        ]
        self.assertEqual(len(pulls), 1, host.calls)
        fields = pulls[0][2]
        self.assertEqual(fields["title"], templates.PR_TITLE)
        self.assertEqual(fields["head"], BRANCH)
        self.assertEqual(fields["base"], "main")
        body = fields["body"]
        for item in templates.TEMPLATE_FILES:
            self.assertIn(item["path"], body)
        self.assertIn(
            "A person must review this pull request and merge it by hand.", body
        )
        self.assertNotIn("auto_merge", fields)
        self.assertNotIn("auto-merge", body)
        self.assertFalse(
            any(call[0] in ("PUT", "PATCH", "DELETE") for call in host.calls),
            host.calls,
        )
        trees = [
            call
            for call in host.calls
            if call[0] == "POST" and call[1].endswith("/git/trees")
        ]
        self.assertEqual(len(trees), 1, host.calls)
        self.assertEqual(trees[0][2]["base_tree"], TREE_SHA)
        entries = {entry["path"]: entry for entry in trees[0][2]["tree"]}
        for item in templates.TEMPLATE_FILES:
            self.assertIn(item["path"], entries)
            self.assertEqual(entries[item["path"]]["content"], item["content"])
        refs = [
            call
            for call in host.calls
            if call[0] == "POST" and call[1].endswith("/git/refs")
        ]
        self.assertEqual(len(refs), 1, host.calls)
        self.assertEqual(refs[0][2]["ref"], "refs/heads/%s" % BRANCH)
        self.assertEqual(refs[0][2]["sha"], NEW_COMMIT_SHA)
        text = "\n".join(lines)
        self.assertIn("opened pull request #17", text)
        self.assertIn("merge it by hand", text)

    def test_existing_template_is_refused_and_no_pull_request_is_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, allow=True)
            host = FakeHost(existing=(".github/PULL_REQUEST_TEMPLATE.md",))
            code, lines = run(
                [
                    "--write",
                    "--repo",
                    REPO,
                    "--settings",
                    path,
                    "--today",
                    TODAY,
                ],
                api_call=host,
            )
        self.assertEqual(code, 2, lines)
        self.assertTrue(
            all(call[0] == "GET" for call in host.calls), host.calls
        )
        self.assertFalse(
            any(call[1].endswith("/pulls") for call in host.calls), host.calls
        )
        text = "\n".join(lines)
        self.assertIn("already has a pull request template", text)
        self.assertIn("refusing to overwrite it", text)
        self.assertNotIn("opened pull request", text)

    def test_repository_with_both_templates_gets_no_pull_request(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, allow=True)
            host = FakeHost(
                existing=(
                    ".github/ISSUE_TEMPLATE/issue.md",
                    ".github/PULL_REQUEST_TEMPLATE.md",
                )
            )
            code, lines = run(
                [
                    "--write",
                    "--repo",
                    REPO,
                    "--settings",
                    path,
                    "--today",
                    TODAY,
                ],
                api_call=host,
            )
        self.assertEqual(code, 2, lines)
        self.assertFalse(
            any(call[0] != "GET" for call in host.calls), host.calls
        )
        self.assertFalse(
            any(call[1].endswith("/pulls") for call in host.calls), host.calls
        )
        text = "\n".join(lines)
        self.assertIn("already has both the issue template and the pull request template", text)
        self.assertIn("no pull request is opened", text)

    def test_existing_branch_is_refused_before_any_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_settings(folder, allow=True)
            host = FakeHost(branch_exists=True)
            code, lines = run(
                [
                    "--write",
                    "--repo",
                    REPO,
                    "--settings",
                    path,
                    "--today",
                    TODAY,
                ],
                api_call=host,
            )
        self.assertEqual(code, 2, lines)
        self.assertFalse(
            any(call[0] != "GET" for call in host.calls), host.calls
        )
        self.assertIn("branch %s already exists" % BRANCH, "\n".join(lines))

    def test_shipped_config_keeps_the_write_switch_off(self):
        with open(SETTINGS, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertIs(data["allow_template_pull_requests"], False)
        settings = organizer.load_settings(SETTINGS)
        self.assertIs(settings["allow_template_pull_requests"], False)

    def test_write_switch_must_be_true_or_false(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "organizer.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "schema_version": 1,
                        "enabled": True,
                        "allow_template_pull_requests": "yes",
                        "repositories": [],
                    },
                    handle,
                )
            code, lines = run(
                [
                    "--write",
                    "--repo",
                    REPO,
                    "--settings",
                    path,
                    "--today",
                    TODAY,
                ],
                api_call=refuse,
            )
        self.assertEqual(code, 2, lines)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("must be true or false", lines[0])


if __name__ == "__main__":
    unittest.main()
