#!/usr/bin/env python3
"""Find failed runs on the current head of main and open one issue per repo.

Usage:
    python3 scripts/find_live_breaks.py
    python3 scripts/find_live_breaks.py --repos uptime/repos.txt --repo KingVacua/pre-push-audit
    python3 scripts/find_live_breaks.py --dry-run

The script reads the repository list from `uptime/repos.txt` (the same list the
contract checks use) and asks GitHub for each repository's current `main` head
commit and newest completed runs on `main`.

A run is a live break only when BOTH are true:

- its conclusion is `failure`, `timed_out` or `startup_failure`;
- its head SHA equals the current head commit of `main` for that repository.

A failed run on any older commit is skipped and never reported. `is_live_break`
is the small check function any other script can call for this decision. A failed
run whose failure line is only a GitHub API rate-limit message is skipped as quota
with one plain line and opens no issue; a test or build failure stays a real break.

For each live break, one issue is opened in this repository titled
`Live break: <owner>/<repo> <workflow name>` with marker
`live-break:<owner>/<repo>`. The issue names the commit, the run URL and the
failed jobs. A repository has at most one issue; a repeat run adds no duplicate.
When the repository's newest run on the `main` head is green again, the script
adds one short plain comment and closes the open live-break issue. A closed
issue stays closed unless a newer live break appears.

If a GitHub call for one repository fails, the script prints the reason plainly
and exits nonzero without writing any issues or comments. It uses this
repository's own `GITHUB_TOKEN` and only reads the other public repositories.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import quota_failure
from workflow_text import PlainArgumentParser, short_text

API = "https://api.github.com"
MAX_INPUT_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
RUN_ID_RE = re.compile(r"^[0-9]{1,30}$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPOS = os.path.join(HERE, "..", "uptime", "repos.txt")
DEFAULT_REPO = "KingVacua/pre-push-audit"
BRANCH = "main"
FAILED_CONCLUSIONS = ("failure", "timed_out", "startup_failure")
GREEN_CONCLUSIONS = ("success",)
NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
TITLE = "Live break: %s %s"
MARKER = "live-break:%s"
RUN_MARKER = "<!-- live-break-run:%s -->"
RUN_URL_IN_BODY = re.compile(r"actions/runs/(\d+)")
RUN_MARKER_IN_BODY = re.compile(r"<!--\s*live-break-run:([^\s>]+)\s*-->")


class ApiError(Exception):
    """One short plain error from the GitHub API."""


def _one_line(value):
    return short_text(value, 300)


def reason_text(error):
    """Return one short plain reason line."""
    text = _one_line(error)
    return text or type(error).__name__


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def read_repos(path):
    """Read `owner/name` repositories from a file, skipping comments and blanks."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ValueError("repository file %s cannot be read (%s)" % (path, error.strerror or error))
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("repository file %s is larger than the %d-byte size limit" % (path, MAX_INPUT_BYTES))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("repository file %s is not valid UTF-8 text" % path)
    lines = text.splitlines()
    repos = []
    seen = set()
    bad = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if len(line) > 200 or not NAME.match(line):
            bad.append(short_text(line, 80))
            continue
        if line not in seen:
            seen.add(line)
            repos.append(line)
    if bad:
        raise ValueError(
            "repository file %s has a name that is not `owner/name`: %s"
            % (path, ", ".join(bad[:5]))
        )
    if not repos:
        raise ValueError("repository file %s has no repositories" % path)
    return repos


def is_live_break(run, head_sha):
    """True only when one failed completed run on main is on the current head."""
    if not isinstance(run, dict) or not isinstance(head_sha, str):
        return False
    branch = run.get("head_branch")
    if branch is not None and (not isinstance(branch, str) or branch != BRANCH):
        return False
    status = run.get("status")
    if status is not None and (not isinstance(status, str) or status != "completed"):
        return False
    conclusion = run.get("conclusion")
    if not isinstance(conclusion, str) or conclusion.lower() not in FAILED_CONCLUSIONS:
        return False
    current = head_sha.strip()
    run_sha = run.get("head_sha")
    return bool(isinstance(run_sha, str) and SHA_RE.match(current) and run_sha.strip() == current)


def is_green_run(run, head_sha):
    """True when one completed success run is on the current head of main."""
    if not isinstance(run, dict) or not isinstance(head_sha, str):
        return False
    branch = run.get("head_branch")
    if branch is not None and (not isinstance(branch, str) or branch != BRANCH):
        return False
    status = run.get("status")
    if status is not None and (not isinstance(status, str) or status != "completed"):
        return False
    conclusion = run.get("conclusion")
    if not isinstance(conclusion, str) or conclusion.lower() not in GREEN_CONCLUSIONS:
        return False
    current = head_sha.strip()
    run_sha = run.get("head_sha")
    return bool(isinstance(run_sha, str) and SHA_RE.match(current) and run_sha.strip() == current)


def workflow_name(run):
    """Return the workflow name for one run."""
    value = None
    for key in ("name", "workflow_name", "path"):
        candidate = run.get(key) if isinstance(run, dict) else None
        if isinstance(candidate, str) and candidate.strip():
            value = candidate
            break
    return _one_line(value) or "unknown workflow"


def run_id_of(run):
    """Return the run id as a string, or raise ApiError when it is missing."""
    value = run.get("id") if isinstance(run, dict) else None
    if isinstance(value, bool):
        value = None
    text = str(value).strip() if value is not None else ""
    if not text:
        url = str(run.get("html_url") or "") if isinstance(run, dict) else ""
        match = RUN_URL_IN_BODY.search(url)
        if match:
            text = match.group(1)
    if not RUN_ID_RE.match(text):
        raise ApiError("the run for %s has no readable id" % workflow_name(run))
    return text


def run_url(repo, run):
    """Return the GitHub run URL for one run."""
    url = str(run.get("html_url") or "").strip()
    if url:
        return url
    return "https://github.com/%s/actions/runs/%s" % (repo, run_id_of(run))


def issue_title(repo, run):
    """Return the required issue title."""
    return TITLE % (repo, workflow_name(run))


def issue_marker(repo):
    """Return the required body marker for one repository."""
    return MARKER % repo


def issue_run_id(issue):
    """Return the run id stored on an old live-break issue, or None."""
    body = str(issue.get("body") or "") if isinstance(issue, dict) else ""
    match = RUN_MARKER_IN_BODY.search(body)
    if match:
        candidate = match.group(1)
        return candidate if RUN_ID_RE.match(candidate) else None
    match = RUN_URL_IN_BODY.search(body)
    if match:
        candidate = match.group(1)
        return candidate if RUN_ID_RE.match(candidate) else None
    return None


def render_body(repo, run, failed_jobs):
    """Build the live-break issue body with commit, run URL and failed jobs."""
    run_id = run_id_of(run)
    sha = str(run.get("head_sha") or "")
    workflow = workflow_name(run)
    url = run_url(repo, run)
    lines = [
        "<!-- %s -->" % issue_marker(repo),
        RUN_MARKER % run_id,
        "# %s" % issue_title(repo, run),
        "",
        "- Repository: `%s`" % repo,
        "- Workflow: %s" % workflow,
        "- Commit: `%s`" % sha,
        "- Run: %s" % url,
        "- Conclusion: %s" % str(run.get("conclusion") or "unknown"),
        "",
        "Failed jobs:",
    ]
    if failed_jobs:
        for job in failed_jobs:
            name = _one_line(job.get("name") or job.get("job_name") or "unknown job")
            job_url = str(job.get("html_url") or "").strip()
            lines.append(
                "- %s%s" % (name, (" (%s)" % job_url) if job_url else "")
            )
    else:
        lines.append("- none reported by the jobs API.")
    lines.append("")
    return "\n".join(lines)


def recovery_comment(repo, run):
    """Build one short plain comment for a repository that is green again."""
    sha = str(run.get("head_sha") or "")
    short = sha[:7] if sha else "unknown"
    return "Fixed: main is green again at %s (%s, %s)." % (
        short,
        workflow_name(run),
        run_url(repo, run),
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let the caller follow a log redirect without sending the token again."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    """Small GitHub API client for reading runs and writing issues."""

    def __init__(self, token, base=API):
        self.token = token
        self.base = base

    def request(self, method, path, payload=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-live-breaks",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            raise ApiError("HTTP %d on %s %s" % (error.code, method, path)) from error
        except Exception as error:  # noqa: BLE001 - one plain error line
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error
        if len(body) > MAX_RESPONSE_BYTES:
            raise ApiError("response on %s %s is larger than the size limit" % (method, path))
        try:
            return json.loads(body) if body else {}
        except ValueError as error:
            raise ApiError("invalid JSON response on %s %s" % (method, path)) from error

    def get(self, path):
        return self.request("GET", path)

    def download(self, path):
        """Download a job log and return its bytes, following one redirect."""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-live-breaks",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        url = self.base + path
        request = urllib.request.Request(url, headers=headers, method="GET")
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=30) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ApiError("job log on GET %s is larger than the size limit" % path)
                return raw
        except urllib.error.HTTPError as error:
            location = (error.headers or {}).get("Location")
            if error.code in (301, 302, 303, 307, 308) and location:
                target = urllib.parse.urljoin(url, location)
                try:
                    redirect = urllib.request.Request(
                        target, headers={"User-Agent": "kingvacua-live-breaks"}
                    )
                    with urllib.request.urlopen(redirect, timeout=60) as response:
                        raw = response.read(MAX_RESPONSE_BYTES + 1)
                        if len(raw) > MAX_RESPONSE_BYTES:
                            raise ApiError("job log download is larger than the size limit")
                        return raw
                except ApiError:
                    raise
                except Exception as redirect_error:  # noqa: BLE001
                    raise ApiError(
                        "job log download failed: %s" % reason_text(redirect_error)
                    ) from redirect_error
            raise ApiError("HTTP %d on GET %s" % (error.code, path)) from error
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - one plain error line
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error

    def post(self, path, payload):
        return self.request("POST", path, payload=payload)

    def patch(self, path, payload):
        return self.request("PATCH", path, payload=payload)


def current_head(client, repo):
    """Return the current head commit SHA of main for one repository."""
    data = client.get("/repos/%s/commits/%s" % (repo, BRANCH))
    if not isinstance(data, dict):
        raise ApiError("the main commit response for %s is not an object" % repo)
    raw = data.get("sha")
    sha = raw.strip() if isinstance(raw, str) else ""
    if not SHA_RE.match(sha):
        raise ApiError("the main commit response for %s has no sha" % repo)
    return sha


def newest_runs(client, repo):
    """Return the newest completed runs on main, newest first."""
    data = client.get(
        "/repos/%s/actions/runs?%s"
        % (
            repo,
            query(
                {
                    "branch": BRANCH,
                    "per_page": 30,
                    "status": "completed",
                }
            ),
        )
    )
    if not isinstance(data, dict):
        raise ApiError("the runs response for %s is not an object" % repo)
    runs = data.get("workflow_runs")
    if not isinstance(runs, list):
        raise ApiError("the runs response for %s has no workflow_runs list" % repo)
    return [run for run in runs if isinstance(run, dict)]


def failed_jobs(client, repo, run_id):
    """Return the failed jobs for one workflow run."""
    data = client.get(
        "/repos/%s/actions/runs/%s/jobs?%s"
        % (repo, run_id, query({"per_page": 100}))
    )
    if not isinstance(data, dict):
        raise ApiError(
            "the jobs response for %s run %s is not an object" % (repo, run_id)
        )
    jobs = data.get("jobs")
    if not isinstance(jobs, list):
        raise ApiError(
            "the jobs response for %s run %s has no jobs list" % (repo, run_id)
        )
    return [
        job
        for job in jobs
        if isinstance(job, dict)
        and str(job.get("conclusion") or "").lower() in FAILED_CONCLUSIONS
    ]


def list_issues(client, repo):
    """Return all issues in a repository, without pull requests."""
    issues = []
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/issues?%s"
            % (
                repo,
                query(
                    {
                        "direction": "desc",
                        "page": page,
                        "per_page": 100,
                        "sort": "created",
                        "state": "all",
                    }
                ),
            )
        )
        if not isinstance(data, list):
            raise ApiError("the issues response for %s is not a list" % repo)
        issues.extend(
            item
            for item in data
            if isinstance(item, dict) and "pull_request" not in item
        )
        if len(data) < 100:
            break
        page += 1
    return issues


def find_marker_issue(issues, repo):
    """Return (open issue, closed issue) carrying one repository's marker."""
    marker = issue_marker(repo)
    pattern = re.compile(r"(?<![A-Za-z0-9_.\-/])" + re.escape(marker) + r"(?![A-Za-z0-9_.\-/])")
    matches = [
        issue
        for issue in issues
        if isinstance(issue, dict)
        and pattern.search(str(issue.get("body") or ""))
    ]
    open_issue = next(
        (
            issue
            for issue in matches
            if str(issue.get("state") or "open").lower() != "closed"
        ),
        None,
    )
    closed_issue = next(
        (
            issue
            for issue in matches
            if str(issue.get("state") or "").lower() == "closed"
        ),
        None,
    )
    return open_issue, closed_issue


def collect_repo(client, repo):
    """Read one repository's head, runs and failed jobs."""
    head_sha = current_head(client, repo)
    runs = newest_runs(client, repo)
    newest_on_head = next(
        (
            run
            for run in runs
            if str(run.get("head_sha") or "").strip() == head_sha
        ),
        None,
    )
    live_run = None
    green_run = None
    if newest_on_head is not None:
        if is_green_run(newest_on_head, head_sha):
            green_run = newest_on_head
        else:
            live_run = next(
                (run for run in runs if is_live_break(run, head_sha)), None
            )
    jobs = []
    quota_run = None
    quota_line = ""
    if live_run is not None:
        jobs = failed_jobs(client, repo, run_id_of(live_run))
        is_quota, quota_line = quota_failure.classify_run(client, repo, live_run)
        if is_quota:
            quota_run = live_run
            live_run = None
            jobs = []
    return {
        "repo": repo,
        "head_sha": head_sha,
        "live_run": live_run,
        "quota_run": quota_run,
        "quota_line": quota_line,
        "green_run": green_run,
        "head_has_run": newest_on_head is not None,
        "failed_jobs": jobs,
    }


def collect_all(client, repos, target_repo):
    """Read every repository before writing anything.

    Returns (states, errors). One failed GitHub call becomes one plain error
    line, and no issue or comment is written while any error exists.
    """
    try:
        issues = list_issues(client, target_repo)
    except Exception as error:  # noqa: BLE001 - one plain error line
        return [], ["issues for %s: %s" % (target_repo, reason_text(error))]
    states = []
    errors = []
    for repo in repos:
        try:
            state = collect_repo(client, repo)
        except Exception as error:  # noqa: BLE001 - one plain error line
            errors.append("%s: %s" % (repo, reason_text(error)))
            continue
        open_issue, closed_issue = find_marker_issue(issues, repo)
        state["open_issue"] = open_issue
        state["closed_issue"] = closed_issue
        states.append(state)
    return states, errors


def issue_label(issue):
    number = issue.get("number")
    return "#%s" % number if number else "an issue"


def process_state(client, target_repo, state, dry_run=False):
    """Apply one repository's state and return (plain lines, action name)."""
    repo = state["repo"]
    live_run = state["live_run"]
    green_run = state["green_run"]
    quota_run = state.get("quota_run")
    open_issue = state["open_issue"]
    closed_issue = state["closed_issue"]

    if live_run is not None:
        title = issue_title(repo, live_run)
        body = render_body(repo, live_run, state["failed_jobs"])
        new_run_id = run_id_of(live_run)
        short = str(live_run.get("head_sha") or "")[:7] or "unknown"
        if open_issue is not None:
            return (
                [
                    "%s: live break already open in issue %s."
                    % (repo, issue_label(open_issue))
                ],
                "already-open",
            )
        if closed_issue is not None:
            old_run_id = issue_run_id(closed_issue)
            if old_run_id is None:
                return (
                    [
                        "%s: issue %s is closed and has no recorded run id; not reopened."
                        % (repo, issue_label(closed_issue))
                    ],
                    "closed-unknown",
                )
            if str(old_run_id) == new_run_id:
                return (
                    [
                        "%s: issue %s is closed for this run; not reopened."
                        % (repo, issue_label(closed_issue))
                    ],
                    "closed-same",
                )
            if dry_run:
                return (
                    [
                        "Dry run: would reopen issue %s for %s with run %s."
                        % (issue_label(closed_issue), repo, new_run_id)
                    ],
                    "dry-run-reopen",
                )
            number = closed_issue.get("number")
            if not number:
                raise ApiError(
                    "the closed live break issue for %s has no number to reopen" % repo
                )
            client.patch(
                "/repos/%s/issues/%s" % (target_repo, number),
                {"state": "open", "title": title, "body": body},
            )
            return (
                [
                    "%s: reopened issue #%s for %s at %s."
                    % (repo, number, workflow_name(live_run), short)
                ],
                "reopened",
            )
        if dry_run:
            return (
                [
                    'Dry run: would open issue "%s" for %s with run %s.'
                    % (title, repo, new_run_id)
                ],
                "dry-run-open",
            )
        created = client.post(
            "/repos/%s/issues" % target_repo,
            {"title": title, "body": body},
        )
        if not isinstance(created, dict):
            raise ApiError("the new issue response is not an object")
        number = created.get("number")
        label = "#%s" % number if number else "an issue"
        return (
            [
                '%s: opened issue %s "%s" for run %s.'
                % (repo, label, title, new_run_id)
            ],
            "opened",
        )

    if quota_run is not None:
        return (
            [
                quota_failure.quota_skip_line(
                    "%s run %s" % (repo, run_id_of(quota_run))
                )
            ],
            "quota",
        )

    if green_run is not None and open_issue is not None:
        number = open_issue.get("number")
        if not number:
            raise ApiError(
                "the live break issue for %s has no number to close" % repo
            )
        short = str(green_run.get("head_sha") or "")[:7] or "unknown"
        if dry_run:
            return (
                [
                    "Dry run: would add one comment and close issue #%s for %s; "
                    "main is green at %s." % (number, repo, short)
                ],
                "dry-run-close",
            )
        client.post(
            "/repos/%s/issues/%s/comments" % (target_repo, number),
            {"body": recovery_comment(repo, green_run)},
        )
        client.patch(
            "/repos/%s/issues/%s" % (target_repo, number),
            {"state": "closed"},
        )
        return (
            [
                "%s: added one comment and closed issue #%s; main is green at %s."
                % (repo, number, short)
            ],
            "closed",
        )

    if open_issue is not None:
        return (
            [
                "%s: issue %s stays open; no green run on the main head yet."
                % (repo, issue_label(open_issue))
            ],
            "open-waiting",
        )
    if not state.get("head_has_run"):
        return (
            ["%s: no live break; main head is not green: no completed run on the head." % repo],
            "none",
        )
    return (["%s: no live break." % repo], "none")


def main(argv=None, client=None):
    parser = PlainArgumentParser(
        description="Find failed runs on the current head of main and open issues."
    )
    parser.add_argument(
        "--repos",
        default=DEFAULT_REPOS,
        help="repository list file, one owner/name per line (default: uptime/repos.txt)",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository where live-break issues are opened (default: GITHUB_REPOSITORY or %s)"
        % DEFAULT_REPO,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what it would do and write no issues or comments",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % short_text(error, 240), file=sys.stderr)
        return 1

    try:
        repos = read_repos(args.repos)
    except (OSError, ValueError) as error:
        print("Error: %s" % reason_text(error), file=sys.stderr)
        return 1
    target_repo = str(args.repo or "").strip()
    if not NAME.match(target_repo):
        print(
            "Error: --repo must be owner/name, got %s" % short_text(target_repo, 120),
            file=sys.stderr,
        )
        return 1

    if client is None:
        token = os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get(
            "GH_TOKEN", ""
        ).strip()
        if not token:
            print(
                "Error: GITHUB_TOKEN is not set. The live breaks script needs "
                "this repository's own token.",
                file=sys.stderr,
            )
            return 1
        client = Client(token)

    states, errors = collect_all(client, repos, target_repo)
    if errors:
        for line in errors:
            print("live breaks: %s" % line, file=sys.stderr)
        print(
            "live breaks: %d repository GitHub call(s) failed; no issues or comments "
            "were written." % len(errors),
            file=sys.stderr,
        )
        return 1

    actions = []
    try:
        for state in states:
            lines, action = process_state(
                client, target_repo, state, dry_run=args.dry_run
            )
            for line in lines:
                print(line)
            actions.append(action)
    except Exception as error:  # noqa: BLE001 - one plain error line
        print("live breaks: %s" % reason_text(error), file=sys.stderr)
        return 1

    live_count = sum(1 for state in states if state["live_run"] is not None)
    changes = sum(
        1
        for action in actions
        if action in ("opened", "closed", "reopened")
    )
    print(
        "Live breaks check complete: %d repos, %d live break(s), %d change(s)."
        % (len(states), live_count, changes)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
