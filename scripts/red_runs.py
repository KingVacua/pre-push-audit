#!/usr/bin/env python3
"""Repeat the red-runs audit outside the current main head.

The audit reads the public repositories in `uptime/repos.txt`. For each repo it
finds the newest completed run on `main` to learn the current main head, then
reads every completed `failure` and `timed_out` run in the window across all
branches and events. It drops:

- runs whose head SHA is the current main head;
- GitHub Actions billing failures (K-27, job never started);
- GitHub API rate-limit failures classified by `scripts/quota_failure.py`
  (K-30).

The rest are grouped by repo, workflow file, event and key error line. Each
group names a known cause from `plans/knowledge/ci-causes.md` (and its P guard)
when the log evidence matches, or `new` when no known cause matches.
Approval-expired runs are marked separately and are not billing or quota.

The token from `GH_TOKEN` or `GITHUB_TOKEN` is optional; when it is absent the
script reads public data with unauthenticated GETs and works on public data.
When present it is sent in a header and is never printed. `--fixture DIR` reads
saved run JSON instead of the network, so tests never call GitHub.

With `--issues` the script works on the target repo's open issues: a group whose
known cause is already tracked by an open issue gets one comment; new groups
with no known cause open one issue titled `Red runs audit: <YYYY-MM-DD>`,
assigned to KingVacua, with marker `red-runs-audit:<date>` alone on a line so a
rerun does not duplicate. A clean run opens nothing and prints `No findings.`.

A GitHub API rate-limit answer gets one retry, then one clear stop message, no
traceback, and no report file. Reports are written atomically.

Usage:
    python3 scripts/red_runs.py --days 7 --repos-file uptime/repos.txt \\
        --write reports/red-runs.md --json reports/red-runs.json
    python3 scripts/red_runs.py --fixture tests/fixtures/red_runs/k39

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import knowledge_check
import quota_failure

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPOS = "uptime/repos.txt"
DEFAULT_CAUSES = os.path.join(HERE, "..", "plans", "knowledge", "ci-causes.md")
DEFAULT_TARGET_REPO = "KingVacua/pre-push-audit"
DEFAULT_ASSIGNEE = "KingVacua"
API = "https://api.github.com"
SCOPE_CONCLUSIONS = ("failure", "timed_out")
TOKEN_ENVS = ("GH_TOKEN", "GITHUB_TOKEN")
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
APPROVAL_RE = re.compile(
    r"This workflow run required approval but was not approved before it expired\.?",
    re.I,
)
BILLING_RE = re.compile(
    r"recent account payments have failed|spending limit needs to be increased"
    r"|job was not started because.*billing|billing.*limit.*job.*not started",
    re.I,
)
K_ID_RE = re.compile(r"\b(K-\d+)\b")
P_ID_RE = re.compile(r"\b(P\d+)\b")

# Evidence patterns for causes from plans/knowledge/ci-causes.md. The order
# puts specific newer causes first so a generic line does not hide them.
CAUSE_PATTERNS = (
    ("K-40", (
        r"(?m)^[^\n]*: P22 [^\n]*(?:heal_missed_schedules\.py is missing|has scripts/self_check\.py but no \.github/workflows/self-check\.yml)",
        r"\bP46\b[^\n]*(?:no workflow dispatch URL|test_a_display_name_with_a_space_never_reaches_the_url is missing)",
    )),
    ("K-67", (
        r"Site payload fixture stale for [^\n]+",
    )),
    ("K-66", (
        r"\bP10\s+[^\n]*differs from the canonical copy",
    )),
    ("K-65", (
        r"\bFailure:\s*[1-9]\d* problems found\b",
        r"Max allowed line length \(\d+\) exceeded \(max-line-length\)",
        r"Max allowed file lines num \(\d+\) exceeded \(max-file-lines\)",
        r"Definition out of order in global scope \(class-definitions-order\)",
        r"\d+ files would be reformatted, \d+ files would be left unchanged\.",
    )),
    ("K-63", (
        r"tail: cannot open '[^']*part-\*' for reading: No such file or directory",
        r"fatal: early EOF",
        r"error: index-pack died",
        r"fatal: '[^']*\.bundle' does not appear to be a git repository",
    )),
    ("K-39", (
        r"dependabot\[bot\][^\n]{0,160}(?:not listed|unlisted|missing role)",
        r"member 'dependabot\[bot\]' is not listed",
        r"FAIL:\s*roles\b",
    )),
    ("K-28", (
        r"Invalid workflow file",
        r"You have an error in your yaml syntax",
        r"Required property is missing:\s*(?:jobs|on)",
        r"malformed workflow",
    )),
    ("K-9", (
        r"Add a (?:GH_TOKEN|UPTIME_TOKEN) secret",
        r"Add a repository secret named (?:GH_TOKEN|UPTIME_TOKEN)",
        r"(?:GH_TOKEN|UPTIME_TOKEN) is not set",
        r"missing (?:GH_TOKEN|UPTIME_TOKEN) guard",
    )),
    ("K-32", (
        r"\bUNREGISTERED\b",
        r"outside the reviewed writer",
        r"missing from.*(?:policy registry|reviewed writers)",
        r"policy registry/reviewed writers",
    )),
    ("K-31", (r"cancel-in-progress:\s*true.*writes",)),
    ("K-19", (
        r"TEST_NOT_PASS:test_checkout_tree_freshness",
        r"freshness:\s*FAIL",
        r"registry baseline drift",
        r"registry\.json is stale:",
    )),
    ("K-3", (
        r"No module named ['\"]?pytest['\"]?",
        r"PUSH BLOCKED[^\n]*pytest",
    )),
    ("K-34", (
        r"InvalidURL: URL can't contain control characters",
        r"found at least ' '",
        r"dispatch.*display name",
    )),
    ("K-33", (r"NOTION_TOKEN is not set", r"optional Notion token")),
    ("K-10", (
        r"\[rejected\][^\n]*\(fetch first\)",
        r"\(fetch first\)",
    )),
    ("K-35", (r"could not read Username for 'https://github\.com'",)),
    ("K-37", (r"empty ident name",)),
    ("K-38", (
        r"can't open file[^\n]*self_check\.py",
        r"pathspec 'status' did not match",
    )),
    ("K-11", (
        r"\bP22\b[^\n]*self_check\.py differs",
        r"does not render \.github/workflows/self-check\.yml",
    )),
    ("K-2", (r"\bP21\b[^\n]*differs", r"red on main after a green PR")),
    ("K-12", (r"\bP24\b[^\n]*pins",)),
    ("K-18", (r"unrecognized arguments: --contract",)),
    ("K-29", (r"Illegal option -o pipefail",)),
    ("K-20", (
        r"EXAMPLE-owner-repo.*pre-push-audit",
        r"customer tests read live customers folder",
    )),
    ("K-53", (
        r"refusing to allow a GitHub App to create or update workflow",
    )),
    ("K-51", (
        r"gzip: stdin: (?:invalid compressed data|unexpected end of file)",
        r"binascii\.Error: Incorrect padding",
        r"(?m)^/tmp/[^\s:]+\.b64: FAILED$",
        r"base64: error: invalid input",
    )),
    ("K-52", (
        r"error: the following file has local modifications:",
        r"error: patch failed:",
        r"(?m)^\s*error: [^\n]*: patch does not apply$",
        r"(?m)^\s*missing expected text:",
        r"error: No valid patches in input",
    )),
    ("K-64", (
        r">\s*/tmp/apply\.log\s+2>&1",
    )),
    ("K-54", (
        r"NameError: name 'replace' is not defined",
        r"SyntaxError: Non-UTF-8 code starting with",
        r"File \"[^\"]*_(?:branch_)?patch(?:_\d+)?\.py\"",
    )),
    ("K-50", (
        r"\u2717\s+shellcheck failed:",
        r"\u2717\s+linters\s+shellcheck FAILED",
        r"(?m)^\[FAIL\]\s+Linter:\s+(?:shellcheck|ruff)\b",
    )),
    ("K-55", (
        r"ERROR: file or directory not found:\s*tests/[\w./-]+",
        r"can't open file '[^']*scripts/[\w./-]+': \[Errno 2\] No such file or directory",
        r"(?m)^\s*-\s+\.github/workflows/[^\n]+ runs 'scripts/[^']+', but that file does not exist\s*$",
        r"ERROR: Attempt to open script 'res://tests/[^']+' resulted in error 'File not found'\.",
    )),
    ("K-56", (
        r"(?m)^\d+ problem\(s\):\n- (?:docs/|plans/|scripts/)[^\n]+(?:does not exist now|not run by)",
    )),
    ("K-57", (
        r"SystemExit: missing required settings?:",
    )),
    ("K-58", (
        r"ImportError: Start directory is not importable: 'tests'",
        r"\bP52\b[^\n]*unittest discover cannot recurse into tests below",
    )),
    ("K-59", (
        r"(?m)^README\.md:\d+: P42 path `[^`]+` does not exist\.",
    )),
    ("K-60", (
        r"\|\s*dependency_file_not_found\s*\|",
        r"/action\.yml or /\.github/workflows/<anything>\.yml not found",
    )),
    ("K-61", (
        r"RuntimeError: Readiness not reported ready",
    )),
    ("K-62", (
        r"urllib\.error\.HTTPError: HTTP Error 502: Bad Gateway",
    )),
    ("K-30", (
        r"canon source cannot be reached:\s*HTTP 403",
    )),
    ("K-48", (
        r"Error:\s*Compiler run failed:",
        r"\b[1-9]\d* failed tests\b",
        r"\b[1-9]\d* failing tests\b",
        r"(?m)^\s*Failing tests:",
    )),
    ("K-49", (r"resources still in use at exit",)),
    ("K-42", (
        r'\{\s*"records"\s*:\s*\d+\s*,\s*"findings"\s*:\s*[1-9]\d*',
        r'"findings"\s*:\s*\[\s*\{',
    )),
    ("K-44", (
        r'\{\s*"status"\s*:\s*"blocked"\s*,\s*"findings"\s*:\s*[1-9]\d*',
        r'"status"\s*:\s*"blocked"[^\n]*"findings"\s*:\s*[1-9]',
    )),
    ("K-43", (
        r"SCRIPT ERROR:\s*(?:Parse|Compile) Error",
        r'Failed to load script[^\n]*with error "?Parse error"',
        r"Failed to compile depended scripts",
    )),
    ("K-45", (r"coverage fell to \d+ percent; the floor is \d+ percent",)),
    ("K-46", (r"Playwright does not support chromium on ubuntu26\.04-x64",)),
    ("K-41", (
        r"(?:unittest|pytest|make test|npm test|go test|cargo test)(?:\s*\([^)]*\))?\s+failed\s+[\u2014\u2013-]+\s+(?:output tail|failing tests):",
        r"\u2717\s+tests\s+(?:unittest|pytest|make test|npm test|go test|cargo test)(?:\s*\([^)]*\))?\s+exited\s+[1-9]",
    )),
    ("K-47", (
        r"(?m)^\s*(?:FAILED|ERROR)\s+(?:tests?/|test_)",
        r"(?m)^\s*(?:FAIL|ERROR):\s+test_\w+",
        r"(?m)^\s*FAILED\s+\((?:failures|errors)=\d+\)",
        r"(?m)^\s*FAIL:\s+\w+",
        r"(?m)^\s*TEST_NOT_PASS:test_\w+",
        r"(?m)^\s*TEST_IMPORT_FAILED\b",
    )),
)

# Key error line priority patterns, from most useful to generic.
KEY_LINE_PATTERNS = (
    r"This workflow run required approval but was not approved before it expired\.?",
    r"The job was not started because recent account payments have failed",
    r"Site payload fixture stale",
    r"error: No valid patches in input",
    r"base64: error: invalid input",
    r"\bFailure:\s*[1-9]\d* problems found\b",
    r"\d+ files would be reformatted",
    r"ERROR: Attempt to open script '[^']+' resulted in error 'File not found'",
    r"\.github/workflows/[^\n]+ runs 'scripts/[^']+', but that file does not exist",
    r"\bP10\b[^\n]*differs from the canonical copy",
    r"\bP52\b[^\n]*unittest discover",
    r"\bP22\b[^\n]*(?:heal_missed_schedules\.py is missing|has scripts/self_check\.py but no)",
    r"fatal: early EOF",
    r"error: index-pack died",
    r"fatal: '[^']*\.bundle' does not appear to be a git repository",
    r"tail: cannot open '[^']*part-\*' for reading",
    r"error: failed to push some refs",
    r"refusing to allow a GitHub App",
    r"roles\.json: member 'dependabot\[bot\]' is not listed",
    r"actor 'dependabot\[bot\]' is an unlisted person",
    r"FAIL:\s*roles\b",
    r"(?:unittest|pytest|make test|npm test|go test|cargo test)(?:\s*\([^)]*\))?\s+failed\s+[\u2014\u2013-]+\s+output tail:",
    r'"findings":\s*[1-9]',
    r"coverage fell to \d+ percent; the floor is \d+ percent",
    r"Playwright does not support chromium on ubuntu",
    r"SCRIPT ERROR:",
    r"Error:\s*Compiler run failed:",
    r"\b[1-9]\d* failed tests\b",
    r"resources still in use at exit",
    r"PUSH BLOCKED",
    r"\bUNREGISTERED\b",
    r"outside the reviewed writer",
    r"cancel-in-progress:\s*true.*writes",
    r"TEST_NOT_PASS:test_checkout_tree_freshness",
    r"freshness:\s*FAIL",
    r"Invalid workflow file",
    r"You have an error in your yaml syntax",
    r"Required property is missing",
    r"No module named ['\"]?pytest['\"]?",
    r"InvalidURL: URL can't contain control characters",
    r"NOTION_TOKEN is not set",
    r"could not read Username for 'https://github\.com'",
    r"empty ident name",
    r"can't open file[^\n]*self_check\.py",
    r"pathspec 'status' did not match",
    r"unrecognized arguments:",
    r"Illegal option -o pipefail",
    r"(?:^|[\s:])P(?:21|22|24)\b",
    r"(?:GH_TOKEN|UPTIME_TOKEN)",
    r"Error:|AssertionError|FAILED\s|FAIL\s|ModuleNotFoundError|ImportError|NameError|fatal:|http\.client|Traceback",
    r"Process completed with exit code",
)
KEY_LINE_RES = tuple(re.compile(pattern, re.I) for pattern in KEY_LINE_PATTERNS)
MAX_KEY_LINE = 240
MAX_LOG_CHARS = 400000


class ApiError(RuntimeError):
    """A GitHub API request failed."""


class RateLimitError(ApiError):
    """The GitHub API rate limit was reached."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _one_line(value):
    return " ".join(str(value or "").split())


def _query(params):
    return urllib.parse.urlencode(sorted(params.items()))


def parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(dt.timezone.utc)


def format_time(value):
    moment = parse_time(value)
    if moment is None:
        return "unknown time"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def read_repos(path):
    repos = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if not REPO_NAME.match(line):
                raise ValueError("%s has a name that is not owner/name: %s" % (path, line))
            if line not in repos:
                repos.append(line)
    if not repos:
        raise ValueError("%s has no repository names." % path)
    return repos


def _rate_limit_from_http(error, path):
    headers = error.headers or {}
    body = ""
    try:
        body = error.read().decode("utf-8", "replace")[:400]
    except Exception:  # noqa: BLE001 - the body is only for the message
        body = ""
    remaining = str(headers.get("X-RateLimit-Remaining", "")).strip()
    retry_raw = headers.get("Retry-After")
    retry_after = None
    if retry_raw is not None:
        try:
            retry_after = max(0, int(float(str(retry_raw).strip())))
        except ValueError:
            retry_after = None
    lower = body.lower()
    rate_hit = error.code == 429 or (
        error.code == 403
        and (
            remaining == "0"
            or retry_raw is not None
            or "rate limit" in lower
            or "secondary rate" in lower
        )
    )
    if not rate_hit:
        return False, body
    detail = "HTTP %d on GET %s" % (error.code, path.split("?", 1)[0])
    if remaining:
        detail += ", remaining %s" % remaining
    if retry_raw:
        detail += ", retry after %s" % retry_raw
    return True, detail


class Client:
    """Small GitHub API client. The token travels in a header, never in argv."""

    def __init__(self, token="", base=API, opener=None):
        self.token = (token or "").strip()
        self.base = base.rstrip("/")
        self.opener = opener or urllib.request.urlopen
        self._json_cache = {}
        self._raw_cache = {}

    def _headers(self, accept="application/vnd.github+json"):
        headers = {
            "Accept": accept,
            "User-Agent": "kingvacua-red-runs-audit",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        return headers

    def request(self, method, path, payload=None, raw=False):
        data = None
        headers = self._headers()
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with self.opener(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            rate_hit, detail = _rate_limit_from_http(error, path)
            if rate_hit:
                retry_raw = (error.headers or {}).get("Retry-After")
                try:
                    retry_after = int(float(str(retry_raw))) if retry_raw else None
                except ValueError:
                    retry_after = None
                raise RateLimitError(detail, retry_after=retry_after) from error
            if error.code == 404:
                raise ApiError("HTTP 404 on %s %s" % (method, path.split("?", 1)[0])) from error
            clean = " ".join(str(detail).split())[:200]
            message = "HTTP %d on %s %s" % (error.code, method, path.split("?", 1)[0])
            if clean:
                message += ": " + clean
            raise ApiError(message) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ApiError(
                "network error on %s %s: %s"
                % (method, path.split("?", 1)[0], getattr(error, "reason", error))
            ) from error
        if raw:
            return body
        try:
            return json.loads(body) if body else {}
        except ValueError as error:
            raise ApiError("invalid JSON response on %s %s" % (method, path.split("?", 1)[0])) from error

    def get(self, path):
        if path in self._json_cache:
            return self._json_cache[path]
        data = self.request("GET", path)
        self._json_cache[path] = data
        return data

    def download(self, path):
        if path in self._raw_cache:
            return self._raw_cache[path]
        url = self.base + path
        request = urllib.request.Request(url, headers=self._headers(), method="GET")
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            with opener.open(request, timeout=60) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            location = (error.headers or {}).get("Location")
            if error.code in (301, 302, 303, 307, 308) and location:
                target = urllib.parse.urljoin(url, location)
                try:
                    redirect = urllib.request.Request(
                        target, headers={"User-Agent": "kingvacua-red-runs-audit"}
                    )
                    with urllib.request.urlopen(redirect, timeout=60) as response:
                        body = response.read()
                except urllib.error.HTTPError as redirect_error:
                    if redirect_error.code in (403, 429):
                        rate_hit, detail = _rate_limit_from_http(redirect_error, path)
                        if rate_hit:
                            raise RateLimitError(detail) from redirect_error
                    raise ApiError(
                        "job log download failed with HTTP %d" % redirect_error.code
                    ) from redirect_error
                except Exception as redirect_error:  # noqa: BLE001
                    raise ApiError(
                        "job log download failed: %s" % _one_line(redirect_error)
                    ) from redirect_error
                self._raw_cache[path] = body
                return body
            rate_hit, detail = _rate_limit_from_http(error, path)
            if rate_hit:
                raise RateLimitError(detail) from error
            if error.code == 404:
                raise ApiError("HTTP 404 on GET %s" % path) from error
            raise ApiError("HTTP %d on GET %s" % (error.code, path)) from error
        except RateLimitError:
            raise
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001
            raise ApiError("%s: %s" % (type(error).__name__, _one_line(error))) from error
        self._raw_cache[path] = body
        return body

    def post(self, path, payload):
        return self.request("POST", path, payload=payload)

    def annotations(self, repo, run):
        suite_id = run.get("check_suite_id")
        if not suite_id:
            return []
        try:
            data = self.get(
                "/repos/%s/check-suites/%s/check-runs?%s"
                % (repo, suite_id, _query({"per_page": 100}))
            )
            checks = data.get("check_runs") if isinstance(data, dict) else None
            if not isinstance(checks, list):
                return []
            out = []
            for check in checks:
                if not isinstance(check, dict) or check.get("id") is None:
                    continue
                try:
                    ann = self.get(
                        "/repos/%s/check-runs/%s/annotations?%s"
                        % (repo, check["id"], _query({"per_page": 100}))
                    )
                except RateLimitError:
                    raise
                except ApiError:
                    continue
                if isinstance(ann, list):
                    for item in ann:
                        if isinstance(item, dict) and item.get("message"):
                            out.append(str(item["message"]))
            return out
        except RateLimitError:
            raise
        except ApiError:
            return []

    def issues(self, repo):
        issues = []
        page = 1
        while page <= 20:
            data = self.get(
                "/repos/%s/issues?%s"
                % (
                    repo,
                    _query(
                        {
                            "page": page,
                            "per_page": 100,
                            "sort": "created",
                            "direction": "asc",
                            "state": "open",
                        }
                    ),
                )
            )
            if not isinstance(data, list):
                raise ApiError("the open issues response for %s is not a list" % repo)
            issues.extend(
                item
                for item in data
                if isinstance(item, dict) and "pull_request" not in item
            )
            if len(data) < 100:
                break
            page += 1
        return issues

    def issue_comments(self, repo, number):
        comments = []
        page = 1
        while page <= 20:
            data = self.get(
                "/repos/%s/issues/%s/comments?%s"
                % (repo, number, _query({"page": page, "per_page": 100}))
            )
            if not isinstance(data, list):
                return comments
            comments.extend(item for item in data if isinstance(item, dict))
            if len(data) < 100:
                break
            page += 1
        return comments

    def create_issue(self, repo, title, body, assignees):
        return self.post(
            "/repos/%s/issues" % repo,
            {"title": title, "body": body, "assignees": list(assignees)},
        )

    def comment(self, repo, number, body):
        return self.post(
            "/repos/%s/issues/%s/comments" % (repo, number), {"body": body}
        )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let the caller follow a log redirect without sending the token again."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FixtureClient:
    """Read saved run JSON from a fixture folder instead of GitHub."""

    def __init__(self, folder):
        self.folder = os.path.abspath(folder)
        self.runs_dir = os.path.join(self.folder, "runs")
        self.repos = {}
        self.issues_state = []
        self.posts = []
        self.rate_limit_attempts = 0
        self.target_repo = DEFAULT_TARGET_REPO
        if os.path.isdir(self.runs_dir):
            names = sorted(os.listdir(self.runs_dir))
        else:
            names = sorted(
                name
                for name in os.listdir(self.folder)
                if name.endswith(".json") and name != "issues.json"
            )
        for name in names:
            if not name.endswith(".json"):
                continue
            path = os.path.join(self.runs_dir, name) if os.path.isdir(self.runs_dir) else os.path.join(self.folder, name)
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                continue
            repo = data.get("repo") or os.path.splitext(name)[0].replace("__", "/")
            self.repos[repo] = data
        issues_path = os.path.join(self.folder, "issues.json")
        if os.path.isfile(issues_path):
            with open(issues_path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, list):
                self.issues_state = loaded

    def _repo_data(self, repo):
        data = self.repos.get(repo)
        if data is None:
            raise ApiError("HTTP 404 on GET /repos/%s (not in fixture)" % repo)
        error = data.get("api_error") or ({"code": 429, "message": "API rate limit exceeded", "retry_after": 0} if data.get("rate_limit") else None)
        if isinstance(error, dict):
            self.rate_limit_attempts += 1
            detail = "HTTP %s on GET /repos/%s/actions/runs, %s" % (
                error.get("code", 429),
                repo,
                _one_line(error.get("message") or "API rate limit exceeded"),
            )
            raise RateLimitError(detail, retry_after=int(error.get("retry_after") or 0))
        return data

    @staticmethod
    def _split(path):
        parsed = urllib.parse.urlsplit(path)
        match = re.match(r"^/repos/([^/]+/[^/]+)(/.*)?$", parsed.path)
        if not match:
            raise ApiError("unexpected fixture path %s" % path)
        query = urllib.parse.parse_qs(parsed.query)
        return match.group(1), match.group(2) or "", query

    def get(self, path):
        repo, rest, query = self._split(path)
        if rest in ("/commits/main",):
            data = self._repo_data(repo)
            sha = data.get("main_head") or ""
            if not sha:
                main_runs = [
                    run for run in data.get("runs", [])
                    if isinstance(run, dict) and run.get("head_branch") == "main"
                ]
                main_runs.sort(key=run_when, reverse=True)
                sha = main_runs[0].get("head_sha", "") if main_runs else ""
            return {"sha": sha}
        if rest == "/actions/runs":
            data = self._repo_data(repo)
            runs = [run for run in data.get("runs", []) if isinstance(run, dict)]
            branch = (query.get("branch") or [""])[0]
            statuses = query.get("status") or []
            created = (query.get("created") or [""])[0]
            since = None
            if created.startswith(">="):
                since = parse_time(created[2:])
            filtered = []
            for run in runs:
                if branch and str(run.get("head_branch") or "") != branch:
                    continue
                if statuses:
                    ok = False
                    conclusion = str(run.get("conclusion") or "").lower()
                    state = str(run.get("status") or "completed").lower()
                    for status in statuses:
                        if status == "completed" and state == "completed":
                            ok = True
                        elif status == conclusion:
                            ok = True
                    if not ok:
                        continue
                when = parse_time(run.get("created_at") or run.get("run_started_at") or "")
                if since is not None and when is not None and when < since:
                    continue
                filtered.append(run)
            filtered.sort(key=run_when, reverse=True)
            page = int((query.get("page") or ["1"])[0])
            per_page = int((query.get("per_page") or ["30"])[0])
            start = (page - 1) * per_page
            batch = filtered[start:start + per_page]
            return {"total_count": len(filtered), "workflow_runs": batch}
        job_match = re.match(r"^/actions/runs/([^/]+)/jobs$", rest)
        if job_match:
            data = self._repo_data(repo)
            run_id = str(job_match.group(1))
            return {"jobs": list((data.get("jobs") or {}).get(run_id, []))}
        if rest == "/issues":
            return [
                issue for issue in self.issues_state
                if str(issue.get("state") or "open").lower() == "open"
                and "pull_request" not in issue
            ]
        comments_match = re.match(r"^/issues/(\d+)/comments$", rest)
        if comments_match:
            number = int(comments_match.group(1))
            for issue in self.issues_state:
                if int(issue.get("number") or 0) == number:
                    return list(issue.get("comments") or [])
            return []
        raise ApiError("unexpected fixture GET path %s" % path)

    def download(self, path):
        repo, rest, _query_args = self._split(path)
        data = self._repo_data(repo)
        match = re.match(r"^/actions/jobs/([^/]+)/logs$", rest)
        if not match:
            raise ApiError("unexpected fixture download path %s" % path)
        job_id = str(match.group(1))
        logs = data.get("logs") or {}
        if job_id not in logs:
            raise ApiError("HTTP 404 on GET %s" % path)
        return str(logs[job_id]).encode("utf-8")

    def annotations(self, repo, run):
        data = self.repos.get(repo)
        if not isinstance(data, dict):
            return []
        run_id = str(run.get("id"))
        saved = (data.get("annotations") or {}).get(run_id)
        if saved is None:
            saved = run.get("annotations") or []
        out = []
        for item in saved:
            if isinstance(item, dict):
                if item.get("message"):
                    out.append(str(item["message"]))
            elif item:
                out.append(str(item))
        return out

    def issues(self, repo):
        return self.get("/repos/%s/issues" % repo)

    def issue_comments(self, repo, number):
        return self.get("/repos/%s/issues/%s/comments" % (repo, number))

    def create_issue(self, repo, title, body, assignees):
        numbers = [int(item.get("number") or 0) for item in self.issues_state] or [0]
        issue = {
            "number": max(numbers) + 1,
            "title": title,
            "body": body,
            "state": "open",
            "assignees": list(assignees),
            "comments": [],
        }
        self.issues_state.append(issue)
        self.posts.append(("issue", {"repo": repo, "title": title, "body": body, "assignees": list(assignees)}))
        return issue

    def comment(self, repo, number, body):
        for issue in self.issues_state:
            if int(issue.get("number") or 0) == int(number):
                comments = issue.setdefault("comments", [])
                comments.append({"body": body})
                self.posts.append(("comment", {"repo": repo, "number": int(number), "body": body}))
                return {"id": len(comments)}
        raise ApiError("HTTP 404 on issue #%s" % number)


def load_causes(path):
    with open(path, encoding="utf-8") as handle:
        entries = knowledge_check.parse_entries(handle.read())
    causes = {}
    for entry in entries:
        guard = _one_line(entry.get("fields", {}).get("guard", ""))
        match = P_ID_RE.search(guard)
        causes[entry["id"]] = {
            "id": entry["id"],
            "number": entry.get("number") or 0,
            "title": entry.get("title") or "",
            "guard": match.group(1) if match else "",
            "guard_text": guard,
        }
    return causes


def newest_main_head(client, repo):
    """Return (head_sha, newest run or None) for the newest run on main."""
    data = client.get(
        "/repos/%s/actions/runs?%s"
        % (repo, _query({"branch": "main", "per_page": 1, "status": "completed"}))
    )
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(runs, list):
        raise ApiError("the main-runs response for %s has no workflow_runs list" % repo)
    if runs and isinstance(runs[0], dict) and runs[0].get("head_sha"):
        return str(runs[0]["head_sha"]).strip(), runs[0]
    data = client.get("/repos/%s/commits/main" % repo)
    sha = data.get("sha") if isinstance(data, dict) else ""
    if not sha:
        raise ApiError("the main head for %s could not be read" % repo)
    return str(sha).strip(), None


def scope_runs(client, repo, since):
    """Return every completed failure/timed_out run in the window."""
    since_text = format_time(since.isoformat()) if isinstance(since, dt.datetime) else str(since)
    runs = []
    seen = set()
    for status in SCOPE_CONCLUSIONS:
        page = 1
        fetched = 0
        while page <= 50:
            data = client.get(
                "/repos/%s/actions/runs?%s"
                % (
                    repo,
                    _query(
                        {
                            "created": ">=" + since_text,
                            "page": page,
                            "per_page": 100,
                            "status": status,
                        }
                    ),
                )
            )
            if not isinstance(data, dict):
                raise ApiError("the failed-runs response for %s is not an object" % repo)
            batch = data.get("workflow_runs") or []
            if not isinstance(batch, list):
                raise ApiError("the failed-runs response for %s has no workflow_runs list" % repo)
            fetched += len(batch)
            for run in batch:
                if not isinstance(run, dict):
                    continue
                run_id = run.get("id")
                if run_id is not None and run_id in seen:
                    continue
                if run_id is not None:
                    seen.add(run_id)
                state = str(run.get("status") or "completed").lower()
                conclusion = str(run.get("conclusion") or "").lower()
                if state != "completed" or conclusion not in SCOPE_CONCLUSIONS:
                    continue
                when = parse_time(run.get("created_at") or run.get("run_started_at") or "")
                if when is not None and when < since:
                    continue
                runs.append(run)
            total = data.get("total_count")
            if not batch or len(batch) < 100:
                break
            if isinstance(total, int) and fetched >= total:
                break
            page += 1
    runs.sort(key=run_when, reverse=True)
    return runs


def run_when(run):
    moment = parse_time(run.get("created_at") or run.get("run_started_at") or "")
    return moment.timestamp() if moment else 0.0


def run_url(repo, run):
    url = str(run.get("html_url") or "").strip()
    if url:
        return url
    if run.get("id") is not None:
        return "https://github.com/%s/actions/runs/%s" % (repo, run["id"])
    return ""


def run_workflow_file(run):
    value = run.get("path") or run.get("workflow_file") or run.get("name") or "unknown"
    return _one_line(value) or "unknown"


def run_event(run):
    return _one_line(run.get("event") or "unknown") or "unknown"


def failed_jobs_of(client, repo, run):
    run_id = run.get("id")
    if run_id is None:
        return []
    data = client.get(
        "/repos/%s/actions/runs/%s/jobs?%s"
        % (repo, run_id, _query({"filter": "latest", "per_page": 100}))
    )
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return []
    failed = [
        job for job in jobs
        if isinstance(job, dict)
        and str(job.get("conclusion") or "").lower() in quota_failure.FAILED_CONCLUSIONS
    ]
    if failed:
        return failed
    return [
        job for job in jobs
        if isinstance(job, dict)
        and str(job.get("conclusion") or "").lower()
        not in ("success", "skipped", "neutral", "cancelled")
    ]


def collect_run_text(client, repo, run):
    """Return (all_text, annotations, log_error) for one failed run."""
    logs = []
    errors = []
    try:
        jobs = failed_jobs_of(client, repo, run)
    except RateLimitError:
        raise
    except ApiError as error:
        jobs = []
        errors.append(str(error))
    for job in jobs:
        job_id = job.get("id")
        if job_id is None:
            continue
        try:
            raw = client.download("/repos/%s/actions/jobs/%s/logs" % (repo, job_id))
            text = quota_failure.decode_log(raw)
            if text:
                logs.append(text[:MAX_LOG_CHARS])
        except RateLimitError:
            raise
        except ApiError as error:
            errors.append(str(error))
    annotations = []
    if not logs:
        try:
            annotations = client.annotations(repo, run)
        except RateLimitError:
            raise
        except ApiError as error:
            errors.append(str(error))
    parts = logs + ["\n".join(annotations)]
    return "\n".join(parts), annotations, "; ".join(errors)


def key_line_from_text(text):
    lines = [quota_failure.clean_log_line(raw) for raw in str(text or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return ""
    for pattern in KEY_LINE_RES:
        matches = [line for line in lines if pattern.search(line)]
        if matches:
            line = matches[-1]
            if len(line) > MAX_KEY_LINE:
                line = line[:MAX_KEY_LINE - 3].rstrip() + "..."
            return line
    line = lines[-1]
    if len(line) > MAX_KEY_LINE:
        line = line[:MAX_KEY_LINE - 3].rstrip() + "..."
    return line


def is_billing(text):
    return bool(BILLING_RE.search(str(text or "")))


def is_approval_expired(text):
    return bool(APPROVAL_RE.search(str(text or "")))


def classify_cause(text, causes):
    text = "\n".join(
        quota_failure.clean_log_line(raw)
        for raw in str(text or "").splitlines()
    )
    if is_approval_expired(text):
        return {
            "key": "approval-expired",
            "id": "",
            "title": "expired without approval",
            "guard": "",
            "display": "approval expired - not billing or quota; waits for owner approval",
            "known": True,
            "new": False,
            "approval_expired": True,
        }
    for cause_id, patterns in CAUSE_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, text, re.I):
                entry = causes.get(cause_id)
                if entry:
                    guard = entry.get("guard") or ""
                    display = "%s - %s" % (entry["id"], entry["title"])
                    if guard:
                        display += " (%s)" % guard
                else:
                    display = cause_id
                    guard = ""
                return {
                    "key": cause_id,
                    "id": cause_id,
                    "title": (entry or {}).get("title") or cause_id,
                    "guard": guard,
                    "display": display,
                    "known": True,
                    "new": False,
                    "approval_expired": False,
                }
    return {
        "key": "new",
        "id": "",
        "title": "unclassified failure",
        "guard": "",
        "display": "new - unclassified failure (no known cause matched)",
        "known": False,
        "new": True,
        "approval_expired": False,
    }


def _cause_summary(cause_counts):
    items = sorted(cause_counts.items(), key=lambda item: (-item[1], item[0]))
    if not items:
        return "new - unclassified failure (no known cause matched)", []
    if len(items) == 1:
        key = items[0][0]
        return key["display"] if isinstance(key, dict) else str(key), items
    return "mixed - " + "; ".join(
        "%s (%d)" % (key["display"] if isinstance(key, dict) else str(key), count)
        for key, count in items
    ), items


def collect_report(repos, client, causes, now, days, repos_label):
    window_start = now - dt.timedelta(days=days)
    since = window_start
    report = {
        "schema_version": 1,
        "generated_at": format_time(now.isoformat()),
        "date": now.strftime("%Y-%m-%d"),
        "window_start": format_time(window_start.isoformat()),
        "window_end": format_time(now.isoformat()),
        "days": days,
        "repos_file": repos_label,
        "repos_total": len(repos),
        "repos_checked": 0,
        "skipped_repos": [],
        "main_heads": {},
        "runs_collected": 0,
        "conclusions": {"failure": 0, "timed_out": 0},
        "dropped_current_head": 0,
        "dropped_billing": 0,
        "billing_by_repo": {},
        "dropped_quota": 0,
        "quota_runs": [],
        "approval_expired_count": 0,
        "approval_expired_runs": [],
        "included_runs": 0,
        "groups": [],
        "top_group": None,
        "top_cause": None,
        "issue_actions": [],
    }
    grouped = collections.defaultdict(list)
    for repo in repos:
        try:
            head, _newest = newest_main_head(client, repo)
            runs = scope_runs(client, repo, since)
        except RateLimitError:
            raise
        except ApiError as error:
            report["skipped_repos"].append({"repo": repo, "reason": _one_line(error)})
            continue
        report["repos_checked"] += 1
        report["main_heads"][repo] = head
        for run in runs:
            report["runs_collected"] += 1
            conclusion = str(run.get("conclusion") or "").lower()
            if conclusion in report["conclusions"]:
                report["conclusions"][conclusion] += 1
            head_sha = str(run.get("head_sha") or "").strip()
            if head and head_sha == head:
                report["dropped_current_head"] += 1
                continue
            try:
                is_quota, quota_line = quota_failure.classify_run(client, repo, run)
            except RateLimitError:
                raise
            except Exception:  # noqa: BLE001 - unreadable logs stay real failures
                is_quota, quota_line = False, ""
            if is_quota:
                report["dropped_quota"] += 1
                report["quota_runs"].append(
                    {
                        "repo": repo,
                        "id": run.get("id"),
                        "workflow_file": run_workflow_file(run),
                        "event": run_event(run),
                        "line": quota_line,
                        "url": run_url(repo, run),
                    }
                )
                continue
            try:
                text, annotations, log_error = collect_run_text(client, repo, run)
            except RateLimitError:
                raise
            evidence_text = text
            if annotations and not any(line in text for line in annotations):
                evidence_text = text + "\n" + "\n".join(annotations)
            if is_billing(evidence_text):
                report["dropped_billing"] += 1
                report["billing_by_repo"][repo] = report["billing_by_repo"].get(repo, 0) + 1
                continue
            key_line = key_line_from_text(evidence_text) or "(no job log)"
            if not key_line_from_text(evidence_text) and annotations:
                key_line = _one_line(annotations[0])[:MAX_KEY_LINE] or "(no job log)"
            cause = classify_cause(evidence_text, causes)
            report["included_runs"] += 1
            record = {
                "id": run.get("id"),
                "url": run_url(repo, run),
                "workflow_file": run_workflow_file(run),
                "workflow_name": _one_line(run.get("name") or ""),
                "event": run_event(run),
                "branch": _one_line(run.get("head_branch") or ""),
                "head_sha": head_sha,
                "created_at": format_time(run.get("created_at") or run.get("run_started_at") or ""),
                "conclusion": conclusion,
                "key_line": key_line,
                "cause": cause,
                "log_error": log_error,
            }
            if cause["approval_expired"]:
                report["approval_expired_count"] += 1
                report["approval_expired_runs"].append(
                    {
                        "repo": repo,
                        "id": record["id"],
                        "url": record["url"],
                        "workflow_file": record["workflow_file"],
                        "event": record["event"],
                    }
                )
            grouped[(repo, record["workflow_file"], record["event"], key_line)].append(record)

    groups = []
    for (repo, workflow_file, event, key_line), records in grouped.items():
        records.sort(key=lambda item: parse_time(item["created_at"]).timestamp() if parse_time(item["created_at"]) else 0.0, reverse=True)
        latest = records[0]
        cause_counts = collections.defaultdict(lambda: {"count": 0, "cause": None})
        for record in records:
            key = record["cause"]["key"]
            bucket = cause_counts[key]
            bucket["count"] += 1
            bucket["cause"] = record["cause"]
        cause_items = sorted(
            cause_counts.values(), key=lambda item: (-item["count"], item["cause"]["display"])
        )
        display, _items = _cause_summary({item["cause"]["display"]: item["count"] for item in cause_items})
        keys = sorted(cause_counts)
        known_ids = sorted(key for key in keys if key.startswith("K-"))
        approval_only = bool(keys) and all(
            cause_counts[key]["cause"]["approval_expired"] for key in keys
        )
        group = {
            "repo": repo,
            "workflow_file": workflow_file,
            "event": event,
            "count": len(records),
            "latest_run_id": latest["id"],
            "latest_url": latest["url"],
            "latest_run_time": latest["created_at"],
            "latest_branch": latest["branch"],
            "latest_head_sha": latest["head_sha"],
            "key_line": key_line,
            "cause": display,
            "causes": [
                {
                    "key": key,
                    "id": cause_counts[key]["cause"]["id"],
                    "title": cause_counts[key]["cause"]["title"],
                    "guard": cause_counts[key]["cause"]["guard"],
                    "display": cause_counts[key]["cause"]["display"],
                    "count": cause_counts[key]["count"],
                }
                for key in sorted(cause_counts, key=lambda k: (-cause_counts[k]["count"], k))
            ],
            "cause_keys": keys,
            "known_causes": known_ids,
            "new": "new" in keys,
            "approval_expired": approval_only,
            "run_ids": [record["id"] for record in records],
            "runs": records,
        }
        groups.append(group)
    groups.sort(
        key=lambda item: (
            -item["count"],
            item["repo"],
            item["workflow_file"],
            item["event"],
            item["key_line"],
        )
    )
    report["groups"] = groups
    if groups:
        report["top_group"] = _group_summary(groups[0])
        cause_totals = collections.Counter()
        for group in groups:
            for item in group["causes"]:
                cause_totals[item["display"]] += item["count"]
        top_cause, count = sorted(
            cause_totals.items(), key=lambda pair: (-pair[1], pair[0])
        )[0]
        report["top_cause"] = {"display": top_cause, "runs": count}
    return report


def _group_summary(group):
    link = "[%s](%s)" % (group["latest_run_id"], group["latest_url"]) if group.get("latest_url") else str(group.get("latest_run_id") or "unknown")
    return {
        "repo": group["repo"],
        "workflow_file": group["workflow_file"],
        "event": group["event"],
        "count": group["count"],
        "latest_run": link,
        "latest_url": group["latest_url"],
        "key_line": group["key_line"],
        "cause": group["cause"],
    }


def _top_group_line(report):
    top = report.get("top_group")
    if not top:
        return "No findings."
    return (
        "**%s** `%s` %s with **%d** run(s): `%s` - %s"
        % (
            top["repo"],
            top["workflow_file"],
            top["event"],
            top["count"],
            _one_line(top["key_line"]),
            top["cause"],
        )
    )


def _top_cause_line(report):
    top = report.get("top_cause")
    if not top:
        return "none"
    return "%s (%d run(s))" % (top["display"], top["runs"])


def summary_line(report):
    return (
        "Red runs audit: %d repos checked, %d runs collected, dropped %d current main head, "
        "%d billing, %d quota; %d groups included (%d approval expired); top cause: %s."
        % (
            report["repos_checked"],
            report["runs_collected"],
            report["dropped_current_head"],
            report["dropped_billing"],
            report["dropped_quota"],
            len(report["groups"]),
            report["approval_expired_count"],
            _top_cause_line(report),
        )
    )


def _table_cell(value):
    text = _one_line(value).replace("|", "\\|")
    return text or "-"


def _key_cell(value):
    text = _table_cell(value).replace("`", "'")
    return "`%s`" % text


def render_groups_table(groups):
    lines = [
        "| Repo | Workflow file | Event | Count | Latest run | Key error line | Cause |",
        "|---|---|---|---:|---|---|---|",
    ]
    for group in groups:
        latest = group.get("latest_run_id")
        if group.get("latest_url"):
            latest_cell = "[%s](%s)" % (latest, group["latest_url"])
        else:
            latest_cell = str(latest or "-")
        lines.append(
            "| %s | `%s` | %s | %d | %s | %s | %s |"
            % (
                _table_cell(group["repo"]),
                _table_cell(group["workflow_file"]).replace("|", "\\|"),
                _table_cell(group["event"]),
                group["count"],
                latest_cell,
                _key_cell(group["key_line"]),
                _table_cell(group["cause"]),
            )
        )
    return lines


def render_markdown(report, repos_label):
    lines = [
        "# Red runs outside the main head - %s" % report["date"],
        "",
        "Window: %s to %s (UTC). Repositories: the %d read from `%s`. Scope: completed "
        "workflow runs with conclusion `failure` or `timed_out`, on any branch and any "
        "event, whose head commit was not the current `main` head at collection time. "
        "Runs on the current `main` head are excluded because the live-break sweep watches "
        "the newest main-head run."
        % (
            report["window_start"],
            report["window_end"],
            report["repos_total"],
            repos_label,
        ),
        "",
        "## Counts",
        "",
    ]
    failure_count = report["conclusions"]["failure"]
    timed_out_count = report["conclusions"]["timed_out"]
    lines.append(
        "- Failed or timed_out runs collected: **%d** (failure **%d**; timed_out **%d**)."
        % (report["runs_collected"], failure_count, timed_out_count)
    )
    lines.append(
        "- Dropped because the head SHA is the current `main` head: **%d** runs."
        % report["dropped_current_head"]
    )
    billing_detail = ""
    if report["billing_by_repo"]:
        billing_detail = " (" + ", ".join(
            "%s %d" % (repo.split("/", 1)[-1], report["billing_by_repo"][repo])
            for repo in sorted(report["billing_by_repo"])
        ) + ")"
    lines.append(
        "- Dropped as GitHub Actions billing limit (K-27, job never started): **%d** runs%s."
        % (report["dropped_billing"], billing_detail)
    )
    quota_detail = ""
    if report["quota_runs"]:
        first = report["quota_runs"][0]
        quota_detail = ", for example [%s](%s) %s" % (
            first["id"],
            first["url"],
            first["line"],
        )
    lines.append(
        "- Dropped as quota-classified (K-30): **%d** runs%s."
        % (report["dropped_quota"], quota_detail)
    )
    lines.append(
        "- Included in the table below: **%d** runs in **%d** groups, including **%d** "
        "approval-expired runs (waiting for owner approval; not billing or quota)."
        % (
            report["included_runs"],
            len(report["groups"]),
            report["approval_expired_count"],
        )
    )
    lines.append("- Successful or cancelled runs: not in scope.")
    if report["skipped_repos"]:
        lines.append(
            "- Repos not read: %d (%s)."
            % (
                len(report["skipped_repos"]),
                "; ".join(
                    "%s: %s" % (item["repo"], item["reason"])
                    for item in report["skipped_repos"]
                ),
            )
        )
    lines.extend(["", "## Top group", ""])
    if report["groups"]:
        lines.append("- Top group: %s" % _top_group_line(report))
        lines.append("- Top cause: %s." % _top_cause_line(report))
        lines.extend(["", "## Groups", ""])
        lines.extend(render_groups_table(report["groups"]))
        lines.extend(
            [
                "",
                "Approval-expired runs are marked in the Cause column and counted separately. "
                "They wait for repo-owner approval; they are not billing or quota.",
            ]
        )
    else:
        lines.append("No findings.")
    lines.append("")
    return "\n".join(lines)


def _marker_re(date):
    return re.compile(r"(?m)^red-runs-audit:%s\s*$" % re.escape(date))


def _issue_marker(date):
    return "red-runs-audit:%s" % date


def _issue_tracks_cause(issue, cause_id):
    text = "%s\n%s" % (issue.get("title") or "", issue.get("body") or "")
    return re.search(r"(?<![A-Za-z0-9-])%s(?![0-9])" % re.escape(cause_id), text) is not None


def apply_issue_actions(client, report, target_repo, assignee, date, report_path):
    """Comment on tracked causes and open one issue for new unknown groups."""
    actions = []
    if not report["groups"]:
        return actions
    open_issues = client.issues(target_repo)
    tracker_re = _marker_re(date)
    marker = _issue_marker(date)
    new_groups = [group for group in report["groups"] if group.get("new")]
    known_groups = [group for group in report["groups"] if not group.get("new") and not group.get("approval_expired")]

    by_issue = collections.OrderedDict()
    for group in known_groups:
        for cause_id in group.get("known_causes") or []:
            match = next(
                (issue for issue in open_issues if _issue_tracks_cause(issue, cause_id)),
                None,
            )
            if match is None:
                continue
            number = int(match.get("number") or 0)
            by_issue.setdefault(number, {"issue": match, "causes": set(), "groups": []})
            by_issue[number]["causes"].add(cause_id)
            if group not in by_issue[number]["groups"]:
                by_issue[number]["groups"].append(group)
            break

    for number, item in by_issue.items():
        issue = item["issue"]
        comments = []
        try:
            comments = client.issue_comments(target_repo, number)
        except RateLimitError:
            raise
        except ApiError as error:
            actions.append("Could not read comments on issue #%d: %s" % (number, _one_line(error)))
        if any(tracker_re.search(str(comment.get("body") or "")) for comment in comments):
            actions.append(
                "No duplicate comment on issue #%d: marker %s is already there." % (number, marker)
            )
            continue
        lines = [
            marker,
            "",
            "Red runs audit still sees the tracked cause %s in %d group(s):"
            % (", ".join(sorted(item["causes"])), len(item["groups"])),
            "",
        ]
        for group in item["groups"]:
            lines.append(
                "- %s `%s` %s: %d run(s), latest %s, key line `%s`."
                % (
                    group["repo"],
                    group["workflow_file"],
                    group["event"],
                    group["count"],
                    group["latest_url"] or group["latest_run_id"],
                    _one_line(group["key_line"]).replace("`", "'"),
                )
            )
        lines.extend(["", "- Report path: `%s`" % report_path])
        body = "\n".join(lines) + "\n"
        try:
            client.comment(target_repo, number, body)
            actions.append(
                "Commented on open issue #%d for %s (%d group(s))."
                % (number, ", ".join(sorted(item["causes"])), len(item["groups"]))
            )
        except RateLimitError:
            raise
        except ApiError as error:
            actions.append("Could not comment on issue #%d: %s" % (number, _one_line(error)))

    if new_groups:
        existing = next(
            (
                issue for issue in open_issues
                if tracker_re.search(str(issue.get("body") or ""))
            ),
            None,
        )
        if existing is not None:
            actions.append(
                "No duplicate issue: marker %s already exists in open issue #%s."
                % (marker, existing.get("number"))
            )
        else:
            title = "Red runs audit: %s" % date
            lines = [
                marker,
                "",
                "# %s" % title,
                "",
                "- Top group: %s" % _top_group_line(report),
                "- Report path: `%s`" % report_path,
                "- Included runs: %d in %d group(s); new groups with no known cause: %d."
                % (report["included_runs"], len(report["groups"]), len(new_groups)),
                "",
                "## Groups",
                "",
            ]
            lines.extend(render_groups_table(report["groups"]))
            lines.append("")
            body = "\n".join(lines)
            try:
                created = client.create_issue(target_repo, title, body, [assignee])
                number = created.get("number") if isinstance(created, dict) else None
                actions.append(
                    "Opened issue #%s titled `%s` assigned to %s for %d new group(s)."
                    % (number or "?", title, assignee, len(new_groups))
                )
            except RateLimitError:
                raise
            except ApiError as error:
                actions.append("Could not open the new red-runs issue: %s" % _one_line(error))
    return actions


def atomic_write(path, text):
    absolute = os.path.abspath(path)
    folder = os.path.dirname(absolute) or "."
    os.makedirs(folder, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".red-runs-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, absolute)
    except Exception:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def main(argv=None, client=None, now=None):
    parser = argparse.ArgumentParser(
        description="Audit failed and timed_out runs outside the current main head."
    )
    parser.add_argument("--days", type=int, default=7, help="window in days (default: 7)")
    parser.add_argument(
        "--repos-file",
        default=DEFAULT_REPOS,
        help="file with one owner/name per line (default: uptime/repos.txt)",
    )
    parser.add_argument("--write", default=None, help="write the Markdown report to this path")
    parser.add_argument("--json", dest="json_path", default=None, help="write the JSON report to this path")
    parser.add_argument(
        "--fixture",
        default=None,
        help="read saved run JSON from this folder instead of GitHub",
    )
    parser.add_argument(
        "--issues",
        action="store_true",
        help="comment on tracked causes and open one issue for new groups with no known cause",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY") or DEFAULT_TARGET_REPO,
        help="repository that holds the audit issues",
    )
    parser.add_argument(
        "--assignee",
        default=DEFAULT_ASSIGNEE,
        help="assignee for a new audit issue (default: KingVacua)",
    )
    parser.add_argument("--causes", default=DEFAULT_CAUSES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.days <= 0 or args.days > 366:
        print("Red runs audit: --days must be between 1 and 366.", file=sys.stderr)
        return 2
    repo_file = args.repos_file
    if args.fixture and repo_file == DEFAULT_REPOS:
        fixture_repos = os.path.join(args.fixture, "repos.txt")
        if os.path.isfile(fixture_repos):
            repo_file = fixture_repos
    try:
        repos = read_repos(repo_file)
    except (OSError, ValueError) as error:
        print("Red runs audit: cannot read repos file: %s" % _one_line(error), file=sys.stderr)
        return 2
    try:
        causes = load_causes(args.causes)
    except OSError as error:
        print("Red runs audit: cannot read causes file: %s" % _one_line(error), file=sys.stderr)
        return 2

    when = now or dt.datetime.now(dt.timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    when = when.astimezone(dt.timezone.utc)

    if client is None:
        if args.fixture:
            if not os.path.isdir(args.fixture):
                print("Red runs audit: fixture folder does not exist: %s" % args.fixture, file=sys.stderr)
                return 2
            client = FixtureClient(args.fixture)
        else:
            token = ""
            for name in TOKEN_ENVS:
                token = os.environ.get(name, "").strip()
                if token:
                    break
            client = Client(token)
    if args.issues and isinstance(client, Client) and not client.token:
        print(
            "Red runs audit: --issues needs GH_TOKEN or GITHUB_TOKEN; no token is set.",
            file=sys.stderr,
        )
        return 2

    attempts = 0
    while True:
        try:
            report = collect_report(
                repos, client, causes, when, args.days, repo_file
            )
            break
        except RateLimitError as error:
            if attempts == 0:
                wait = error.retry_after if error.retry_after is not None else 30
                wait = max(0, min(int(wait), 60))
                if wait:
                    retry_line = "Retrying once after %d second(s)." % wait
                else:
                    retry_line = "Retrying once."
                print(
                    "Red runs audit: GitHub API rate limit reached (%s). %s"
                    % (_one_line(error), retry_line),
                    file=sys.stderr,
                )
                if wait:
                    time.sleep(wait)
                attempts += 1
                continue
            print(
                "Red runs audit stopped: GitHub API rate limit reached (%s). Retried once and stopped. No report was written."
                % _one_line(error),
                file=sys.stderr,
            )
            return 1
        except ApiError as error:
            print("Red runs audit stopped: %s. No report was written." % _one_line(error), file=sys.stderr)
            return 1

    report_path = args.write or "(not written)"
    if args.issues:
        issue_attempts = 0
        while True:
            try:
                report["issue_actions"] = apply_issue_actions(
                    client, report, args.repo, args.assignee, report["date"], report_path
                )
                break
            except RateLimitError as error:
                if issue_attempts == 0:
                    wait = error.retry_after if error.retry_after is not None else 30
                    wait = max(0, min(int(wait), 60))
                    if wait:
                        retry_line = "Retrying once after %d second(s)." % wait
                    else:
                        retry_line = "Retrying once."
                    print(
                        "Red runs audit: GitHub API rate limit reached while updating issues (%s). %s"
                        % (_one_line(error), retry_line),
                        file=sys.stderr,
                    )
                    if wait:
                        time.sleep(wait)
                    issue_attempts += 1
                    continue
                print(
                    "Red runs audit stopped: GitHub API rate limit reached while updating issues (%s). Retried once and stopped. No report was written."
                    % _one_line(error),
                    file=sys.stderr,
                )
                return 1
            except ApiError as error:
                print(
                    "Red runs audit stopped while updating issues: %s. No report was written."
                    % _one_line(error),
                    file=sys.stderr,
                )
                return 1

    try:
        if args.write:
            atomic_write(args.write, render_markdown(report, repo_file))
        if args.json_path:
            atomic_write(args.json_path, json.dumps(report, indent=2, sort_keys=True) + "\n")
    except OSError as error:
        print("Red runs audit: cannot write report: %s" % _one_line(error), file=sys.stderr)
        return 1

    print(summary_line(report))
    for item in report.get("skipped_repos") or []:
        print("Not read %s: %s" % (item["repo"], item["reason"]))
    if not report["groups"]:
        print("No findings.")
    for action in report.get("issue_actions") or []:
        print("Issue: %s" % action)
    return 0


if __name__ == "__main__":
    sys.exit(main())
