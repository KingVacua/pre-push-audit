#!/usr/bin/env python3
"""Tests for the shared GitHub request retry layer (K-166)."""

import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import github_request  # noqa: E402
import pr_preflight  # noqa: E402
import schedule_health  # noqa: E402


class Response:
    def __init__(self, payload, status=200):
        if isinstance(payload, (bytes, bytearray)):
            self.data = bytes(payload)
        else:
            self.data = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self, size=None):
        if size is None:
            return self.data
        return self.data[:size]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def http_error(url, code, headers=None, reason="Error"):
    return urllib.error.HTTPError(
        url,
        code,
        reason,
        headers or {},
        io.BytesIO(b'{"message": "rate limit"}'),
    )


class GithubRequestTest(unittest.TestCase):
    def test_403_retries_with_retry_after_and_succeeds(self):
        calls = []
        sleeps = []

        def opener(request, timeout=30):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise http_error(
                    request.full_url,
                    403,
                    {"x-ratelimit-remaining": "0", "retry-after": "2"},
                    "Forbidden",
                )
            return Response({"ok": True})

        raw = github_request.request_bytes(
            "https://api.github.com/x",
            opener=opener,
            retry_attempts=3,
            base_delay=0.5,
            sleep=sleeps.append,
        )
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [2.0])

    def test_429_uses_backoff_when_no_header_is_present(self):
        calls = []
        sleeps = []

        def opener(request, timeout=30):
            calls.append(request.full_url)
            if len(calls) < 3:
                raise http_error(request.full_url, 429, {}, "Too Many Requests")
            return Response({"ok": True})

        raw = github_request.request_bytes(
            "https://api.github.com/x",
            opener=opener,
            retry_attempts=3,
            base_delay=0.25,
            sleep=sleeps.append,
        )
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [0.25, 0.5])

    def test_403_after_retries_keeps_the_reason_and_headers(self):
        calls = []
        sleeps = []

        def opener(request, timeout=30):
            calls.append(request.full_url)
            raise http_error(
                request.full_url,
                403,
                {"X-RateLimit-Remaining": "0", "Retry-After": "1"},
                "Forbidden",
            )

        with self.assertRaises(github_request.RequestFailed) as caught:
            github_request.request_bytes(
                "https://api.github.com/x",
                opener=opener,
                retry_attempts=2,
                base_delay=0.25,
                sleep=sleeps.append,
            )
        error = caught.exception
        self.assertEqual(error.code, 403)
        self.assertEqual(error.attempts, 2)
        self.assertIn("HTTP 403 on GET https://api.github.com/x", str(error))
        self.assertIn("x-ratelimit-remaining=0", str(error))
        self.assertIn("retry-after=1", str(error))
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [1.0])

    def test_rate_limit_header_values_are_read_case_insensitively(self):
        headers = {"X-RateLimit-Remaining": "0", "Retry-After": "4"}
        self.assertEqual(github_request.header_value(headers, "x-ratelimit-remaining"), "0")
        self.assertEqual(github_request.header_value(headers, "retry-after"), "4")
        self.assertEqual(
            github_request.rate_limit_headers(headers),
            {"x-ratelimit-remaining": "0", "retry-after": "4"},
        )

    def test_schedule_health_403_retries_then_succeeds(self):
        calls = []

        def opener(request, timeout=10):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise http_error(
                    request.full_url,
                    403,
                    {"x-ratelimit-remaining": "0", "retry-after": "0"},
                )
            return Response({"workflow_runs": []})

        client = schedule_health.Client(
            "t", opener=opener, retry_attempts=3, retry_delay=0
        )
        self.assertEqual(
            client.list_runs("KingVacua/Orca", "heartbeat.yml"), []
        )
        self.assertEqual(client.calls, 2)
        self.assertEqual(len(calls), 2)

    def test_schedule_health_403_after_retries_is_plain_api_error(self):
        def opener(request, timeout=10):
            raise http_error(
                request.full_url,
                403,
                {"x-ratelimit-remaining": "0", "retry-after": "0"},
            )

        client = schedule_health.Client(
            "t", opener=opener, retry_attempts=2, retry_delay=0
        )
        with self.assertRaises(schedule_health.ApiError) as caught:
            client.list_runs("KingVacua/Orca", "heartbeat.yml")
        self.assertEqual(client.calls, 2)
        self.assertIn("HTTP 403", str(caught.exception))
        self.assertIn("x-ratelimit-remaining=0", str(caught.exception))

    def test_pr_preflight_client_get_retries_403_then_succeeds(self):
        calls = []

        def fake_urlopen(request, timeout=30):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise http_error(
                    request.full_url,
                    403,
                    {"x-ratelimit-remaining": "0", "retry-after": "0"},
                )
            return Response([{"number": 7, "state": "open"}])

        client = pr_preflight.Client("token")
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            pulls = client.get("/repos/KingVacua/Orca/pulls?state=open")
        self.assertEqual(pulls, [{"number": 7, "state": "open"}])
        self.assertEqual(len(calls), 2)

    def test_pr_preflight_403_after_retries_is_not_marked_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = os.path.join(tmp, "contract.json")
            with open(contract, "w", encoding="utf-8") as handle:
                json.dump(
                    {"repos": {"KingVacua/Fixture": {"role": "app", "needs": []}}},
                    handle,
                )
            calls = []

            def fake_urlopen(request, timeout=30):
                calls.append(request.full_url)
                raise http_error(
                    request.full_url,
                    403,
                    {"x-ratelimit-remaining": "0", "retry-after": "0"},
                    "Forbidden",
                )

            out = io.StringIO()
            err = io.StringIO()
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                with mock.patch("time.sleep", lambda _seconds: None):
                    with mock.patch.dict(
                        os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": ""}, clear=False
                    ):
                        import contextlib

                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = pr_preflight.main(
                                [
                                    "--all-repos",
                                    "--contract",
                                    contract,
                                    "--issue-repo",
                                    "KingVacua/pre-push-audit",
                                    "--no-issue",
                                ],
                                now=dt.datetime(
                                    2026, 12, 29, 3, 0, tzinfo=dt.timezone.utc
                                ),
                            )
            combined = out.getvalue() + err.getvalue()
            self.assertEqual(code, 2, combined)
            self.assertGreaterEqual(len(calls), 2)
            self.assertIn("Scan error:", combined)
            self.assertIn("HTTP 403", combined)
            self.assertIn("not marked clean", combined)
            self.assertNotIn("no open pull request finding", combined)


if __name__ == "__main__":
    unittest.main()
