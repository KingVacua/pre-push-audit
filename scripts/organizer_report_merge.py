#!/usr/bin/env python3
"""Merge the Repository Organizer daily report pull request only when green.

This is the single merge path for the daily report pull request. It reads the
pull request, checks that the pull request comes from the organizer report
workflow, approves the report pull request's own workflow runs when GitHub
marks them ``action_required``, waits for every check run on the head commit
to finish, and merges only when every check run passed. A failed check, a
pending check that does not finish before the timeout, or a merge refusal
prints one plain waiting line and leaves the pull request open.

Only a pull request with the organizer report branch name, title and body
marker is touched. Any other pull request is left alone.

Usage:
    python3 scripts/organizer_report_merge.py --repo owner/name --pr 123 \\
        --branch organizer-report-YYYY-MM-DD --timeout 600 --interval 10

The GitHub CLI ``gh`` is used for API calls, with ``GH_TOKEN`` or
``GITHUB_TOKEN`` in the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

WAITING_LINE = "The report pull request is waiting for a person."
MERGED_LINE = "The report pull request passed every check and merged."
ALREADY_MERGED_LINE = "The report pull request is already merged."
CLOSED_LINE = "The report pull request is closed; nothing to merge."
NOT_REPORT_LINE = (
    "Pull request #%d is not an organizer report pull request; "
    "this path will not merge it."
)
BRANCH_RE = re.compile(r"^organizer-report-\d{4}-\d{2}-\d{2}$")
TITLE_PREFIX = "Repository Organizer daily report for "
BODY_MARKER = "<!-- organizer-report:auto-merge -->"

# Each scheduled report writer opens a dated branch and a pull request with its
# own branch prefix, title prefix and body marker. The merge path accepts only
# the exact shape of the kind it was asked to merge.
PROFILES = {
    "organizer": {
        "name": "organizer report",
        "branch_re": BRANCH_RE,
        "title_prefix": TITLE_PREFIX,
        "marker": BODY_MARKER,
    },
    "customers-watch": {
        "name": "customers watch report",
        "branch_re": re.compile(r"^customers-watch-\d{4}-\d{2}-\d{2}$"),
        "title_prefix": "Monthly customer reports for ",
        "marker": "<!-- customers-watch:auto-merge -->",
    },
    "flake-ledger": {
        "name": "flake ledger report",
        "branch_re": re.compile(r"^flake-ledger-\d{4}-\d{2}-\d{2}$"),
        "title_prefix": "Weekly flake ledger update for ",
        "marker": "<!-- flake-ledger:auto-merge -->",
    },
    "ecosystem-report": {
        "name": "ecosystem report",
        "branch_re": re.compile(r"^ecosystem-report-\d{4}-\d{2}-\d{2}$"),
        "title_prefix": "Weekly ecosystem report for ",
        "marker": "<!-- ecosystem-report:auto-merge -->",
    },
}
GREEN_CONCLUSIONS = ("success", "neutral", "skipped")


class ApiError(RuntimeError):
    """The GitHub API call did not give a usable answer."""


def is_report_pr(pr, branch=None, kind="organizer"):
    """Return True only for a pull request opened by the report workflow kind."""
    profile = PROFILES.get(kind)
    if profile is None:
        return False
    if not isinstance(pr, dict):
        return False
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
    ref = str(head.get("ref") or "")
    if not profile["branch_re"].match(ref):
        return False
    if branch is not None and ref != branch:
        return False
    if str(base.get("ref") or "") != "main":
        return False
    if not str(pr.get("title") or "").startswith(profile["title_prefix"]):
        return False
    if profile["marker"] not in str(pr.get("body") or ""):
        return False
    return True


def is_organizer_report_pr(pr, branch=None):
    """Return True only for a pull request opened by the organizer workflow."""
    return is_report_pr(pr, branch, kind="organizer")


def check_state(check_runs):
    """Return ``green``, ``red`` or ``pending`` for a list of check runs."""
    if not isinstance(check_runs, list) or not check_runs:
        return "pending"
    pending = False
    for run in check_runs:
        if not isinstance(run, dict):
            return "pending"
        status = run.get("status")
        conclusion = run.get("conclusion")
        if status != "completed":
            pending = True
            continue
        if conclusion in GREEN_CONCLUSIONS:
            continue
        if conclusion == "action_required":
            pending = True
            continue
        return "red"
    return "pending" if pending else "green"


def _gh_api_call(token):
    def call(method, path, fields=None):
        args = ["gh", "api", "-X", method, path]
        for key in sorted((fields or {}).keys()):
            value = (fields or {})[key]
            args.extend(["-f", "%s=%s" % (key, value)])
        env = dict(os.environ)
        if token:
            env["GH_TOKEN"] = token
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
            )
        except OSError as error:
            raise ApiError("gh could not run: %s" % error)
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "").strip()
            raise ApiError(message or "gh api failed")
        text = (result.stdout or "").strip()
        if not text:
            return {}
        try:
            return json.loads(text)
        except ValueError:
            raise ApiError("gh api returned invalid JSON")

    return call


def _approve_report_runs(api_call, repo, pr_number, head_sha):
    """Approve pending workflow runs that belong to this report pull request."""
    path = (
        "/repos/%s/actions/runs?head_sha=%s&event=pull_request&per_page=100"
        % (repo, head_sha)
    )
    data = api_call("GET", path, None)
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(runs, list):
        return
    for run in runs:
        if not isinstance(run, dict):
            continue
        if run.get("head_sha") != head_sha:
            continue
        if run.get("event") != "pull_request":
            continue
        if run.get("conclusion") != "action_required":
            continue
        pull_requests = run.get("pull_requests")
        if isinstance(pull_requests, list) and pull_requests:
            numbers = {
                item.get("number")
                for item in pull_requests
                if isinstance(item, dict)
            }
            if pr_number not in numbers:
                continue
        run_id = run.get("id")
        if not isinstance(run_id, int):
            continue
        api_call(
            "POST",
            "/repos/%s/actions/runs/%d/approve" % (repo, run_id),
            None,
        )


def merge_report_pr(
    api_call,
    repo,
    pr_number,
    branch=None,
    timeout=600,
    interval=10,
    sleep=time.sleep,
    clock=time.monotonic,
    out=print,
    kind="organizer",
):
    """Check one report pull request and merge it only when every check passed."""
    pr = api_call("GET", "/repos/%s/pulls/%d" % (repo, int(pr_number)), None)
    if not is_report_pr(pr, branch, kind=kind):
        if kind == "organizer":
            out(NOT_REPORT_LINE % int(pr_number))
        else:
            out(
                "Pull request #%d is not a %s pull request; this path will not merge it."
                % (int(pr_number), PROFILES[kind]["name"])
            )
        return 0
    if pr.get("merged") or pr.get("merged_at"):
        out(ALREADY_MERGED_LINE)
        return 0
    if pr.get("state") == "closed":
        out(CLOSED_LINE)
        return 0
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    head_sha = str(head.get("sha") or "")
    if not head_sha:
        raise ApiError("the report pull request has no head commit")
    deadline = clock() + max(0, int(timeout))
    while True:
        _approve_report_runs(api_call, repo, int(pr_number), head_sha)
        data = api_call(
            "GET",
            "/repos/%s/commits/%s/check-runs?per_page=100" % (repo, head_sha),
            None,
        )
        check_runs = data.get("check_runs") if isinstance(data, dict) else None
        state = check_state(check_runs)
        if state == "green":
            fresh = api_call(
                "GET", "/repos/%s/pulls/%d" % (repo, int(pr_number)), None
            )
            if fresh.get("merged") or fresh.get("merged_at"):
                out(ALREADY_MERGED_LINE)
                return 0
            if fresh.get("state") == "closed":
                out(CLOSED_LINE)
                return 0
            fresh_head = (
                fresh.get("head") if isinstance(fresh.get("head"), dict) else {}
            )
            fresh_sha = str(fresh_head.get("sha") or "")
            if fresh_sha and fresh_sha != head_sha:
                head_sha = fresh_sha
                continue
            result = api_call(
                "PUT",
                "/repos/%s/pulls/%d/merge" % (repo, int(pr_number)),
                {"sha": head_sha, "merge_method": "merge"},
            )
            if isinstance(result, dict) and result.get("merged"):
                out(MERGED_LINE)
                return 0
            out(WAITING_LINE)
            return 0
        if state == "red":
            out(WAITING_LINE)
            return 0
        if clock() >= deadline:
            out(WAITING_LINE)
            return 0
        if interval > 0:
            sleep(interval)


def main(argv=None, api_call=None, sleep=time.sleep, clock=time.monotonic, out=print):
    parser = argparse.ArgumentParser(
        description="Merge a scheduled report pull request when every check passed."
    )
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--branch", default=None)
    parser.add_argument(
        "--kind",
        default="organizer",
        choices=sorted(PROFILES.keys()),
        help="report pull request kind (default: organizer)",
    )
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--interval", type=int, default=10)
    parser.add_argument("--token", default=os.environ.get("GH_TOKEN", ""))
    args = parser.parse_args(argv)
    if not args.repo:
        raise SystemExit("Error: --repo or GITHUB_REPOSITORY is required.")
    token = args.token or os.environ.get("GITHUB_TOKEN", "")
    caller = api_call if api_call is not None else _gh_api_call(token)
    try:
        return merge_report_pr(
            caller,
            args.repo,
            args.pr,
            branch=args.branch,
            kind=args.kind,
            timeout=args.timeout,
            interval=args.interval,
            sleep=sleep,
            clock=clock,
            out=out,
        )
    except ApiError as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
