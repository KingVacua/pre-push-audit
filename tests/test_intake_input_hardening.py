#!/usr/bin/env python3
"""Red-team tests for public visitor input on the customer intake path."""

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

import add_customer_from_request as onboarding  # noqa: E402
import customer_rehearsal  # noqa: E402
import customers_watch  # noqa: E402
import first_report  # noqa: E402
import intake_rehearsal  # noqa: E402
import new_customer_issue  # noqa: E402

CLEAN_WORKFLOW = """# Purpose: Run the checks.
# State: live
name: ci
on:
  push:
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
      - run: echo ok
"""
REPO = "KingVacua/pre-push-audit"
CUSTOMER = "acme/widgets"
FOLDER = "acme-widgets"
DATE = "2026-12-01"


class InputHardeningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self._saved_output = os.environ.get("GITHUB_OUTPUT")
        self._saved_token = os.environ.get("GH_TOKEN")
        os.environ["GITHUB_OUTPUT"] = os.path.join(self.root, "github-output.txt")
        os.environ.pop("GH_TOKEN", None)
        self.addCleanup(self.restore_env)
        self._counter = 0

    def restore_env(self):
        if self._saved_output is None:
            os.environ.pop("GITHUB_OUTPUT", None)
        else:
            os.environ["GITHUB_OUTPUT"] = self._saved_output
        if self._saved_token is None:
            os.environ.pop("GH_TOKEN", None)
        else:
            os.environ["GH_TOKEN"] = self._saved_token

    def fresh_dir(self, label):
        self._counter += 1
        path = os.path.join(self.root, "%02d-%s" % (self._counter, label))
        os.makedirs(path)
        return path

    def write_request(self, directory, payload):
        path = os.path.join(directory, "request.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        return path

    def call(self, function, args, **kwargs):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = function(list(args), **kwargs)
        return code, out.getvalue(), err.getvalue()

    def add_request(self, directory, payload, customers=None, extra=()):
        request_path = self.write_request(directory, payload)
        customers = customers or os.path.join(directory, "customers")
        code, out, err = self.call(
            onboarding.main,
            [
                "--request",
                request_path,
                "--customers-dir",
                customers,
                "--date",
                DATE,
            ]
            + list(extra),
        )
        return code, out, err, customers

    def folders(self, customers):
        if not os.path.isdir(customers):
            return []
        return sorted(
            name
            for name in os.listdir(customers)
            if os.path.isdir(os.path.join(customers, name))
        )

    def assert_no_folder(self, customers):
        self.assertEqual(self.folders(customers), [])

    def valid_payload(self, **overrides):
        payload = {
            "name": "Sam Reader",
            "email": "sam@example.com",
            "repository": CUSTOMER,
            "note": "Please check this.",
        }
        payload.update(overrides)
        return payload

    def repo_client(self, repository=CUSTOMER):
        return customer_rehearsal.FakeRepoClient(
            {
                repository: {
                    "workflows": {".github/workflows/ci.yml": CLEAN_WORKFLOW},
                    "tests": ["tests/test_app.py"],
                }
            }
        )

    def test_path_traversal_repository_and_name_stay_inside_customers(self):
        bad_repositories = (
            "../../etc",
            "..\\..\\etc",
            "C:\\evil\\repo",
            "C:/evil/repo",
            "acme/widgets/extra",
            "../x",
            "./x",
            "owner/..",
            "owner/.",
        )
        for value in bad_repositories:
            with self.subTest(repository=value):
                directory = self.fresh_dir("bad-repo")
                code, out, err, customers = self.add_request(
                    directory, self.valid_payload(repository=value)
                )
                self.assertEqual(code, 2, out + err)
                lines = err.strip().splitlines()
                self.assertEqual(len(lines), 1, err)
                self.assertTrue(lines[0].startswith("Refused: "), lines[0])
                self.assert_no_folder(customers)
                self.assertFalse(os.path.exists(os.path.join(directory, "etc")))
                self.assertFalse(os.path.exists(os.path.join(self.root, "etc")))

        directory = self.fresh_dir("leading-slash")
        payload = self.valid_payload(repository="/acme/widgets")
        code, out, err, customers = self.add_request(directory, payload)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.folders(customers), [FOLDER])
        folder = os.path.join(customers, FOLDER)
        self.assertEqual(
            os.path.commonpath([os.path.abspath(customers), os.path.abspath(folder)]),
            os.path.abspath(customers),
        )
        self.assertIn("Repository: acme/widgets", out)
        self.assertIn("Customer folder: %s" % folder, out)
        with open(os.path.join(customers, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(index["customers"][0]["folder"], FOLDER)
        self.assertEqual(index["customers"][0]["repository"], CUSTOMER)

        directory = self.fresh_dir("traversal-name")
        payload = self.valid_payload(name="../../etc/passwd")
        code, out, err, customers = self.add_request(directory, payload)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.folders(customers), [FOLDER])
        self.assertFalse(os.path.exists(os.path.join(directory, "passwd")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "passwd")))

    def test_hostile_text_is_plain_capped_and_does_not_break_outputs(self):
        directory = self.fresh_dir("hostile-text")
        name = (
            'Evil\n# Heading <script>alert(1)</script> @victim `name` '
            + "N" * 100
        )
        note = (
            "Hi\r\n@team [click](https://evil.example) <b>bold</b> "
            '`code` "quoted" ' + "x" * 1900
        )
        payload = self.valid_payload(name=name, note=note)
        code, out, err, customers = self.add_request(directory, payload)
        self.assertEqual(code, 0, out + err)
        folder = os.path.join(customers, FOLDER)
        self.assertTrue(os.path.isdir(folder))

        repo = self.repo_client()
        code, out, err = self.call(
            first_report.main,
            ["--repository", CUSTOMER, "--customers-dir", customers, "--date", DATE],
            client=repo,
        )
        self.assertEqual(code, 0, out + err)
        report_path = os.path.join(folder, "FIRST-REPORT.md")
        with open(report_path, encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("# First report for acme/widgets", report)
        self.assertNotIn("<script>", report)
        self.assertNotIn("@victim", report)
        self.assertNotIn("\r", report)

        issues = intake_rehearsal.FakeIssueClient()
        request_path = os.path.join(directory, "request.json")
        code, out, err = self.call(
            new_customer_issue.main,
            [
                "--request",
                request_path,
                "--repository",
                CUSTOMER,
                "--folder",
                folder,
                "--report-path",
                report_path,
                "--repo",
                REPO,
            ],
            client=issues,
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(issues.issues), 1)
        issue = issues.issues[0]
        body = issue["body"]
        self.assertEqual(issue["title"], "New customer: acme/widgets")
        self.assertTrue(body.startswith("<!-- new-customer:acme-widgets -->\n"))
        self.assertNotIn("\r", body)
        self.assertNotIn("\n# Heading", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn("`", body)
        self.assertNotIn("@victim", body)
        self.assertNotIn("@team", body)
        self.assertNotIn("](https://evil.example)", body)
        self.assertNotIn("evil.example", body)
        self.assertIn("Evil Heading", body)
        self.assertIn("Hi team click bold", body)
        self.assertLessEqual(body.count("N"), onboarding.MAX_NAME_LENGTH)
        self.assertLessEqual(len(body.split("Note: ", 1)[1].split("\n", 1)[0]), onboarding.MAX_NOTE_LENGTH)
        capped = new_customer_issue.render_body(
            CUSTOMER,
            FOLDER,
            report_path,
            name="N" * (onboarding.MAX_NAME_LENGTH + 500),
            note="x" * (onboarding.MAX_NOTE_LENGTH + 500),
        )
        name_line = [line for line in capped.splitlines() if line.startswith("Customer name: ")][0]
        note_line = [line for line in capped.splitlines() if line.startswith("Note: ")][0]
        self.assertEqual(len(name_line), len("Customer name: ") + onboarding.MAX_NAME_LENGTH)
        self.assertEqual(len(note_line), len("Note: ") + onboarding.MAX_NOTE_LENGTH)

        repo = self.repo_client()
        code, out, err = self.call(
            customers_watch.main,
            ["--customers-dir", customers, "--date", "2026-12-18"],
            client=repo,
        )
        self.assertEqual(code, 0, out + err)
        month = "2026-12"
        mail_path = os.path.join(folder, "reports", month + "-mail.txt")
        with open(mail_path, encoding="utf-8") as handle:
            mail = handle.read()
        self.assertEqual(customers_watch.mail_problems(month, mail), [])
        self.assertNotIn("@victim", mail)
        self.assertNotIn("<script>", mail)
        self.assertNotIn("evil.example", mail)
        self.assertNotIn("N" * 201, mail)

        for repository in (
            "acme/widgets\nBcc: evil",
            "acme/widgets`id`",
            "acme/widgets@evil",
            "acme/widgets<script>",
        ):
            with self.subTest(repository=repository):
                case = self.fresh_dir("hostile-repo")
                code, out, err, bad_customers = self.add_request(
                    case, self.valid_payload(repository=repository)
                )
                self.assertEqual(code, 2, out + err)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertTrue(err.startswith("Refused: "), err)
                self.assert_no_folder(bad_customers)

    def test_email_parsing_accepts_odd_valid_and_refuses_header_injection(self):
        valid = (
            "User.Name+tag@Example.COM",
            "o'hara@example.co.uk",
            "first_last-1@sub.example-domain.org",
            "a@b.co",
        )
        for index, email in enumerate(valid):
            with self.subTest(valid=email):
                directory = self.fresh_dir("valid-email")
                payload = self.valid_payload(
                    email=email, repository="acme/valid-%d" % index
                )
                code, out, err, customers = self.add_request(directory, payload)
                self.assertEqual(code, 0, out + err)
                self.assertEqual(self.folders(customers), ["acme-valid-%d" % index])

        invalid = (
            "sam@example.com,evil@example.com",
            "sam@example.com;evil@example.com",
            "sam@example.com\r\nBcc: evil@example.com",
            "sam@example.com\n",
            "a,b@example.com",
            "a;b@example.com",
            "not-an-email",
            "a@b",
            "a@-b.com",
            "a@b-.com",
            "a@b..com",
            ".a@example.com",
            "a..b@example.com",
            "a b@example.com",
            "@example.com",
            "a@@example.com",
        )
        for index, email in enumerate(invalid):
            with self.subTest(invalid=email):
                directory = self.fresh_dir("bad-email")
                payload = self.valid_payload(
                    email=email, repository="acme/bad-%d" % index
                )
                code, out, err, customers = self.add_request(directory, payload)
                self.assertEqual(code, 2, out + err)
                lines = err.strip().splitlines()
                self.assertEqual(len(lines), 1, err)
                self.assertTrue(lines[0].startswith("Refused: "), lines[0])
                self.assertIn("email", lines[0])
                self.assert_no_folder(customers)

        directory = self.fresh_dir("bad-email-issue")
        request_path = self.write_request(
            directory,
            self.valid_payload(email="sam@example.com,evil@example.com"),
        )
        issues = intake_rehearsal.FakeIssueClient()
        code, out, err = self.call(
            new_customer_issue.main,
            [
                "--request",
                request_path,
                "--repository",
                CUSTOMER,
                "--repo",
                REPO,
            ],
            client=issues,
        )
        self.assertEqual(code, 2, out + err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("Refused: email must be one plain address.", err)
        self.assertEqual(issues.issues, [])

    def test_case_and_url_forms_resolve_to_one_customer_folder(self):
        directory = self.fresh_dir("url-forms")
        customers = os.path.join(directory, "customers")
        forms = (
            "owner/repo",
            "Owner/Repo",
            "OWNER/REPO",
            "https://github.com/owner/repo",
            "https://github.com/Owner/Repo.git",
            "https://github.com/owner/repo?tab=readme",
            "https://github.com/OWNER/REPO/?tab=readme",
            "github.com/Owner/Repo/",
            "http://www.github.com/Owner/Repo.git?x=1",
        )
        for value in forms:
            with self.subTest(repository=value):
                code, out, err, _ = self.add_request(
                    directory,
                    self.valid_payload(repository=value),
                    customers=customers,
                )
                self.assertEqual(code, 0, out + err)
                self.assertIn("Repository: owner/repo", out)
                self.assertIn("Customer folder: %s" % os.path.join(customers, "owner-repo"), out)
                self.assertEqual(
                    sorted(
                        name
                        for name in os.listdir(customers)
                        if os.path.isdir(os.path.join(customers, name))
                    ),
                    ["owner-repo"],
                )
        with open(os.path.join(customers, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        self.assertEqual(len(index["customers"]), 1)
        self.assertEqual(index["customers"][0]["folder"], "owner-repo")
        self.assertEqual(index["customers"][0]["repository"], "owner/repo")

        code, out, err, _ = self.add_request(
            directory,
            self.valid_payload(repository="Owner/Repo"),
            customers=customers,
            extra=("--refuse-existing",),
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn(
            "already has customer folder owner-repo in the index.", err
        )

    def test_existing_mixed_case_folder_is_not_duplicated(self):
        directory = self.fresh_dir("mixed-case-existing")
        customers = os.path.join(directory, "customers")
        old_folder = os.path.join(customers, "KingVacua-pre-push-audit")
        os.makedirs(old_folder)
        with open(os.path.join(old_folder, "README.md"), "w", encoding="utf-8") as handle:
            handle.write(
                "# Customer: KingVacua/pre-push-audit\n\n"
                "- Repository: https://github.com/KingVacua/pre-push-audit\n"
                "- Start date: 2026-12-01\n"
                "- Price: $19.77 per month\n"
                "- Day 1 findings: not measured yet\n"
                "- Last monthly report: none\n"
            )
        with open(os.path.join(old_folder, "state.txt"), "w", encoding="utf-8") as handle:
            handle.write(onboarding.WAITING + "\n")
        with open(os.path.join(customers, "index.json"), "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "updated": "2026-12-16T12:05:14Z",
                    "customers": [
                        {
                            "folder": "KingVacua-pre-push-audit",
                            "repository": "KingVacua/pre-push-audit",
                            "state": onboarding.WAITING,
                            "updated": "2026-12-16T12:05:14Z",
                        }
                    ],
                },
                handle,
            )
        code, out, err, _ = self.add_request(
            directory,
            self.valid_payload(repository="kingvacua/PRE-PUSH-AUDIT"),
            customers=customers,
            extra=("--refuse-existing",),
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn(
            "already has customer folder KingVacua-pre-push-audit in the index.",
            err,
        )
        self.assertEqual(
            sorted(
                name
                for name in os.listdir(customers)
                if os.path.isdir(os.path.join(customers, name))
            ),
            ["KingVacua-pre-push-audit"],
        )

    def test_unicode_names_get_a_safe_folder_and_working_report(self):
        directory = self.fresh_dir("unicode-name")
        code, out, err, customers = self.add_request(
            directory,
            self.valid_payload(name="José 😀"),
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.folders(customers), [FOLDER])
        folder = os.path.join(customers, FOLDER)
        self.assertRegex(os.path.basename(folder), r"^[A-Za-z0-9._-]+$")
        repo = self.repo_client()
        code, out, err = self.call(
            first_report.main,
            ["--repository", CUSTOMER, "--customers-dir", customers, "--date", DATE],
            client=repo,
        )
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(folder, "FIRST-REPORT.md"), encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("# First report for acme/widgets", report)
        with open(os.path.join(folder, "state.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), onboarding.READY)

        directory = self.fresh_dir("unicode-normalized")
        customers = os.path.join(directory, "customers")
        for name in ("José 😀", "Jose\u0301 😀"):
            code, out, err, _ = self.add_request(
                directory,
                self.valid_payload(name=name),
                customers=customers,
            )
            self.assertEqual(code, 0, out + err)
        self.assertEqual(
            sorted(
                name
                for name in os.listdir(customers)
                if os.path.isdir(os.path.join(customers, name))
            ),
            [FOLDER],
        )

        directory = self.fresh_dir("unicode-repo")
        customers = os.path.join(directory, "customers")
        for repository, expected in (
            ("café/widgets", "cafe/widgets"),
            ("cafe\u0301/widgets", "cafe/widgets"),
            ("acme/widget😀", "acme/widget"),
        ):
            with self.subTest(repository=repository):
                code, out, err, _ = self.add_request(
                    directory,
                    self.valid_payload(repository=repository),
                    customers=customers,
                )
                self.assertEqual(code, 0, out + err)
                self.assertIn("Repository: %s" % expected, out)
        self.assertEqual(
            self.folders(customers),
            ["acme-widget", "cafe-widgets"],
        )
        folder = os.path.join(customers, "cafe-widgets")
        repo = self.repo_client("cafe/widgets")
        code, out, err = self.call(
            first_report.main,
            ["--repository", "café/widgets", "--customers-dir", customers, "--date", DATE],
            client=repo,
        )
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.isfile(os.path.join(folder, "FIRST-REPORT.md")))

    def test_very_large_inputs_are_refused_before_any_folder_is_made(self):
        cases = (
            (
                "long name",
                self.valid_payload(name="n" * (onboarding.MAX_NAME_LENGTH + 1)),
                "name is longer than %d characters" % onboarding.MAX_NAME_LENGTH,
            ),
            (
                "long note",
                self.valid_payload(note="x" * (onboarding.MAX_NOTE_LENGTH + 1)),
                "note is longer than %d characters" % onboarding.MAX_NOTE_LENGTH,
            ),
            (
                "long email",
                self.valid_payload(email=("a" * 250) + "@example.com"),
                "email must be one plain address",
            ),
            (
                "long site reference",
                self.valid_payload(
                    site_reference_id="r" * (onboarding.MAX_SITE_REFERENCE_LENGTH + 1)
                ),
                "site_reference_id is longer than %d characters"
                % onboarding.MAX_SITE_REFERENCE_LENGTH,
            ),
            (
                "long repository part",
                self.valid_payload(repository=("a" * 101) + "/widgets"),
                "repository must be written as owner/repo",
            ),
        )
        for label, payload, expected in cases:
            with self.subTest(case=label):
                directory = self.fresh_dir("large-input")
                code, out, err, customers = self.add_request(directory, payload)
                self.assertEqual(code, 2, out + err)
                lines = err.strip().splitlines()
                self.assertEqual(len(lines), 1, err)
                self.assertTrue(lines[0].startswith("Refused: "), lines[0])
                self.assertIn(expected, lines[0])
                self.assert_no_folder(customers)
                self.assertFalse(os.path.exists(os.path.join(directory, "customers")))
                self.assertEqual(
                    sorted(os.listdir(directory)),
                    ["request.json"],
                )


if __name__ == "__main__":
    unittest.main()
