#!/usr/bin/env python3
"""Adversarial tests for the report and issue scripts."""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import achievements  # noqa: E402
import ecosystem_report as eco  # noqa: E402
import first_report  # noqa: E402
import open_repeat_issues as repeats  # noqa: E402
import site_payload_drift_issue as drift  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 12, 0, 0, tzinfo=dt.timezone.utc)
DATE = "2026-12-16"
REPO = "KingVacua/Alpha"
TOKEN = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"
FENCE = "```"


def run_main(func, args, **kwargs):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(list(args), **kwargs)
    return code, out.getvalue(), err.getvalue()


class ErrorLineMixin:
    def assert_error(self, code, out, err, keyword=None):
        self.assertNotEqual(code, 0, out + err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith("Error: "), err)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("usage:", err.lower())
        if keyword:
            self.assertIn(keyword.lower(), err.lower())


class ArgumentErrorsTest(unittest.TestCase, ErrorLineMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_every_report_and_issue_script_gives_one_plain_error_and_exit_one_for_bad_flags(self):
        cases = (
            ("achievements", achievements.main, ["--bogus"]),
            ("achievements", achievements.main, ["report", self.tmp.name, "--out"]),
            ("ecosystem", eco.main, ["--bogus"]),
            ("ecosystem", eco.main, ["--contract"]),
            ("repeat", repeats.main, ["--bogus"]),
            ("repeat", repeats.main, ["--log"]),
            ("site", drift.main, ["--bogus"]),
            ("site", drift.main, ["--date"]),
            ("first_report", first_report.main, ["--bogus"]),
            ("first_report", first_report.main, ["--date"]),
        )
        for name, func, argv in cases:
            with self.subTest(name=name, argv=argv):
                kwargs = {}
                if name == "ecosystem":
                    kwargs["client"] = object()
                if name == "repeat":
                    kwargs["client"] = object()
                if name == "site":
                    kwargs["client"] = object()
                if name == "first_report":
                    kwargs["client"] = lambda repo: ([], [])
                code, out, err = run_main(func, argv, **kwargs)
                self.assert_error(code, out, err)


class AchievementsHardeningTest(unittest.TestCase, ErrorLineMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        self.clones = os.path.join(self.base, "clones")
        self.one = os.path.join(self.clones, "one")
        os.makedirs(os.path.join(self.one, ".git"))
        self.write(os.path.join(self.one, "README.md"), "# One\n")
        self.contract_path = os.path.join(self.base, "contract.json")
        self.write_json(
            self.contract_path,
            {
                "schema_version": 1,
                "needs": {
                    "keepalive": {
                        "kind": "rule",
                        "when": "weekly",
                        "who": "bot",
                        "why": "Keep the schedule alive.",
                        "rule": "P18",
                    }
                },
                "repos": {"o/one": {"role": "app", "needs": ["keepalive"]}},
            },
        )
        self.catalog = achievements.load_catalog()
        self.catalog_path = os.path.join(self.base, "catalog.json")
        self.write_json(self.catalog_path, self.catalog)
        self.out = os.path.join(self.base, "out", "achievements.json")

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def write_json(self, path, payload):
        return self.write(path, json.dumps(payload))

    def report_args(self, out=None, catalog=None, contract=None):
        return [
            "--catalog",
            catalog or self.catalog_path,
            "--contract",
            contract or self.contract_path,
            "report",
            self.clones,
            "--out",
            out or self.out,
        ]

    def test_bad_catalog_and_contract_fail_plain_and_write_nothing(self):
        cases = (
            ("catalog", "missing", "missing"),
            ("catalog", "empty", ""),
            ("catalog", "corrupt", "{bad"),
            ("catalog", "wrong type", "[]"),
            ("catalog", "huge", " " * (achievements.MAX_INPUT_BYTES + 10)),
            ("contract", "missing", "missing"),
            ("contract", "empty", ""),
            ("contract", "corrupt", "{bad"),
            ("contract", "wrong type", "[]"),
            ("contract", "huge", json.dumps({"x": "y" * (achievements.MAX_INPUT_BYTES + 10)})),
        )
        for which, label, text in cases:
            with self.subTest(which=which, label=label):
                if os.path.exists(self.out):
                    os.remove(self.out)
                path = os.path.join(self.base, "%s-%s.json" % (which, label.replace(" ", "-")))
                if text != "missing":
                    self.write(path, text)
                args = self.report_args(
                    catalog=path if which == "catalog" else None,
                    contract=path if which == "contract" else None,
                )
                code, out, err = run_main(achievements.main, args)
                self.assert_error(code, out, err, path)
                self.assertFalse(os.path.exists(self.out))

    def test_bad_health_type_is_reported_and_never_green(self):
        for label, payload in (
            ("failed string", {"repos": [{"repo": "o/one", "failed": "not-a-list"}]}),
            ("failed bad entry", {"repos": [{"repo": "o/one", "failed": [123]}]}),
            ("empty", ""),
            ("corrupt", "{bad"),
            ("wrong type", "[]"),
            ("huge", json.dumps({"repos": [{"repo": "o/one", "failed": ["x" + "y" * achievements.MAX_INPUT_BYTES]}]})),
        ):
            with self.subTest(label=label):
                health = os.path.join(self.one, "status", "health.json")
                self.write(health, payload if isinstance(payload, str) else json.dumps(payload))
                row = achievements.score_repo(
                    self.one, "o/one", json.load(open(self.contract_path, encoding="utf-8")),
                    os.path.join(self.base, "templates"), self.catalog,
                )
                self.assertTrue(row["facts"]["health"])
                all_green = [item for item in row["achievements"] if item["id"] == "all-green"]
                if all_green:
                    self.assertFalse(all_green[0]["earned"], all_green)

    def test_output_path_must_not_overwrite_the_contract_or_catalog(self):
        before = open(self.contract_path, encoding="utf-8").read()
        code, out, err = run_main(achievements.main, self.report_args(out=self.contract_path))
        self.assert_error(code, out, err, "contract")
        self.assertEqual(open(self.contract_path, encoding="utf-8").read(), before)

        before = open(self.catalog_path, encoding="utf-8").read()
        code, out, err = run_main(
            achievements.main, self.report_args(out=self.catalog_path)
        )
        self.assert_error(code, out, err, "catalog")
        self.assertEqual(open(self.catalog_path, encoding="utf-8").read(), before)

    def test_bad_repo_name_id_is_refused_plainly(self):
        code, out, err = run_main(
            achievements.main,
            [
                "--contract",
                self.contract_path,
                "--catalog",
                self.catalog_path,
                "calc",
                self.one,
                "--repo-name",
                "../evil",
            ],
        )
        self.assert_error(code, out, err, "repo")


class EcosystemHardeningTest(unittest.TestCase, ErrorLineMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        self.contract = os.path.join(self.base, "contract.json")
        self.out_md = os.path.join(self.base, "out", "report.md")
        self.out_json = os.path.join(self.base, "out", "report.json")
        self.customers = os.path.join(self.base, "customers")
        os.makedirs(self.customers)

    def write_contract(self, payload):
        with open(self.contract, "w", encoding="utf-8") as handle:
            if isinstance(payload, str):
                handle.write(payload)
            else:
                json.dump(payload, handle)

    def args(self, md=None, json_path=None, contract=None):
        return [
            "--contract", contract or self.contract,
            "--out-md", md or self.out_md,
            "--out-json", json_path or self.out_json,
            "--summary", "",
            "--customers-dir", self.customers,
        ]

    def test_bad_contract_fails_plain_and_writes_nothing(self):
        cases = (
            ("missing", "missing"),
            ("empty", ""),
            ("corrupt", "{bad"),
            ("wrong type", "[]"),
            ("empty repos", json.dumps({"repos": {}})),
            ("bad repo id", json.dumps({"repos": {"../evil": {}}})),
            ("bad repo type", json.dumps({"repos": {"KingVacua/Alpha": []}})),
            ("huge", json.dumps({"repos": {"KingVacua/Alpha": {"x": "y" * (eco.MAX_INPUT_BYTES + 10)}}})),
        )
        for label, text in cases:
            with self.subTest(label=label):
                for path in (self.out_md, self.out_json):
                    if os.path.exists(path):
                        os.remove(path)
                path = os.path.join(self.base, "contract-%s.json" % label.replace(" ", "-"))
                if text != "missing":
                    with open(path, "w", encoding="utf-8") as handle:
                        handle.write(text)
                client = object()
                code, out, err = run_main(
                    eco.main, self.args(contract=path), client=client, now=NOW
                )
                self.assert_error(code, out, err, path)
                self.assertFalse(os.path.exists(self.out_md))
                self.assertFalse(os.path.exists(self.out_json))

    def test_bad_newest_run_date_is_not_a_silent_read(self):
        self.write_contract({"repos": {REPO: {}}})
        client = FakeEcoClient(
            {
                REPO: {
                    "workflows": {"ci.yml": GOOD_WORKFLOW},
                    "newest": [{"name": "ci", "conclusion": "success", "head_sha": "abc", "created_at": "not-a-date"}],
                    "failed": [],
                    "pulls": [],
                    "scheduled": {},
                }
            }
        )
        code, out, err = run_main(eco.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        row = json.load(open(self.out_json, encoding="utf-8"))["repos"][0]
        self.assertEqual(row["status"], "not read", row)
        self.assertIn("date", row["reason"].lower())

    def test_decode_content_refuses_wrong_types_and_huge_text(self):
        with self.assertRaises(eco.ApiError) as caught:
            eco.decode_content({"content": 123, "encoding": "base64"}, "file")
        self.assertIn("file", str(caught.exception))
        huge = "x" * (eco.MAX_INPUT_BYTES + 10)
        with self.assertRaises(eco.ApiError) as caught:
            eco.decode_content(
                {"content": __import__("base64").b64encode(huge.encode()).decode(), "encoding": "base64"},
                "file",
            )
        self.assertIn("larger", str(caught.exception).lower())

    def test_output_paths_must_not_overwrite_inputs_or_each_other(self):
        self.write_contract({"repos": {REPO: {}}})
        before = open(self.contract, encoding="utf-8").read()
        code, out, err = run_main(
            eco.main,
            self.args(md=self.contract),
            client=FakeEcoClient({REPO: eco_repo()}),
            now=NOW,
        )
        self.assert_error(code, out, err, "not written")
        self.assertEqual(open(self.contract, encoding="utf-8").read(), before)

        code, out, err = run_main(
            eco.main,
            self.args(md=self.out_md, json_path=self.out_md),
            client=FakeEcoClient({REPO: eco_repo()}),
            now=NOW,
        )
        self.assert_error(code, out, err, "same")
        self.assertFalse(os.path.exists(self.out_md))


GOOD_WORKFLOW = """# Purpose: Run the repository checks.
# State: live
name: ci
on:
  push:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
"""


def eco_run(name="ci", created="2026-12-16T10:00:00Z"):
    return {
        "name": name,
        "conclusion": "success",
        "status": "completed",
        "head_sha": "abcdef1234567890",
        "created_at": created,
    }


def eco_repo():
    return {
        "workflows": {"ci.yml": GOOD_WORKFLOW},
        "newest": [eco_run()],
        "failed": [],
        "pulls": [],
        "scheduled": {},
    }


class FakeEcoClient:
    def __init__(self, repos):
        self.repos = repos
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        query = urllib.parse.parse_qs(parsed.query)
        data = self.repos[repo]
        if rest == "actions/runs":
            if query.get("status", [""])[0] == "failure":
                return {"total_count": 0, "workflow_runs": data.get("failed", [])}
            return {"total_count": 1, "workflow_runs": data.get("newest", [])}
        if rest == "pulls":
            return data.get("pulls", [])
        if rest == "contents/.github/workflows":
            return [
                {"name": name, "path": ".github/workflows/" + name, "type": "file"}
                for name in sorted(data.get("workflows", {}))
            ]
        if rest.startswith("contents/.github/workflows/"):
            name = rest.split("/")[-1]
            import base64

            return {"content": base64.b64encode(data["workflows"][name].encode()).decode(), "encoding": "base64"}
        if rest == "contents/.github/workflow-state-exemptions.txt":
            raise eco.NotFound("HTTP 404")
        raise AssertionError("unexpected path: %s" % path)


class SiteDriftHardeningTest(unittest.TestCase, ErrorLineMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        self.output = os.path.join(self.base, "check.txt")
        self.write(self.output, drift_failed_output())

    def write(self, path, text, binary=False):
        with open(path, "wb" if binary else "w", encoding=None if binary else "utf-8") as handle:
            handle.write(text)
        return path

    def args(self, **overrides):
        values = {
            "--repo": "KingVacua/pre-push-audit",
            "--owner": "KingVacua",
            "--check-exit-code": "1",
            "--output-file": self.output,
            "--site-commit": "a" * 40,
            "--date": DATE,
        }
        values.update(overrides)
        out = []
        for key, value in values.items():
            if value is not None:
                out += [key, value]
        return out

    def test_bad_inputs_are_refused_plainly_without_network_or_writes(self):
        cases = (
            ("bad date", self.args(**{"--date": "2026-13-40"}), "date"),
            ("bad code", self.args(**{"--check-exit-code": "nope"}), "exit-code"),
            ("negative code", self.args(**{"--check-exit-code": "-1"}), "exit-code"),
            ("bad site commit", self.args(**{"--site-commit": "../bad"}), "site-commit"),
            ("bad repo", self.args(**{"--repo": "../evil/repo"}), "repo"),
            ("bad owner", self.args(**{"--owner": "<script>"}), "owner"),
        )
        for label, args, word in cases:
            with self.subTest(label=label):
                client = ExplodingDriftClient()
                code, out, err = run_main(drift.main, args, client=client)
                self.assert_error(code, out, err, word)
                self.assertEqual(client.calls, [])

        for label, content, binary in (
            ("missing", None, False),
            ("empty", "", False),
            ("corrupt", b"\xff\xfe\x00bad", True),
            ("huge", "x" * (drift.MAX_INPUT_BYTES + 10), False),
        ):
            with self.subTest(output=label):
                path = os.path.join(self.base, "out-" + label + ".txt")
                if content is not None:
                    self.write(path, content, binary=binary)
                client = ExplodingDriftClient()
                code, out, err = run_main(
                    drift.main, self.args(**{"--output-file": path}), client=client
                )
                self.assert_error(code, out, err, path)
                self.assertEqual(client.calls, [])

        manifest = os.path.join(self.base, "manifest.json")
        self.write(manifest, "x" * (drift.MAX_INPUT_BYTES + 10))
        client = ExplodingDriftClient()
        code, out, err = run_main(
            drift.main, self.args(**{"--manifest": manifest}), client=client
        )
        self.assert_error(code, out, err, manifest)
        self.assertEqual(client.calls, [])

    def test_issue_body_strips_unsafe_text_tokens_and_private_paths(self):
        hostile = (
            "Site payload mismatch for service-request: missing key: email.\n"
            "<script>alert(1)</script> @victim [click](https://evil.example)\n"
            "token %s path /home/runner/work/private/repo/config.json\n"
            "email sam@example.com fence ```break```\n" % TOKEN
        )
        self.write(self.output, hostile)
        client = DriftFakeClient([])
        code, out, err = run_main(drift.main, self.args(), client=client)
        self.assertEqual(code, 0, err)
        body = client.opened[0]["body"]
        for bad in (
            "<script>", "@victim", "evil.example", TOKEN,
            "/home/runner/work", "sam@example.com", "```", "\r",
        ):
            self.assertNotIn(bad, body)
        self.assertIn("Changed key: email (missing) for service-request.", body)
        self.assertIn("Check output:", body)

    def test_multiple_open_issues_choose_one_deterministically_and_never_duplicate(self):
        issues = [
            drift_issue(105, body="<!-- site-payload-drift -->\nold facts 105\n"),
            drift_issue(102, body="<!-- site-payload-drift -->\nold facts 102\n"),
        ]
        client = DriftFakeClient(issues)
        code, out, err = run_main(drift.main, self.args(), client=client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.opened, [])
        self.assertEqual([path for path, _ in client.patches], ["/repos/KingVacua/pre-push-audit/issues/102"])
        self.assertEqual([path for path, _ in client.posts], ["/repos/KingVacua/pre-push-audit/issues/102/comments"])

    def test_same_facts_with_crlf_body_are_a_noop(self):
        facts = drift.fact_lines(
            drift.check_site_payload.load_manifest(),
            drift_failed_output().splitlines(),
            site_commit="a" * 40,
            manifest_label="",
        )
        body = drift.render_body(facts).replace("\n", "\r\n")
        client = DriftFakeClient([drift_issue(100, body=body)])
        code, out, err = run_main(drift.main, self.args(), client=client)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.patches, [])
        self.assertEqual(client.posts, [])
        self.assertIn("already current", out)

    def test_bad_issue_id_is_refused_plainly_and_not_used_in_a_path(self):
        client = DriftFakeClient([drift_issue("../../evil", body="<!-- site-payload-drift -->\nold\n")])
        code, out, err = run_main(drift.main, self.args(), client=client)
        self.assert_error(code, out, err, "number")
        self.assertEqual(client.patches, [])
        self.assertEqual(client.posts, [])
        self.assertEqual(client.opened, [])


def drift_failed_output():
    return (
        "Site payload mismatch for service-request: missing key: email.\n"
        "Site payload mismatch for service-request: extra key: email_address.\n"
    )


def drift_issue(number, state="open", body=None):
    return {
        "number": number,
        "title": drift.issue_title(DATE),
        "body": body if body is not None else "<!-- site-payload-drift -->\n",
        "state": state,
        "assignees": [{"login": "KingVacua"}],
    }


class ExplodingDriftClient:
    def __init__(self):
        self.calls = []

    def get(self, path):
        self.calls.append(("GET", path, None))
        raise AssertionError("network call: %s" % path)

    def post(self, path, payload):
        self.calls.append(("POST", path, payload))
        raise AssertionError("network call: %s" % path)

    def patch(self, path, payload):
        self.calls.append(("PATCH", path, payload))
        raise AssertionError("network call: %s" % path)


class DriftFakeClient:
    def __init__(self, issues):
        self.issues = [dict(item) for item in issues]
        self.get_calls = []
        self.patches = []
        self.posts = []
        self.opened = []

    def get(self, path):
        self.get_calls.append(path)
        return [dict(item) for item in self.issues]

    def post(self, path, payload):
        self.posts.append((path, payload))
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 6 and parts[5] == "comments":
            return {"id": len(self.posts), "body": payload.get("body", "")}
        number = max([int(i["number"]) for i in self.issues if isinstance(i.get("number"), int)] + [99]) + 1
        issue = {"number": number, "state": "open", "title": payload.get("title"), "body": payload.get("body")}
        self.opened.append(payload)
        self.issues.append(issue)
        return issue

    def patch(self, path, payload):
        self.patches.append((path, payload))
        return {}


class OpenRepeatHardeningTest(unittest.TestCase, ErrorLineMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        self.contract = os.path.join(self.base, "contract.json")
        self.causes = os.path.join(self.base, "ci-causes.md")
        self.log = os.path.join(self.base, "logs", "repeat.log")
        with open(self.contract, "w", encoding="utf-8") as handle:
            json.dump({"repos": {REPO: {}}}, handle)
        with open(self.causes, "w", encoding="utf-8") as handle:
            handle.write("# CI causes\n\n## 2026-12-14 - ci broke (K-7) - pre-push-audit\n\nCause: ci failure.\n")

    def args(self, contract=None, causes=None, log=None):
        return [
            "--contract", contract or self.contract,
            "--causes", causes or self.causes,
            "--log", log or self.log,
        ]

    def read_log(self):
        with open(self.log, encoding="utf-8") as handle:
            return handle.read()

    def test_bad_contract_and_causes_fail_plain_and_write_nothing(self):
        cases = (
            ("contract", "missing", "missing"),
            ("contract", "empty", ""),
            ("contract", "corrupt", "{bad"),
            ("contract", "wrong type", "[]"),
            ("contract", "bad id", json.dumps({"repos": {"../evil": {}}})),
            ("contract", "huge", json.dumps({"repos": {REPO: {"x": "y" * (repeats.MAX_INPUT_BYTES + 10)}}})),
            ("causes", "missing", "missing"),
            ("causes", "empty", ""),
            ("causes", "corrupt", b"\xff\xfe\x00bad"),
            ("causes", "huge", "x" * (repeats.MAX_INPUT_BYTES + 10)),
        )
        for which, label, content in cases:
            with self.subTest(which=which, label=label):
                if os.path.exists(self.log):
                    os.remove(self.log)
                path = os.path.join(self.base, "%s-%s" % (which, label.replace(" ", "-")))
                if content != "missing":
                    mode = "wb" if isinstance(content, bytes) else "w"
                    with open(path, mode) as handle:
                        handle.write(content)
                kwargs = {"contract": path} if which == "contract" else {"causes": path}
                code, out, err = run_main(
                    repeats.main, self.args(**kwargs), client=ExplodingRepeatClient(), now=NOW
                )
                self.assert_error(code, out, err, path)
                self.assertFalse(os.path.exists(self.log))

    def test_log_path_must_not_overwrite_contract_or_causes(self):
        for which in ("contract", "causes"):
            with self.subTest(which=which):
                path = self.contract if which == "contract" else self.causes
                before = open(path, encoding="utf-8").read()
                args = self.args(**{"log": path})
                code, out, err = run_main(
                    repeats.main, args, client=ExplodingRepeatClient(), now=NOW
                )
                self.assert_error(code, out, err, which)
                self.assertEqual(open(path, encoding="utf-8").read(), before)

    def test_hostile_workflow_name_and_log_are_sanitized(self):
        failed = [
            repeat_run(102, name="<script>@victim</script>", created="2026-12-15T10:00:00Z"),
            repeat_run(101, name="<script>@victim</script>", created="2026-12-14T10:00:00Z"),
        ]
        log_text = "\n".join([
            "normal line",
            "token %s" % TOKEN,
            "path /home/runner/work/private/repo/file.yml",
            "email sam@example.com",
            "html <img src=x> @team [click](https://evil.example)",
            "fence ```break```",
            "%s" % FENCE + "code",
        ])
        client = RepeatFakeClient(
            {REPO: {"failed": failed, "issues": [], "labels": ["bug", "ci"],
                    "jobs": {"102": [{"id": 201, "conclusion": "failure"}]}, "logs": {"201": log_text}}}
        )
        code, out, err = run_main(repeats.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posted), 1)
        payload = client.posted[0][1]
        title = payload["title"]
        body = payload["body"]
        self.assertNotIn("<script>", title)
        self.assertNotIn("@victim", title)
        self.assertLessEqual(len(title), 256)
        for bad in (
            "<script>", "<img", "@victim", "@team", "evil.example", TOKEN,
            "/home/runner/work", "sam@example.com", "```break", "```code",
        ):
            self.assertNotIn(bad, body)
        self.assertEqual(body.count("```"), 2)
        self.assertIn("normal line", body)
        self.assertIn("Repeat failure:", body)
        self.assertIn("failed on main 2 times", body)

    def test_bad_run_and_job_ids_are_refused_without_path_injection(self):
        bad_runs = [
            repeat_run("../../evil", created="2026-12-15T10:00:00Z"),
            repeat_run(101, created="2026-12-14T10:00:00Z"),
        ]
        client = RepeatFakeClient(
            {REPO: {"failed": bad_runs, "issues": [], "labels": [], "jobs": {}, "logs": {}}}
        )
        code, out, err = run_main(repeats.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posted, [])
        log = self.read_log()
        self.assertIn("invalid", log.lower())
        self.assertNotIn("../../", log)
        for path in client.paths:
            self.assertNotIn("..", path)

        good_runs = [
            repeat_run(102, created="2026-12-15T10:00:00Z"),
            repeat_run(101, created="2026-12-14T10:00:00Z"),
        ]
        client = RepeatFakeClient(
            {REPO: {"failed": good_runs, "issues": [], "labels": [],
                    "jobs": {"102": [{"id": "../../evil", "conclusion": "failure"}]}, "logs": {}}}
        )
        code, out, err = run_main(repeats.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.posted), 1)
        body = client.posted[0][1]["body"]
        self.assertNotIn("../../evil", body)
        self.assertIn("job id", body.lower())
        for path in client.paths:
            self.assertNotIn("..", path)

    def test_bad_run_date_is_skipped_plainly(self):
        runs = [
            repeat_run(102, created="not-a-date"),
            repeat_run(101, created="2026-12-14T10:00:00Z"),
        ]
        client = RepeatFakeClient(
            {REPO: {"failed": runs, "issues": [], "labels": [], "jobs": {}, "logs": {}}}
        )
        code, out, err = run_main(repeats.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posted, [])
        self.assertIn("date", self.read_log().lower())

    def test_same_time_runs_and_duplicate_open_issues_are_deterministic(self):
        runs = [
            repeat_run(101, created="2026-12-15T10:00:00Z"),
            repeat_run(102, created="2026-12-15T10:00:00Z"),
        ]
        client = RepeatFakeClient(
            {REPO: {"failed": runs, "issues": [], "labels": [],
                    "jobs": {"102": [{"id": 201, "conclusion": "failure"}], "101": [{"id": 200, "conclusion": "failure"}]},
                    "logs": {"201": "newest 102", "200": "older 101"}}}
        )
        code, out, err = run_main(repeats.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        body = client.posted[0][1]["body"]
        self.assertIn("actions/runs/102", body.split("Oldest failing run")[0])
        self.assertIn("actions/runs/101", body.split("Oldest failing run")[1])

        title = "Repeat failure: ci on main"
        issues = [
            {"number": 12, "title": title, "state": "open", "created_at": "2026-12-14T12:00:00Z"},
            {"number": 8, "title": title, "state": "open", "created_at": "2026-12-13T12:00:00Z"},
        ]
        client = RepeatFakeClient(
            {REPO: {"failed": runs, "issues": issues, "labels": [], "jobs": {}, "logs": {}}}
        )
        code, out, err = run_main(repeats.main, self.args(), client=client, now=NOW)
        self.assertEqual(code, 0, err)
        self.assertEqual(client.posted, [])
        self.assertIn("open issue #8 already exists", self.read_log())


def repeat_run(run_id, name="ci", created="2026-12-15T10:00:00Z"):
    return {
        "id": run_id,
        "name": name,
        "path": ".github/workflows/ci.yml",
        "head_sha": "abcdef1234567890",
        "created_at": created,
        "html_url": "https://github.com/%s/actions/runs/%s" % (REPO, run_id),
    }


class ExplodingRepeatClient:
    def get(self, path):
        raise AssertionError("network call: %s" % path)

    def post(self, path, payload):
        raise AssertionError("network call: %s" % path)

    def download(self, path):
        raise AssertionError("network call: %s" % path)


class RepeatFakeClient:
    def __init__(self, repos):
        self.repos = repos
        self.paths = []
        self.posted = []

    def parts(self, path):
        parsed = urllib.parse.urlsplit(path)
        parts = [part for part in parsed.path.split("/") if part]
        repo = parts[1] + "/" + parts[2]
        rest = "/".join(parts[3:])
        return repo, rest, urllib.parse.parse_qs(parsed.query)

    def get(self, path):
        self.paths.append(path)
        if ".." in path:
            raise AssertionError("unsafe path: %s" % path)
        repo, rest, query = self.parts(path)
        data = self.repos[repo]
        if rest == "actions/runs":
            if query.get("status", [""])[0] == "failure":
                return {"total_count": len(data["failed"]), "workflow_runs": data["failed"]}
            return {"workflow_runs": []}
        if rest.startswith("actions/runs/") and rest.endswith("/jobs"):
            run_id = rest.split("/")[2]
            jobs = data["jobs"].get(run_id, data["jobs"].get("*", []))
            return {"jobs": jobs}
        if rest == "issues":
            return data["issues"]
        if rest == "labels":
            return [{"name": name} for name in data["labels"]]
        raise AssertionError("unexpected path: %s" % path)

    def post(self, path, payload):
        self.paths.append(path)
        if ".." in path:
            raise AssertionError("unsafe path: %s" % path)
        repo, rest, _query = self.parts(path)
        if rest == "issues":
            self.posted.append((repo, payload))
            return {"number": 11, "html_url": "https://github.com/%s/issues/11" % repo}
        if rest.startswith("issues/") and rest.endswith("/comments"):
            return {}
        raise AssertionError("unexpected path: %s" % path)

    def download(self, path):
        self.paths.append(path)
        if ".." in path:
            raise AssertionError("unsafe path: %s" % path)
        repo, rest, _query = self.parts(path)
        job_id = rest.split("/")[2]
        logs = self.repos[repo]["logs"]
        if job_id not in logs:
            raise eco.ApiError("HTTP 404 on GET %s" % path)
        return logs[job_id].encode("utf-8")


class FirstReportHardeningTest(unittest.TestCase, ErrorLineMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        self.customers = os.path.join(self.base, "customers")
        self.folder = os.path.join(self.customers, "acme-widgets")
        os.makedirs(self.folder)
        self.readme = os.path.join(self.folder, "README.md")
        with open(self.readme, "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: acme/widgets\n\n"
                "- Repository: https://github.com/acme/widgets\n"
                "- Start date: 2026-12-01\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: not measured yet\n"
                "- Last monthly report: none\n\n## Fixed\n\n"
            )
        self.client = lambda repo: (
            [{"path": ".github/workflows/ci.yml", "text": GOOD_WORKFLOW}],
            [],
        )

    def args(self, *extra):
        return ["--repository", "acme/widgets", "--customers-dir", self.customers, "--date", DATE] + list(extra)

    def test_bad_arguments_and_dates_fail_plain_with_no_writes(self):
        for label, argv in (
            ("both inputs", [self.folder, "--repository", "acme/widgets", "--date", DATE]),
            ("no inputs", ["--date", DATE]),
            ("bad date", ["--repository", "acme/widgets", "--customers-dir", self.customers, "--date", "2026-13-40"]),
            ("compact date", ["--repository", "acme/widgets", "--customers-dir", self.customers, "--date", "20261201"]),
            ("bad repository", ["--repository", "../evil", "--customers-dir", self.customers, "--date", DATE]),
        ):
            with self.subTest(label=label):
                code, out, err = run_main(first_report.main, argv, client=self.client)
                self.assert_error(code, out, err)
                self.assertFalse(os.path.exists(os.path.join(self.folder, "FIRST-REPORT.md")))

    def test_missing_empty_binary_and_huge_readme_fail_plain_and_leave_inputs(self):
        report = os.path.join(self.folder, "FIRST-REPORT.md")
        self.assertFalse(os.path.exists(report))
        with open(self.readme, encoding="utf-8") as handle:
            original = handle.read()
        cases = (
            ("missing", None, False),
            ("empty", "", False),
            ("binary", b"\xff\xfe\x00bad", True),
            ("huge", "# Big\n- Repository: https://github.com/acme/widgets\n" + "x" * (first_report.MAX_INPUT_BYTES + 10), False),
        )
        for label, content, binary in cases:
            with self.subTest(label=label):
                if os.path.exists(self.readme):
                    os.remove(self.readme)
                if content is not None:
                    mode = "wb" if binary else "w"
                    with open(self.readme, mode, encoding=None if binary else "utf-8") as handle:
                        handle.write(content)
                code, out, err = run_main(
                    first_report.main,
                    [self.folder, "--date", DATE],
                    client=self.client,
                )
                self.assert_error(code, out, err, "README")
                self.assertFalse(os.path.exists(report))
                self.assertEqual(os.path.exists(os.path.join(self.folder, "state.txt")), False)
        with open(self.readme, "w", encoding="utf-8") as handle:
            handle.write(original)

    def test_output_symlinks_do_not_write_outside_the_customer_folder(self):
        outside = os.path.join(self.base, "outside.txt")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("keep me\n")
        report = os.path.join(self.folder, "FIRST-REPORT.md")
        os.symlink(outside, report)
        code, out, err = run_main(
            first_report.main, [self.folder, "--date", DATE], client=self.client
        )
        self.assert_error(code, out, err, "FIRST-REPORT")
        self.assertEqual(open(outside, encoding="utf-8").read(), "keep me\n")

        os.remove(report)
        os.remove(self.readme)
        os.symlink(outside, self.readme)
        code, out, err = run_main(
            first_report.main, [self.folder, "--date", DATE], client=self.client
        )
        self.assert_error(code, out, err, "README")
        self.assertEqual(open(outside, encoding="utf-8").read(), "keep me\n")


if __name__ == "__main__":
    unittest.main()
