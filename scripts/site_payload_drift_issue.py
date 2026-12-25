#!/usr/bin/env python3
"""Open, update or close one GitHub issue for a live site payload drift.

Usage:
    python3 scripts/site_payload_drift_issue.py \
        --repo KingVacua/pre-push-audit \
        --owner KingVacua \
        --check-exit-code 1 \
        --output-file live-check.txt \
        --site-commit <site commit sha>

The script reads the manifest `config/site_payload.json` and the plain output
from `scripts/check_site_payload.py --live`. On a failed check it opens or
updates one open issue assigned to KingVacua titled
`Site payload drift found (YYYY-MM-DD)` with marker `site-payload-drift`. The
body names each changed key, the site file and commit, the fixture pin, and
the exact runbook commands to refresh the fixture. A later failing run adds
one comment only when the facts changed; a repeat with the same facts does
nothing. If the earlier marker issue is closed, a new issue is opened.

On a passing check it adds one comment and closes the open marker issue when
one exists; with no open marker issue it does nothing. An exit code other than
0 or 1 (for example a fetch error, exit 2) is reported as a site payload
infrastructure failure: it opens, updates or closes no issue and exits 1. A
failed check that leaves no tracked issue exits nonzero. It never prints a
token.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import check_site_payload
import report_safety as safety

API = "https://api.github.com"
MAX_INPUT_BYTES = safety.MAX_INPUT_BYTES
MAX_RESPONSE_BYTES = 4 * MAX_INPUT_BYTES
DEFAULT_OWNER = "KingVacua"
DEFAULT_REPO = "KingVacua/pre-push-audit"
DEFAULT_MANIFEST_LABEL = "config/site_payload.json"
TITLE = "Site payload drift found (%s)"
MARKER = "site-payload-drift"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MISMATCH_RE = re.compile(
    r"^Site payload mismatch for (?P<contract>[^:]+): "
    r"(?P<kind>missing|extra) key: (?P<key>[A-Za-z_][A-Za-z0-9_]*)\.$"
)
RUNBOOK_LOCATION = (
    'docs/SERVICE-RUNBOOK.md "Site payload fixture and contract list"'
)


class ApiError(Exception):
    """One short plain error from the GitHub API."""


def _reason(error):
    return safety.reason_text(error, limit=300)


def _one_line(value):
    return " ".join(str(value or "").split())


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def parse_date(value, today=None):
    """Return one valid YYYY-MM-DD date, defaulting to the current UTC date."""
    text = str(value or "").strip()
    if not text:
        reference = today or datetime.datetime.now(datetime.timezone.utc)
        text = reference.strftime("%Y-%m-%d")
    if not DATE_RE.match(text):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        datetime.datetime.strptime(text, "%Y-%m-%d")
    except ValueError as error:
        raise ValueError("date must be YYYY-MM-DD") from error
    return text


def issue_title(date):
    """Return the plain issue title for one date."""
    return TITLE % date


def body_has_marker(body, marker=MARKER):
    """True when body holds the marker as an HTML comment or alone on a line."""
    text = str(body or "")
    wanted = str(marker or "")
    if not wanted:
        return False
    escaped = re.escape(wanted)
    if re.search(r"<!--\s*%s\s*-->" % escaped, text):
        return True
    return re.search(r"(?m)^\s*%s\s*$" % escaped, text) is not None


def read_output(path):
    """Return the non-empty plain lines from one check output file."""
    try:
        text = safety.read_text(path, label="check output %s" % path, allow_empty=False)
    except ValueError as error:
        raise ApiError(str(error)) from error
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def changed_keys(output_lines):
    """Return unique (contract, kind, key) drift facts from check output lines."""
    found = []
    for line in output_lines:
        match = MISMATCH_RE.match(str(line).strip())
        if not match:
            continue
        item = (
            match.group("contract"),
            match.group("kind"),
            match.group("key"),
        )
        if item not in found:
            found.append(item)
    return found


def fact_lines(contracts, output_lines, site_commit="", manifest_label=""):
    """Build the plain fact lines stored in the issue body and update comment."""
    lines = []
    changes = changed_keys(output_lines)
    if changes:
        for contract, kind, key in changes:
            lines.append(
                "Changed key: %s (%s) for %s." % (key, kind, contract)
            )
    else:
        lines.append(
            "Changed key: none reported; see the check output lines below."
        )
    site_commit = safety.safe_text(site_commit, 60) or "unknown"
    for contract in contracts:
        lines.append(
            "Site file: %s %s at %s."
            % (
                safety.safe_text(contract["site_repo"], 140),
                safety.safe_text(contract["site_path"], 200),
                safety.safe_text(contract["site_ref"], 100),
            )
        )
        lines.append("Site commit: %s." % site_commit)
        lines.append(
            "Fixture pin: %s at site commit %s blob %s."
            % (
                safety.safe_text(contract["fixture"], 200),
                safety.safe_text(contract["site_commit"], 60),
                safety.safe_text(contract["site_blob_sha"], 60),
            )
        )
        lines.append(
            "Fixture manifest: %s."
            % safety.safe_text(manifest_label or DEFAULT_MANIFEST_LABEL, 200)
        )
    if output_lines:
        for line in output_lines:
            lines.append("Check output: %s" % safety.safe_text(line, 400))
    else:
        lines.append("Check output: empty.")
    lines.append(
        "Refresh fixture: follow %s." % RUNBOOK_LOCATION
    )
    for contract in contracts:
        commit = safety.safe_text(contract["site_commit"], 60)
        site_path = safety.safe_text(contract["site_path"], 200)
        lines.append(
            "Runbook command: git show %s:%s"
            % (commit, site_path)
        )
        lines.append(
            "Runbook command: git rev-parse %s:%s"
            % (commit, site_path)
        )
    lines.append("Runbook command: python3 scripts/check_site_payload.py")
    lines.append(
        "Runbook command: python3 scripts/check_site_payload.py --live"
    )
    return lines


def render_body(facts):
    """Return the plain issue body with the marker."""
    lines = ["<!-- %s -->" % MARKER, ""]
    lines.extend(facts)
    return "\n".join(lines) + "\n"


def update_comment(date, facts):
    """Return one comment for changed drift facts."""
    return "Site payload drift facts changed on %s.\n\n%s" % (
        date,
        "\n".join(facts),
    )


def fixed_comment(date, site_commit=""):
    """Return one short plain comment for a passing check."""
    text = (
        "Site payload drift is fixed on %s: live site payload matches the "
        "fixture and intake fields." % date
    )
    commit = safety.safe_text(site_commit, 60)
    if commit and commit != "unknown":
        text += " Site commit: %s." % commit
    return text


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


def find_open_issue(issues, marker=MARKER):
    """Return the lowest-numbered open issue carrying the marker, or None."""
    open_issues = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        state = str(issue.get("state") or "open").lower()
        if state == "closed":
            continue
        if body_has_marker(issue.get("body"), marker):
            open_issues.append(issue)
    if not open_issues:
        return None
    return min(open_issues, key=issue_number)


def issue_number(issue):
    """Return the issue number or raise when the API response has none."""
    if not isinstance(issue, dict):
        raise ApiError("the issue response is not an object")
    number = issue.get("number")
    if number is None or str(number).strip() == "":
        raise ApiError("the issue response has no number")
    try:
        return safety.positive_id(number, "issue number")
    except ValueError as error:
        raise ApiError(str(error)) from error


class Client:
    """Small GitHub API client for listing, opening and updating issues."""

    def __init__(self, token, base=API):
        self.token = token
        self.base = base

    def request(self, method, path, payload=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-site-payload-drift-issue",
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
            raise ApiError("%s: %s" % (type(error).__name__, reason_text(error))) from error
        if len(body) > MAX_RESPONSE_BYTES:
            raise ApiError(
                "the response on %s %s is larger than the %d-byte size limit"
                % (method, path, MAX_RESPONSE_BYTES)
            )
        try:
            return json.loads(body) if body else {}
        except ValueError as error:
            raise ApiError("invalid JSON response on %s %s" % (method, path)) from error

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, payload):
        return self.request("POST", path, payload=payload)

    def patch(self, path, payload):
        return self.request("PATCH", path, payload=payload)


def handle_failure(
    client,
    repo,
    owner,
    date,
    contracts,
    output_lines,
    site_commit="",
    manifest_label="",
):
    """Open, update or leave alone the one open site payload drift issue."""
    facts = fact_lines(
        contracts,
        output_lines,
        site_commit=site_commit,
        manifest_label=manifest_label,
    )
    body = render_body(facts)
    issues = list_issues(client, repo)
    open_issue = find_open_issue(issues)
    if open_issue is not None:
        number = issue_number(open_issue)
        existing_body = str(open_issue.get("body") or "")
        existing_body = existing_body.replace("\r\n", "\n").replace("\r", "\n")
        if existing_body.strip() == body.strip():
            return {
                "action": "none",
                "issue": open_issue,
                "line": "Site payload drift issue #%s is already current." % number,
            }
        client.patch(
            "/repos/%s/issues/%s" % (repo, number),
            {"body": body, "assignees": [owner]},
        )
        client.post(
            "/repos/%s/issues/%s/comments" % (repo, number),
            {"body": update_comment(date, facts)},
        )
        return {
            "action": "updated",
            "issue": open_issue,
            "line": "Updated site payload drift issue #%s and added one comment."
            % number,
        }
    created = client.post(
        "/repos/%s/issues" % repo,
        {"title": issue_title(date), "body": body, "assignees": [owner]},
    )
    number = issue_number(created)
    return {
        "action": "opened",
        "issue": created,
        "line": "Opened site payload drift issue #%s." % number,
    }


def infrastructure_failure(exit_code, output_lines):
    """Return one plain infrastructure failure line and never a drift line."""
    for line in output_lines:
        text = str(line).strip()
        if text.startswith("Site payload infrastructure failure:"):
            return text
    return (
        "Site payload infrastructure failure: check exited %d; "
        "no issue was opened, updated or closed." % exit_code
    )


def handle_pass(client, repo, date, site_commit=""):
    """Comment on and close the open marker issue, or do nothing."""
    issues = list_issues(client, repo)
    open_issue = find_open_issue(issues)
    if open_issue is None:
        return {
            "action": "none",
            "issue": None,
            "line": "Site payload check passed; no open site payload drift issue.",
        }
    number = issue_number(open_issue)
    client.post(
        "/repos/%s/issues/%s/comments" % (repo, number),
        {"body": fixed_comment(date, site_commit=site_commit)},
    )
    client.patch(
        "/repos/%s/issues/%s" % (repo, number),
        {"state": "closed"},
    )
    return {
        "action": "closed",
        "issue": open_issue,
        "line": "Added one comment and closed site payload drift issue #%s." % number,
    }


def main(argv=None, client=None):
    parser = safety.PlainArgumentParser(
        description="Open, update or close one GitHub issue for live site payload drift."
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository where the issue is opened",
    )
    parser.add_argument("--owner", default=DEFAULT_OWNER, help="issue assignee")
    parser.add_argument(
        "--check-exit-code",
        default="",
        help="exit code from scripts/check_site_payload.py --live",
    )
    parser.add_argument(
        "--output-file",
        default="",
        help="file holding the plain output from check_site_payload.py --live",
    )
    parser.add_argument(
        "--site-commit",
        default="",
        help="live site commit SHA when known",
    )
    parser.add_argument(
        "--manifest",
        default="",
        help="path to config/site_payload.json (default: repo manifest)",
    )
    parser.add_argument(
        "--date",
        default="",
        help="date as YYYY-MM-DD (default: current UTC date)",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1

    try:
        date = parse_date(args.date)
        repo = safety.validate_repo_name(args.repo, "--repo")
        owner = safety.validate_owner(args.owner, "--owner")
        try:
            exit_code = int(str(args.check_exit_code).strip())
        except ValueError as error:
            raise ValueError("--check-exit-code must be an integer") from error
        if exit_code < 0 or exit_code > 255:
            raise ValueError("--check-exit-code must be from 0 to 255")
        site_commit = safety.validate_sha(
            args.site_commit, "--site-commit", allow_empty=True
        )
        output_lines = read_output(args.output_file)
        if exit_code not in (0, 1):
            print(infrastructure_failure(exit_code, output_lines))
            return 1
        manifest_path = args.manifest or check_site_payload.DEFAULT_MANIFEST
        manifest_label = args.manifest or DEFAULT_MANIFEST_LABEL
        try:
            safety.read_text(manifest_path, label=manifest_path, allow_empty=False)
        except ValueError as error:
            raise ValueError(str(error)) from error
        contracts = check_site_payload.load_manifest(manifest_path)
        if client is None:
            token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get(
                "GITHUB_TOKEN", ""
            ).strip()
            if not token:
                raise ApiError("GH_TOKEN or GITHUB_TOKEN is not set")
            client = Client(token)
        if exit_code == 0:
            outcome = handle_pass(
                client, repo, date, site_commit=site_commit
            )
        else:
            outcome = handle_failure(
                client,
                repo,
                owner,
                date,
                contracts,
                output_lines,
                site_commit=site_commit,
                manifest_label=manifest_label,
            )
            if not isinstance(outcome.get("issue"), dict) or issue_number(
                outcome.get("issue")
            ) in (None, ""):
                raise ApiError("the failed check has no tracked issue")
    except Exception as error:  # noqa: BLE001 - one plain error line
        print("Error: %s" % safety.one_line(error, 300), file=sys.stderr)
        return 1
    print(outcome["line"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
