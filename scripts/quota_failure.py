#!/usr/bin/env python3
"""Mark failed run logs that are only a GitHub API rate-limit (quota) failure.

This is the small shared classifier for K-30. A failed job or run is marked as
quota only when its failure line matches a GitHub rate-limit message:

- HTTP 403 or 429 together with a rate-limit message,
- a secondary rate-limit message, or
- an API rate limit exceeded message.

A test assertion or build error is never marked, even when its log mentions
GitHub or the API. A warning or retry line is not a failure line. A job log
that cannot be read is not evidence of quota and stays a real failure. The
classifier does not excuse a failure that does not show one of these rate-limit
messages, so a job that does not call the GitHub API keeps its real failure.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import io
import re
import zipfile

import report_safety as safety

FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
JOB_CONCLUSIONS = {"failure", "timed_out", "cancelled"}
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TIMESTAMP_PREFIX_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s*"
)
RATE_LIMIT_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:403|429)\b[^\n]*\brate[\s_-]?limit\b"
    r"|\brate[\s_-]?limit\b[^\n]*\b(?:403|429)\b"
    r"|\bsecondary[\s_-]+rate[\s_-]?limit\b"
    r"|\bapi[\s_-]+rate[\s_-]?limit[\s_-]+exceeded\b"
    r")"
)
RATE_WARNING_RE = re.compile(r"(?i)\b(?:warning|warn|retrying|will retry)\b")
ERROR_LINE_RE = re.compile(
    r"(?i)(?:\berror\b|\bfailed\b|\bfailure\b|\bfatal\b|\bexception\b|"
    r"\btraceback\b|::error|\b(?:403|429)\b|rate[\s_-]?limit|\bexit code\b)"
)
GENERIC_FAILURE_RE = re.compile(
    r"(?i)^(?:(?:error)\s*:?\s*)?(?:process completed with )?exit code\s+\d+\.?$"
    r"|^process completed with exit code\s+\d+\.?$"
)
TEST_BUILD_FAILURE_RE = re.compile(
    r"(?im)(?:"
    r"^\s*(?:FAILED|FAIL)\s+(?:tests?/|test_|\S+\.py::|\S+::)"
    r"|^\s*FAILED\s*\("
    r"|^\s*={2,}\s*FAILURES\s*={2,}"
    r"|\bAssertionError\b"
    r"|^\s*E\s{2,}\S"
    r"|^\s*FAIL:\s+\S"
    r"|^\s*ERROR:\s+(?:test_|\S+\s+\()"
    r"|\bBUILD FAILED\b"
    r"|\bbuild failed\b"
    r"|\bcompilation failed\b"
    r"|\bfailed to compile\b"
    r"|^\s*npm ERR!"
    r"|\bTest Failed\b"
    r"|\b\d+\s+failed(?:,\s*\d+\s+\w+)+"
    r"|\bFAILED\s*\((?:failures|errors)="
    r")"
)
TEST_BUILD_LINE_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:pytest|unittest|assertionerror|assert(?:ion)?|compil(?:e|er|ation))\b"
    r"|\bbuild\b"
    r"|\btests?/|\btest_[a-z0-9_]+"
    r"|^\s*(?:FAILED|FAIL|ERROR)\s+"
    r")"
)


class BudgetStop(Exception):
    """The audit reached its API request budget and stops collecting runs."""


def jobs_data(client, repo, run_id):
    """Read one run's jobs once per report, keyed by repo and run id."""
    cache = getattr(client, "_red_runs_jobs_cache", None)
    if not isinstance(cache, dict):
        cache = {}
        try:
            setattr(client, "_red_runs_jobs_cache", cache)
        except Exception:  # noqa: BLE001 - a read-only client simply skips the cache
            pass
    key = (repo, str(run_id))
    if isinstance(cache, dict) and key in cache:
        return cache[key]
    data = client.get(
        "/repos/%s/actions/runs/%s/jobs?%s"
        % (repo, run_id, "filter=latest&per_page=100")
    )
    if isinstance(cache, dict):
        cache[key] = data
    return data


def clean_log_line(line):
    """One readable log line without ANSI color codes or a timestamp prefix."""
    text = ANSI_RE.sub("", str(line or "")).replace("\ufeff", "")
    text = TIMESTAMP_PREFIX_RE.sub("", text).strip()
    text = text.replace("##[error]", "").strip()
    return " ".join(text.split())


def _clean_lines(log_text):
    return [clean_log_line(raw) for raw in str(log_text or "").splitlines()]


def quota_line(log_text):
    """Return the rate-limit failure line from a log, or an empty string.

    A log with a test or build failure is never quota. Test/build failure lines
    and warning/retry lines are not treated as rate-limit failure lines.
    """
    lines = [line for line in _clean_lines(log_text) if line]
    if not lines:
        return ""
    if any(TEST_BUILD_FAILURE_RE.search(line) for line in lines):
        return ""
    strong = [
        line
        for line in lines
        if not GENERIC_FAILURE_RE.match(line) and ERROR_LINE_RE.search(line)
    ]
    if not strong:
        return ""
    line = strong[-1]
    if RATE_WARNING_RE.search(line):
        return ""
    if TEST_BUILD_LINE_RE.search(line):
        return ""
    return line if RATE_LIMIT_RE.search(line) else ""


def is_rate_limit_failure(log_text):
    """True only when the failure line is a GitHub API rate-limit message."""
    return bool(quota_line(log_text))


def decode_log(raw):
    """Decode a job log, including a ZIP archive when GitHub returns one."""
    if isinstance(raw, str):
        return raw
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        return ""
    data = bytes(raw or b"")
    if data[:2] == b"PK":
        pieces = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for name in sorted(archive.namelist()):
                    if name.endswith("/"):
                        continue
                    try:
                        pieces.append(archive.read(name).decode("utf-8", "replace"))
                    except Exception:  # noqa: BLE001 - skip an unreadable member
                        continue
        except Exception:  # noqa: BLE001 - an unreadable archive is not quota
            return ""
        return "\n".join(pieces)
    return data.decode("utf-8", "replace")


def classify_run(client, repo, run):
    """Return (is_quota, matched_line) for one failed workflow run.

    The run is quota only when every failed job has a rate-limit failure line.
    Unreadable jobs, missing logs and jobs with no failed conclusion stay real
    failures so a break is never hidden.
    """
    if not isinstance(run, dict):
        return False, ""
    conclusion = str(run.get("conclusion") or "").lower()
    if conclusion and conclusion not in JOB_CONCLUSIONS:
        return False, ""
    run_id = run.get("id")
    if run_id is None:
        return False, ""
    try:
        run_id = safety.positive_id(run_id, "run id")
        repo = safety.validate_repo_name(repo)
    except ValueError:
        return False, ""
    download = getattr(client, "download", None)
    if not callable(download):
        return False, ""
    try:
        data = jobs_data(client, repo, run_id)
    except BudgetStop:
        raise
    except Exception:  # noqa: BLE001 - unreadable jobs stay a real failure
        return False, ""
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return False, ""
    failed = []
    seen_jobs = set()
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if str(job.get("conclusion") or "").lower() not in FAILED_CONCLUSIONS:
            continue
        job_id = job.get("id")
        if (
            job_id is None
            or isinstance(job_id, (dict, list, bool))
            or str(job_id).strip() == ""
        ):
            return False, ""
        try:
            job_id = safety.positive_id(job_id, "job id")
        except ValueError:
            return False, ""
        key = str(job_id)
        if key in seen_jobs:
            continue
        seen_jobs.add(key)
        failed.append(job_id)
    if not failed:
        return False, ""
    matched = ""
    for job_id in failed:
        try:
            raw = download(
                "/repos/%s/actions/jobs/%s/logs" % (repo, str(job_id).strip())
            )
        except BudgetStop:
            raise
        except Exception:  # noqa: BLE001 - unreadable log stays a real failure
            return False, ""
        line = quota_line(decode_log(raw))
        if not line:
            return False, ""
        matched = line
    return True, matched


def quota_skip_line(subject):
    """One plain line that says a failed run was skipped as API quota."""
    text = " ".join(str(subject or "").split()) or "unknown run"
    return "Skipped %s: GitHub API rate limit (quota), not a code break." % text
