"""Tests for the stale recycler (P98, K-107)."""

import datetime
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import stale_recycler as sr  # noqa: E402

NOW = datetime.datetime(2026, 12, 25, 12, 0, tzinfo=datetime.timezone.utc)
FROZEN = [
    "KingVacua/vacua-site",
    "KingVacua/VacuaInterval",
    "KingVacua/VacuaInterval-RiftWardens",
    "KingVacua/VacuaInterval-Canon",
    "KingVacua/VacuaInterval-GraphicNovel",
]


def make_config():
    repos = [
        {"repo": "KingVacua/pre-push-audit", "read_only": False, "write_path": True},
        {"repo": "KingVacua/vacua-site", "read_only": True, "write_path": False},
    ]
    return {
        "branch_stale_days": 30,
        "branch_report_days": 7,
        "pr_inactive_days": 14,
        "repositories": repos,
    }


def repo_data(repo="KingVacua/pre-push-audit", **overrides):
    data = {
        "repo": repo,
        "branches": [],
        "open_prs": [],
        "paths": set(),
        "texts": {},
        "docs_drift": [],
        "old_formats": [],
        "knowledge": [],
    }
    data.update(overrides)
    return data


class ConfigTest(unittest.TestCase):
    def test_real_config_has_first_six_and_frozen_read_only(self):
        config = sr.load_config(os.path.join(ROOT, "config", "recycle.json"))
        names = [entry["repo"] for entry in config["repositories"]]
        self.assertEqual(names[:6], [
            "KingVacua/pre-push-audit",
            "KingVacua/vacua-site",
            "KingVacua/VacuaInterval",
            "KingVacua/VacuaInterval-RiftWardens",
            "KingVacua/VacuaInterval-Canon",
            "KingVacua/VacuaInterval-GraphicNovel",
        ])
        self.assertGreaterEqual(len(names), 6)
        self.assertEqual(len(names), len(set(names)))
        by_name = {entry["repo"]: entry for entry in config["repositories"]}
        for frozen in FROZEN:
            self.assertTrue(by_name[frozen]["read_only"], frozen)
            self.assertFalse(by_name[frozen]["write_path"], frozen)
        self.assertTrue(by_name["KingVacua/pre-push-audit"]["write_path"])
        self.assertFalse(by_name["KingVacua/pre-push-audit"]["read_only"])

    def test_bad_config_is_a_plain_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"repositories": ["not-a-repo"]}, handle)
            with self.assertRaises(sr.RecycleError):
                sr.load_config(path)


class ScanTest(unittest.TestCase):
    def test_docs_flags_missing_script_and_link_only(self):
        paths = {"README.md", "docs/a.md", "scripts/good.py", "docs/real.md"}
        texts = {
            "README.md": "Run `python3 scripts/good.py` and `scripts/missing.py`. See [real](docs/real.md) and [gone](docs/gone.md) and [web](https://example.com/x).",
            "docs/a.md": "See [ok](real.md) and [bad](missing.md) and [anchor](#part).",
        }
        items = sr.scan_docs("KingVacua/pre-push-audit", paths, texts)
        targets = sorted((i["doc"], i["target"]) for i in items)
        self.assertIn(("README.md", "scripts/missing.py"), targets)
        self.assertIn(("README.md", "docs/gone.md"), targets)
        self.assertIn(("docs/a.md", "missing.md"), targets)
        self.assertNotIn(("README.md", "scripts/good.py"), targets)
        self.assertNotIn(("README.md", "https://example.com/x"), targets)
        self.assertNotIn(("docs/a.md", "#part"), targets)

    def test_old_format_flags_legacy_name_and_old_schema_version(self):
        paths = {
            "contract/contract.json",
            "projects/world/fixtures/legacy-v1.json",
            "reports/report.json",
            "data/current.json",
        }
        texts = {
            "contract/contract.json": json.dumps({"schema_version": 2}),
            "projects/world/fixtures/legacy-v1.json": json.dumps({"note": "keep me", "key_hex": "ab"}),
            "reports/report.json": json.dumps({"schema_version": 1, "value": 3}),
            "data/current.json": json.dumps({"schema_version": 2, "value": 4}),
        }
        items = sr.scan_old_formats("KingVacua/VacuaInterval", paths, texts)
        ids = sorted(item["identifier"] for item in items)
        self.assertEqual(ids, ["projects/world/fixtures/legacy-v1.json", "reports/report.json"])
        legacy = [i for i in items if i["identifier"].endswith("legacy-v1.json")][0]
        self.assertIn("key_hex", legacy["worth"])
        self.assertIn("note", legacy["worth"])
        self.assertIn("old format", legacy["detail"].lower().replace("legacy", "old format"))

    def test_knowledge_finds_closed_manual_only(self):
        text = """
## 2026-12-01 - manual problem (K-27) - pre-push-audit
Seen: 2026-12-01.
Status: closed.
Cause (K-27): old.
Guard: manual - someone checks it.
Prevention (K-27): run the check by hand.

## 2026-12-02 - automated problem (K-28) - pre-push-audit
Seen: 2026-12-02.
Status: closed.
Cause (K-28): old.
Guard: P88 - process guard.
Prevention (K-28): run process guard.

## 2026-12-03 - open problem (K-29) - pre-push-audit
Seen: 2026-12-03.
Status: open.
Cause (K-29): old.
Guard: manual - not closed yet.
Prevention (K-29): none yet.
"""
        items = sr.scan_knowledge("KingVacua/pre-push-audit", text)
        self.assertEqual([i["identifier"] for i in items], ["K-27"])
        self.assertEqual(items[0]["title"], "manual problem")


class AnalyzeTest(unittest.TestCase):
    def test_branch_rules_and_open_pr_exclusion(self):
        data = repo_data(
            branches=[
                {"name": "merged", "date": "2026-12-20T00:00:00Z", "merged": True, "ahead_commits": 0},
                {"name": "old-with-work", "date": "2026-10-01T00:00:00Z", "merged": False, "ahead_commits": 2, "subjects": ["add widget"], "files": ["scripts/widget.py"]},
                {"name": "old-empty", "date": "2026-10-01T00:00:00Z", "merged": False, "ahead_commits": 0},
                {"name": "old-with-open-pr", "date": "2026-09-01T00:00:00Z", "merged": False, "ahead_commits": 1},
                {"name": "fresh", "date": "2026-12-20T00:00:00Z", "merged": False, "ahead_commits": 1},
            ],
            open_prs=[{"number": 5, "title": "wip", "updated_at": "2026-12-20T00:00:00Z", "head_ref": "old-with-open-pr"}],
        )
        items, preview = sr.analyze_repo(make_config()["repositories"][0], data, make_config(), NOW)
        by_id = {i["identifier"]: i for i in items}
        self.assertEqual(set(by_id), {"merged", "old-with-work", "old-empty"})
        self.assertEqual(by_id["merged"]["disposition"], "safe-to-delete")
        self.assertEqual(by_id["old-empty"]["disposition"], "safe-to-delete")
        self.assertEqual(by_id["old-with-work"]["disposition"], "salvage")
        self.assertIn("add widget", by_id["old-with-work"]["worth"])
        # branches older than 7 days: old-with-work, old-empty, old-with-open-pr
        self.assertEqual(preview, 3)

    def test_old_pull_requests_become_salvage_triage_or_safe(self):
        data = repo_data(
            open_prs=[
                {"number": 46, "title": "Working proposals", "body": "Keep this proposal text", "author": "KingVacua", "updated_at": "2026-12-04T00:00:00Z", "created_at": "2026-12-01T00:00:00Z"},
                {"number": 50, "title": "Bump requests from 2.31 to 2.32", "body": "Bumps requests", "author": "dependabot[bot]", "updated_at": "2026-11-01T00:00:00Z"},
                {"number": 51, "title": "", "body": "", "author": "someone", "updated_at": "2026-11-01T00:00:00Z"},
                {"number": 52, "title": "Fresh PR", "body": "just opened", "author": "KingVacua", "updated_at": "2026-12-24T00:00:00Z"},
            ]
        )
        items, _ = sr.analyze_repo(make_config()["repositories"][0], data, make_config(), NOW)
        by_id = {i["identifier"]: i for i in items}
        self.assertEqual(set(by_id), {"#46", "#50", "#51"})
        self.assertEqual(by_id["#46"]["disposition"], "salvage")
        self.assertIn("Keep this proposal text", by_id["#46"]["worth"])
        self.assertEqual(by_id["#50"]["disposition"], "triage")
        self.assertEqual(by_id["#50"]["triage_class"], "dependency-drift")
        self.assertEqual(by_id["#51"]["disposition"], "safe-to-delete")

    def test_docs_old_format_and_knowledge_dispositions(self):
        data = repo_data(
            docs_drift=[{"repo": "KingVacua/pre-push-audit", "kind": "docs", "identifier": "TODO.md -> scripts/gone.py", "doc": "TODO.md", "target": "scripts/gone.py", "detail": "TODO.md names scripts/gone.py, which does not exist"}],
            old_formats=[{"repo": "KingVacua/pre-push-audit", "kind": "old-format", "identifier": "fixtures/legacy-v1.json", "detail": "fixtures/legacy-v1.json: legacy or retired file name", "worth": "Keep the keys."}],
            knowledge=[{"repo": "KingVacua/pre-push-audit", "kind": "knowledge", "identifier": "K-27", "k": "27", "title": "manual problem", "guard": "manual - check it", "prevention": "run manually", "detail": "closed entry K-27 has no automated prevention rule"}],
        )
        items, _ = sr.analyze_repo(make_config()["repositories"][0], data, make_config(), NOW)
        by_kind = {i["kind"]: i for i in items}
        self.assertEqual(by_kind["docs"]["disposition"], "triage")
        self.assertIn(by_kind["docs"]["triage_class"], sr.TRIAGE_CLASSES)
        self.assertEqual(by_kind["old-format"]["disposition"], "salvage")
        self.assertEqual(by_kind["knowledge"]["disposition"], "knowledge")

    def test_triage_class_is_always_in_the_fixed_list(self):
        for cls in list(sr.TRIAGE_CLASSES) + ["not-a-class"]:
            line = sr.triage_line("KingVacua/Orca", "docs x", cls, "evidence", "plan")
            self.assertIn("class=", line)
            found = line.split("class=", 1)[1].split(" ", 1)[0]
            self.assertIn(found, sr.TRIAGE_CLASSES)
        self.assertEqual(sr.triage_line("r", "k", "not-a-class", "e", "p").split("class=", 1)[1].split(" ", 1)[0], "unknown")


class RenderTest(unittest.TestCase):
    def test_note_has_all_sections_and_honest_baseline(self):
        config = make_config()
        data = repo_data(
            branches=[{"name": "old-with-work", "date": "2026-10-01T00:00:00Z", "merged": False, "ahead_commits": 1, "subjects": ["add widget"]}],
            open_prs=[{"number": 46, "title": "Working proposals", "body": "Keep this proposal text", "author": "KingVacua", "updated_at": "2026-12-04T00:00:00Z"}],
            docs_drift=[{"repo": "KingVacua/pre-push-audit", "kind": "docs", "identifier": "TODO.md -> scripts/gone.py", "detail": "TODO.md names scripts/gone.py, which does not exist"}],
            old_formats=[],
            knowledge=[{"repo": "KingVacua/pre-push-audit", "kind": "knowledge", "identifier": "K-27", "k": "27", "title": "manual problem", "guard": "manual - check it", "prevention": "run manually", "detail": "closed entry K-27 has no automated prevention rule"}],
        )
        items, previews, errors = sr.analyze(config, {"KingVacua/pre-push-audit": data, "KingVacua/vacua-site": repo_data("KingVacua/vacua-site")}, NOW)
        self.assertEqual(errors, [])
        note = sr.render_note("2026-12-25", items, previews, config, NOW, source="test")
        for heading in (
            "## Counts per output kind",
            "## Salvage notes",
            "## Triage lines for the failure-triage class list",
            "## Knowledge entry drafts for `plans/knowledge/ci-causes.md`",
            "## Safe to delete mentions for Jermont to approve (nothing deleted)",
        ):
            self.assertIn(heading, note)
        self.assertIn("Salvage notes | 2", note)
        self.assertIn("Triage lines for the failure-triage class list | 1", note)
        self.assertIn("Knowledge entry drafts for `plans/knowledge/ci-causes.md` | 1", note)
        self.assertIn("267 stale branches older than 7 days", note)
        self.assertIn("12 old open PRs", note)
        self.assertIn("Nothing was deleted", note)
        self.assertNotIn("DELETE /", note)

    def test_one_missing_repo_does_not_stop_the_others(self):
        config = make_config()
        items, previews, errors = sr.analyze(
            config,
            {"KingVacua/vacua-site": repo_data("KingVacua/vacua-site", branches=[{"name": "merged-old", "date": "2026-01-01T00:00:00Z", "merged": True}])},
            NOW,
        )
        self.assertTrue(any("pre-push-audit" in e for e in errors))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["repo"], "KingVacua/vacua-site")
        self.assertIn("KingVacua/vacua-site", previews)


class FakeClient:
    def __init__(self, comment_error=False, pr_error=False):
        self.calls = []
        self.comment_error = comment_error
        self.pr_error = pr_error
        self.comments = {}

    def get_json(self, path):
        self.calls.append(("GET", path, None))
        path_only = path.split("?", 1)[0]
        if path_only.endswith("/pulls"):
            return []
        if path_only == "/repos/KingVacua/pre-push-audit":
            return {"default_branch": "main"}
        if path_only.endswith("/git/ref/heads/main"):
            return {"object": {"sha": "abc123"}}
        if "/issues/" in path_only and path_only.endswith("/comments"):
            return self.comments.get(path_only, [])
        if "/contents/" in path_only:
            raise sr.RecycleError("not found")
        return {}

    def post(self, path, payload):
        self.calls.append(("POST", path, payload))
        if self.pr_error and path.endswith("/pulls"):
            raise sr.RecycleError("HTTP 403")
        if self.comment_error and "/issues/" in path and path.endswith("/comments"):
            raise sr.RecycleError("HTTP 403")
        if "/issues/" in path and path.endswith("/comments"):
            self.comments.setdefault(path.split("?", 1)[0], []).append({"body": payload.get("body", "")})
            return {"html_url": "https://example.test/comment/1"}
        if path.endswith("/pulls"):
            return {"html_url": "https://example.test/pr/1"}
        return {}

    def put(self, path, payload):
        self.calls.append(("PUT", path, payload))
        return {}


class PublishTest(unittest.TestCase):
    def items_for_frozen_and_own(self):
        config = make_config()
        own = repo_data(
            "KingVacua/pre-push-audit",
            branches=[{"name": "merged-topic", "date": "2026-12-20T00:00:00Z", "merged": True}],
            open_prs=[{"number": 46, "title": "Working proposals", "body": "Keep this", "author": "KingVacua", "updated_at": "2026-12-04T00:00:00Z"}],
        )
        frozen = repo_data(
            "KingVacua/vacua-site",
            open_prs=[{"number": 10, "title": "Old site PR", "body": "Worth keeping", "author": "KingVacua", "updated_at": "2026-11-30T00:00:00Z"}],
        )
        items, _, _ = sr.analyze(config, {"KingVacua/pre-push-audit": own, "KingVacua/vacua-site": frozen}, NOW)
        return config, items

    def test_frozen_repo_is_never_edited_or_opened(self):
        config, items = self.items_for_frozen_and_own()
        client = FakeClient()
        code = sr.publish(items, config, "2026-12-25", client, source="test", open_pr=True, comment=True)
        self.assertEqual(code, 0)
        for method, path, _payload in client.calls:
            if "vacua-site" in path:
                self.assertNotIn(method, ("PUT", "DELETE"))
                self.assertFalse(method == "POST" and path.endswith("/pulls"))
                self.assertFalse(method == "POST" and "/git/refs" in path)
                self.assertFalse(method == "POST" and "/contents/" in path)
        self.assertTrue(any(m == "POST" and "vacua-site/issues/10/comments" in p for m, p, _ in client.calls))
        # Only the writable pre-push-audit repo receives the salvage PR.
        pr_paths = [p for m, p, _ in client.calls if m == "POST" and p.endswith("/pulls")]
        self.assertEqual(pr_paths, ["/repos/KingVacua/pre-push-audit/pulls"])
        self.assertEqual([p for m, p, _ in client.calls if m == "PUT"], ["/repos/KingVacua/pre-push-audit/contents/docs/salvage/2026-12-25.md"])

    def test_combined_prepush_pr_contains_other_repo_items(self):
        config, items = self.items_for_frozen_and_own()
        client = FakeClient()
        sr.publish(items, config, "2026-12-25", client, source="test", open_pr=True, comment=False)
        puts = [payload for method, path, payload in client.calls if method == "PUT"]
        self.assertEqual(len(puts), 1)
        body = __import__("base64").b64decode(puts[0]["content"]).decode("utf-8")
        self.assertIn("KingVacua/vacua-site", body)
        self.assertIn("KingVacua/pre-push-audit", body)
        self.assertIn("Old site PR", body)
        self.assertIn("safe to delete", body)

    def test_comment_failure_does_not_stop_other_routes(self):
        config, items = self.items_for_frozen_and_own()
        client = FakeClient(comment_error=True)
        code = sr.publish(items, config, "2026-12-25", client, source="test", open_pr=True, comment=True)
        self.assertEqual(code, 0)
        self.assertTrue(any(m == "POST" and p.endswith("/pulls") for m, p, _ in client.calls))

    def test_pr_failure_folds_into_prepush_note_instead_of_stopping(self):
        config, items = self.items_for_frozen_and_own()
        config["repositories"][0]["write_path"] = True
        client = FakeClient(pr_error=True)
        code = sr.publish(items, config, "2026-12-25", client, source="test", open_pr=True, comment=True)
        self.assertEqual(code, 1)
        # No DELETE call is ever made.
        self.assertFalse(any(m == "DELETE" for m, _p, _payload in client.calls))

    def test_no_delete_endpoint_exists_in_the_script(self):
        with open(os.path.join(ROOT, "scripts", "stale_recycler.py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn('"DELETE"', source)
        self.assertNotIn(".delete(", source)


class ClientTest(unittest.TestCase):
    def test_tarball_and_graphql_share_one_bounded_transport(self):
        calls = []

        def transport(method, url, body, headers):
            calls.append((method, url, headers.get("Authorization", "")))
            if url.endswith("/graphql"):
                payload = {
                    "data": {
                        "repository": {
                            "refs": {
                                "pageInfo": {"hasNextPage": False},
                                "nodes": [
                                    {"name": "main", "target": {"oid": "a" * 40, "committedDate": "2026-12-01T00:00:00Z", "messageHeadline": "main"}},
                                    {"name": "topic", "target": {"oid": "b" * 40, "committedDate": "2026-01-01T00:00:00Z", "messageHeadline": "topic"}},
                                ],
                            }
                        }
                    }
                }
                return 200, {}, json.dumps(payload).encode()
            if "/tarball" in url:
                import io
                import tarfile
                buffer = io.BytesIO()
                with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
                    data = b"# Title\n"
                    info = tarfile.TarInfo("KingVacua-repo-abc/README.md")
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
                return 200, {}, buffer.getvalue()
            return 404, {}, b"{}"

        client = sr.GitHubClient(token="not-printed", transport=transport)
        self.assertNotIn("not-printed", repr(client))
        branches = sr.list_branches_api(client, "KingVacua/pre-push-audit")
        self.assertEqual([b["name"] for b in branches], ["main", "topic"])
        paths, texts = sr.tar_texts(client.get_tarball("KingVacua/pre-push-audit"))
        self.assertIn("README.md", paths)
        self.assertEqual(texts["README.md"], "# Title\n")
        self.assertTrue(all(auth == "Bearer " + "not-printed" for _m, _u, auth in calls))

    def test_open_pr_uses_branch_and_pull_request_never_main(self):
        calls = []

        def transport(method, url, body, headers):
            calls.append((method, url, body))
            if method == "GET" and url.endswith("/repos/KingVacua/pre-push-audit"):
                return 200, {}, b'{"default_branch":"main"}'
            if method == "GET" and url.endswith("/git/ref/heads/main"):
                return 200, {}, b'{"object":{"sha":"abc123"}}'
            if method == "GET" and "/pulls?" in url:
                return 200, {}, b"[]"
            if method == "GET" and "/contents/" in url:
                return 404, {}, b"{}"
            if method == "POST" and url.endswith("/git/refs"):
                return 201, {}, b'{"ref":"refs/heads/stale-recycler/2026-12-25"}'
            if method == "PUT" and "/contents/" in url:
                return 200, {}, b'{"content":{"sha":"new"}}'
            if method == "POST" and url.endswith("/pulls"):
                return 201, {}, b'{"html_url":"https://example.test/pr"}'
            return 404, {}, b"{}"

        client = sr.GitHubClient(token="x", transport=transport)
        url = sr.open_note_pr(client, "KingVacua/pre-push-audit", "2026-12-25", "# note\n")
        self.assertEqual(url, "https://example.test/pr")
        posts = [url for method, url, _body in calls if method in ("POST", "PUT")]
        self.assertFalse(any(url.endswith("/git/refs/heads/main") for url in posts))
        self.assertTrue(any(url.endswith("/git/refs") for url in posts))
        self.assertTrue(any(url.endswith("/pulls") for url in posts))


if __name__ == "__main__":
    unittest.main()
