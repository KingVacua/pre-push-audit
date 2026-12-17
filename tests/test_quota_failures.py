"""Tests for scripts/quota_failure.py and the K-30 quota classifier."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import quota_failure as quota  # noqa: E402


class FakeJobClient:
    def __init__(self, jobs, logs=None):
        self.jobs = jobs
        self.logs = logs or {}
        self.downloaded = []

    def get(self, path):
        return {"jobs": list(self.jobs)}

    def download(self, path):
        self.downloaded.append(path)
        job_id = path.split("/")[-2]
        if job_id not in self.logs:
            raise RuntimeError("HTTP 404 on GET %s" % path)
        return self.logs[job_id]


class QuotaClassifierTest(unittest.TestCase):
    def test_each_github_rate_limit_message_is_marked_as_quota(self):
        samples = [
            "Error: HTTP 403: rate limit exceeded\nProcess completed with exit code 1.",
            "HTTP 403: API rate limit exceeded\n",
            "HTTP 429: rate limit exceeded\n",
            "GET https://api.github.com/repos/KingVacua/Alpha 403 rate limit exceeded\n",
            "You have exceeded a secondary rate limit. Please wait a few minutes before you try again.",
            "gh: API rate limit exceeded for 203.0.113.7\n",
            "ERROR: API rate limit exceeded (HTTP 403)\n",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertTrue(quota.is_rate_limit_failure(sample))
                self.assertTrue(quota.quota_line(sample))

    def test_test_failure_that_mentions_the_api_is_not_quota(self):
        samples = [
            "FAILED tests/test_api.py::test_quota - AssertionError: HTTP 403 rate limit exceeded\n1 failed, 1 passed\n",
            "Traceback (most recent call last):\n"
            "  File \"tests/test_api.py\", line 10, in test_api\n"
            "AssertionError: API rate limit exceeded in fake response\n",
            "FAIL: test_rate_limit (tests.test_api.ApiTest)\nAssertionError: HTTP 429 rate limit exceeded\n",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertFalse(quota.is_rate_limit_failure(sample))

    def test_build_failure_that_mentions_the_api_is_not_quota(self):
        samples = [
            "Run npm run build\n"
            "npm ERR! build failed while calling https://api.github.com/repos/x/y\n"
            "BUILD FAILED\n",
            "Error: build failed: API rate limit exceeded\n",
            "compilation failed after HTTP 403 rate limit exceeded\n",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertFalse(quota.is_rate_limit_failure(sample))

    def test_later_real_failure_line_is_not_hidden_by_an_earlier_rate_limit_line(self):
        log = (
            "Error: HTTP 403: API rate limit exceeded\n"
            "Error: real check failed after the retry\n"
            "Process completed with exit code 1.\n"
        )
        self.assertFalse(quota.is_rate_limit_failure(log))

    def test_failure_without_rate_limit_message_is_not_quota(self):
        samples = [
            "Error: canon source cannot be reached: HTTP 403\n",
            "Error: local server returned HTTP 403 Forbidden\n",
            "Warning: API rate limit exceeded; retrying\nError: network unreachable\n",
            "",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertFalse(quota.is_rate_limit_failure(sample))

    def test_classify_run_requires_every_failed_job_to_be_quota(self):
        run = {"id": 500, "name": "ci"}
        jobs = [
            {"id": 1, "name": "checks", "conclusion": "failure"},
            {"id": 2, "name": "report", "conclusion": "failure"},
        ]
        quota_client = FakeJobClient(
            jobs,
            {
                "1": "HTTP 403: rate limit exceeded\n",
                "2": "You have exceeded a secondary rate limit.\n",
            },
        )
        self.assertEqual(
            quota.classify_run(quota_client, "KingVacua/Alpha", run),
            (True, "You have exceeded a secondary rate limit."),
        )
        mixed_client = FakeJobClient(
            jobs,
            {
                "1": "HTTP 403: rate limit exceeded\n",
                "2": "Error: real check failed\n",
            },
        )
        self.assertEqual(
            quota.classify_run(mixed_client, "KingVacua/Alpha", run),
            (False, ""),
        )

    def test_classify_run_treats_unreadable_log_as_a_real_failure(self):
        run = {"id": 500, "name": "ci"}
        jobs = [{"id": 1, "name": "checks", "conclusion": "failure"}]
        client = FakeJobClient(jobs, {})
        self.assertEqual(
            quota.classify_run(client, "KingVacua/Alpha", run), (False, "")
        )
        self.assertEqual(
            quota.classify_run(FakeJobClient(jobs), "KingVacua/Alpha", None),
            (False, ""),
        )

    def test_self_break_removing_the_rate_limit_message_stops_the_quota_mark(self):
        log = "Error: HTTP 403: rate limit exceeded\n"
        self.assertTrue(quota.is_rate_limit_failure(log))
        broken = log.replace(" rate limit exceeded", "")
        self.assertFalse(quota.is_rate_limit_failure(broken))

    def test_self_break_quota_warning_does_not_hide_a_real_failure(self):
        log = (
            "Warning: API rate limit exceeded; retrying\n"
            "FAILED tests/test_api.py::test_fetch - AssertionError: real break\n"
            "1 failed, 0 passed\n"
        )
        self.assertFalse(quota.is_rate_limit_failure(log))

    def test_quota_skip_line_is_one_plain_line_naming_quota(self):
        line = quota.quota_skip_line("KingVacua/Alpha run 12")
        self.assertEqual(line.count("\n"), 0)
        self.assertIn("Skipped KingVacua/Alpha run 12", line)
        self.assertIn("quota", line)
        self.assertIn("not a code break", line)


if __name__ == "__main__":
    unittest.main()
