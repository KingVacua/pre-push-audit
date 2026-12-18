#!/usr/bin/env python3
"""Tests for scripts/intake_live_check.py."""

import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import intake_live_check  # noqa: E402

RUNBOOK = os.path.join(ROOT, "docs", "SERVICE-RUNBOOK.md")


class FakeSender:
    """Fake HTTP sender that records calls and returns a status or raises."""

    def __init__(self, status=204, error=None):
        self.status = status
        self.error = error
        self.calls = []

    def __call__(self, url, data, headers, timeout):
        self.calls.append(
            {
                "url": url,
                "data": data,
                "headers": dict(headers),
                "timeout": timeout,
            }
        )
        if self.error is not None:
            raise self.error
        return self.status


class IntakeLiveCheckTest(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop(intake_live_check.TOKEN_ENV, None)
        self.addCleanup(os.environ.pop, "VACUA_INTAKE_TEST_SECRET", None)

    def run_main(self, args, sender, token=None):
        if token is None:
            os.environ.pop(intake_live_check.TOKEN_ENV, None)
        else:
            os.environ[intake_live_check.TOKEN_ENV] = token
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = intake_live_check.main(list(args), sender=sender)
        return code, out.getvalue(), err.getvalue()

    def test_token_unset_prints_plain_line_and_exits_zero(self):
        fake = FakeSender()
        code, out, err = self.run_main([], fake)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "")
        self.assertEqual(
            out, "Intake live check is off: VACUA_INTAKE_TOKEN is not set.\n"
        )
        self.assertEqual(fake.calls, [])

    def test_break_missing_token_never_fails_and_never_leaks_env_value(self):
        os.environ["VACUA_INTAKE_TEST_SECRET"] = "SECRET-ENV-VALUE-123"
        fake = FakeSender()
        code, out, err = self.run_main(
            ["--repo", "KingVacua/not-allowed-when-off"], fake
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(fake.calls, [])
        self.assertEqual(
            out, "Intake live check is off: VACUA_INTAKE_TOKEN is not set.\n"
        )
        self.assertNotIn("SECRET-ENV-VALUE-123", out + err)

    def test_token_set_posts_one_dispatch_and_prints_status_only(self):
        secret = "SECRET-TOKEN-VALUE-456"
        fake = FakeSender(status=204)
        code, out, err = self.run_main([], fake, token=secret)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out, "Intake live check: HTTP 204.\n")
        self.assertEqual(err, "")
        self.assertNotIn(secret, out + err)
        self.assertEqual(len(fake.calls), 1)
        call = fake.calls[0]
        self.assertEqual(
            call["url"],
            "https://api.github.com/repos/KingVacua/pre-push-audit/dispatches",
        )
        self.assertEqual(call["headers"]["Authorization"], "Bearer %s" % secret)
        payload = json.loads(call["data"].decode("utf-8"))
        self.assertEqual(payload["event_type"], "service-request")
        body = payload["client_payload"]
        self.assertEqual(
            set(body),
            {"name", "email", "repository", "note", "site_reference_id"},
        )
        self.assertEqual(body["email"], "intake-rehearsal@example.invalid")
        self.assertEqual(body["repository"], "EXAMPLE-intake/EXAMPLE-live-check")
        self.assertTrue(body["repository"].upper().startswith("EXAMPLE-"))
        self.assertIn("rehearsal", body["name"].lower())
        self.assertIn("rehearsal", body["note"].lower())
        self.assertEqual(body["site_reference_id"], "intake-live-check")

    def test_http_error_reports_status_only_and_fails(self):
        secret = "SECRET-TOKEN-VALUE-789"
        fake = FakeSender(status=403)
        code, out, err = self.run_main([], fake, token=secret)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out, "Intake live check: HTTP 403.\n")
        self.assertEqual(err, "")
        self.assertNotIn(secret, out + err)

    def test_sender_error_never_prints_exception_text_or_token(self):
        secret = "SECRET-TOKEN-VALUE-999"
        fake = FakeSender(error=RuntimeError("boom " + secret))
        code, out, err = self.run_main([], fake, token=secret)
        self.assertEqual(code, 1, out + err)
        self.assertIn("Intake live check failed: no HTTP status (RuntimeError).", err)
        self.assertNotIn("boom", out + err)
        self.assertNotIn(secret, out + err)

    def test_refuses_other_target_repository(self):
        secret = "SECRET-TOKEN-VALUE-111"
        fake = FakeSender()
        code, out, err = self.run_main(
            ["--repo", "KingVacua/other"], fake, token=secret
        )
        self.assertEqual(code, 2, out + err)
        self.assertEqual(out, "")
        self.assertIn("only targets KingVacua/pre-push-audit", err)
        self.assertEqual(fake.calls, [])
        self.assertNotIn(secret, out + err)

    def test_refuses_real_looking_customer_email(self):
        secret = "SECRET-TOKEN-VALUE-222"
        for email in (
            "sam@example.com",
            "intake-rehearsal@example.com",
            "customer@real-site.org",
        ):
            with self.subTest(email):
                fake = FakeSender()
                code, out, err = self.run_main(
                    ["--email", email], fake, token=secret
                )
                self.assertEqual(code, 2, out + err)
                self.assertEqual(out, "")
                self.assertIn("marked rehearsal email", err)
                self.assertEqual(fake.calls, [])
                self.assertNotIn(secret, out + err)

    def test_refuses_non_rehearsal_payload_repository(self):
        secret = "SECRET-TOKEN-VALUE-333"
        for repository in ("acme/widgets", "acme/EXAMPLE-widgets"):
            with self.subTest(repository):
                fake = FakeSender()
                code, out, err = self.run_main(
                    ["--repository", repository], fake, token=secret
                )
                self.assertEqual(code, 2, out + err)
                self.assertEqual(out, "")
                self.assertIn("EXAMPLE- rehearsal repository", err)
                self.assertEqual(fake.calls, [])
                self.assertNotIn(secret, out + err)

    def test_default_sender_returns_http_error_status(self):
        url = "https://api.github.com/repos/KingVacua/pre-push-audit/dispatches"
        error = urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
        with mock.patch.object(
            intake_live_check.urllib.request, "urlopen", side_effect=error
        ):
            status = intake_live_check.default_sender(
                url, b"{}", {"Authorization": "Bearer secret"}
            )
        self.assertEqual(status, 403)

    def test_runbook_has_exact_command_and_token_scope(self):
        with open(RUNBOOK, encoding="utf-8") as handle:
            runbook = handle.read()
        self.assertIn("python3 scripts/intake_live_check.py", runbook)
        self.assertIn("VACUA_INTAKE_TOKEN", runbook)
        self.assertIn("Contents read and write", runbook)
        self.assertIn("KingVacua/pre-push-audit", runbook)


if __name__ == "__main__":
    unittest.main()
