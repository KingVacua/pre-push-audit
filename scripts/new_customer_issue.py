#!/usr/bin/env python3
"""Open one GitHub issue for Jermont when a new real customer is onboarded.

Usage:
    python3 scripts/new_customer_issue.py \
        --repository owner/repo \
        --folder owner-repo \
        --report-path customers/owner-repo/FIRST-REPORT.md \
        --repo KingVacua/pre-push-audit
    python3 scripts/new_customer_issue.py \
        --request request.json \
        --repository owner/repo \
        --folder owner-repo \
        --report-path customers/owner-repo/FIRST-REPORT.md \
        --repo KingVacua/pre-push-audit

The script opens one issue assigned to KingVacua titled
`New customer: <owner>/<repo>` with the exact HTML comment marker
`new-customer:<folder>`. The body is short and plain: the customer repository,
the folder, the path to FIRST-REPORT.md, the amount from the one
`MONTHLY_PRICE` constant, the PayPal and Cash App links from `PAYMENT_LINKS`,
the one step for Jermont, and a line that recording a payment later clears the
month.

If an open issue with the marker already exists, the script adds one comment
only when the facts changed; otherwise it leaves the issue alone. If only a
closed issue exists, it opens a new issue. It uses an existing repository label
for money or customers when one exists and never creates a label. It skips
`EXAMPLE-` folders. It sends no mail, takes no payment, stores no card data and
edits no other repository.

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

import add_customer_from_request as onboarding
import customer_scan
import owner_dues
from customers_watch import MONTHLY_PRICE, PAYMENT_LINKS

API = "https://api.github.com"
DEFAULT_OWNER = "KingVacua"
DEFAULT_REPO = "KingVacua/pre-push-audit"
TITLE = "New customer: %s"
MARKER = "new-customer:%s"
STEP_LINE = "Read the first report and send it with the payment link."
PAYMENT_LINE = "Recording a payment later clears the month."
LABEL_NAMES = ("customers", "customer", "money", "payments", "payment", "billing")
LABEL_WORDS = ("customer", "money", "payment", "billing")


class ApiError(Exception):
    """One short plain error from the GitHub API."""


def _reason(error):
    text = " ".join(str(error or "").split())
    return text or type(error).__name__


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def plain_text(value, limit=None):
    """Return one plain line with no newlines, mentions or Markdown syntax."""
    text = str(value or "")
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"<[^>]*>", " ", text)
    text = re.sub(r"[\[\]()<>`*_#>|\\]", " ", text)
    text = text.replace("@", "")
    text = " ".join(text.split())
    if limit is not None and len(text) > limit:
        text = text[:limit].rstrip()
    return text


def issue_title(repository):
    """The plain issue title for one customer repository."""
    return TITLE % repository


def issue_marker(folder):
    """The exact HTML comment marker for one customer folder."""
    return MARKER % folder


def body_has_marker(body, marker):
    """True when body holds the marker as an HTML comment or alone on a line."""
    text = str(body or "")
    wanted = str(marker or "")
    if not wanted:
        return False
    escaped = re.escape(wanted)
    if re.search(r"<!--\s*%s\s*-->" % escaped, text):
        return True
    return re.search(r"(?m)^\s*%s\s*$" % escaped, text) is not None


def render_body(
    repository,
    folder,
    report_path,
    name="",
    note="",
    price=MONTHLY_PRICE,
):
    """Return the short plain issue body for one new customer."""
    lines = [
        "<!-- %s -->" % issue_marker(folder),
        "",
        "Repository: %s" % repository,
        "Customer folder: customers/%s" % folder,
        "First report: %s" % report_path,
        "Amount: %s" % price,
        PAYMENT_LINKS,
    ]
    clean_name = plain_text(name, onboarding.MAX_NAME_LENGTH)
    if clean_name:
        lines.append("Customer name: %s" % clean_name)
    clean_note = plain_text(note, onboarding.MAX_NOTE_LENGTH)
    if clean_note:
        lines.append("Note: %s" % clean_note)
    lines.extend(["", STEP_LINE, "", PAYMENT_LINE])
    return "\n".join(lines) + "\n"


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


def list_labels(client, repo):
    """Return the existing label names in a repository."""
    labels = []
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/labels?%s"
            % (repo, query({"page": page, "per_page": 100}))
        )
        if not isinstance(data, list):
            raise ApiError("the labels response for %s is not a list" % repo)
        for item in data:
            if isinstance(item, dict) and item.get("name"):
                labels.append(str(item["name"]))
        if len(data) < 100:
            break
        page += 1
    return labels


def choose_label(labels):
    """Return an existing money or customer label name, or None."""
    names = [str(name) for name in labels if str(name).strip()]
    by_lower = {name.casefold(): name for name in names}
    for wanted in LABEL_NAMES:
        if wanted in by_lower:
            return by_lower[wanted]
    for name in sorted(names, key=lambda value: value.casefold()):
        low = name.casefold()
        if any(word in low for word in LABEL_WORDS):
            return name
    return None


def find_open_issue(issues, marker):
    """Return the open issue carrying the marker, or None."""
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        state = str(issue.get("state") or "open").lower()
        if state != "open":
            continue
        if body_has_marker(issue.get("body"), marker):
            return issue
    return None


def open_new_customer_issue(
    repository,
    folder,
    report_path,
    repo,
    owner=DEFAULT_OWNER,
    client=None,
    name="",
    note="",
    price=MONTHLY_PRICE,
    customers_dir=None,
):
    """Open, comment on, or leave alone the one new-customer issue."""
    repository = onboarding.clean_repository_address(repository)
    folder = os.path.basename(str(folder or "").rstrip("/"))
    if not folder:
        folder = customer_scan.report_slug(repository)
    if owner_dues.is_example_folder(folder):
        return {
            "action": "none",
            "issue": None,
            "body": "",
            "line": "EXAMPLE- folder; no issue opened.",
        }
    if owner_dues.is_skipped_folder(customers_dir or "", folder, repository):
        return {
            "action": "none",
            "issue": None,
            "body": "",
            "line": "Skipped folder %s; no issue opened." % folder,
        }
    report_path = " ".join(str(report_path or "").split())
    if not report_path:
        report_path = "customers/%s/FIRST-REPORT.md" % folder
    marker = issue_marker(folder)
    title = issue_title(repository)
    body = render_body(
        repository,
        folder,
        report_path,
        name=name,
        note=note,
        price=price,
    )
    issues = list_issues(client, repo)
    open_issue = find_open_issue(issues, marker)
    if open_issue is not None:
        existing_body = str(open_issue.get("body") or "")
        if existing_body.strip() == body.strip():
            return {
                "action": "none",
                "issue": open_issue,
                "body": body,
                "line": "New customer issue already current for %s." % repository,
            }
        number = open_issue.get("number")
        if not number:
            raise ApiError("open issue for %s has no number" % repository)
        comment_body = "Facts changed.\n\n" + body
        client.post(
            "/repos/%s/issues/%s/comments" % (repo, number),
            {"body": comment_body},
        )
        patch = getattr(client, "patch", None)
        if callable(patch):
            patch("/repos/%s/issues/%s" % (repo, number), {"body": body})
        return {
            "action": "commented",
            "issue": open_issue,
            "body": body,
            "line": "Added one comment to issue #%s for %s." % (number, repository),
        }
    try:
        labels = list_labels(client, repo)
    except Exception:  # noqa: BLE001 - a label lookup must not block the issue
        labels = []
    label = choose_label(labels)
    payload = {
        "title": title,
        "body": body,
        "assignees": [owner],
    }
    if label:
        payload["labels"] = [label]
    created = client.post("/repos/%s/issues" % repo, payload)
    number = created.get("number") if isinstance(created, dict) else None
    return {
        "action": "opened",
        "issue": created,
        "body": body,
        "label": label,
        "line": "Opened new customer issue%s for %s."
        % ((" #%s" % number) if number else "", repository),
    }


class Client:
    """Small GitHub API client for listing and opening issues."""

    def __init__(self, token, base=API):
        self.token = token
        self.base = base

    def request(self, method, path, payload=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-new-customer-issue",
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
                body = response.read()
        except urllib.error.HTTPError as error:
            raise ApiError("HTTP %d on %s %s" % (error.code, method, path)) from error
        except Exception as error:  # noqa: BLE001 - one plain error line
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error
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


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(
        description="Open one GitHub issue when a new real customer is onboarded."
    )
    parser.add_argument("--repository", default="", help="customer repository owner/repo")
    parser.add_argument("--folder", default="", help="customer folder name or path")
    parser.add_argument("--report-path", default="", help="path to FIRST-REPORT.md")
    parser.add_argument("--request", default="", help="stored service request JSON file")
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository where the issue is opened",
    )
    parser.add_argument("--owner", default=DEFAULT_OWNER, help="issue assignee")
    parser.add_argument("--token", default="", help="GitHub token")
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    args = parser.parse_args(argv)

    repository = ""
    try:
        request = {}
        if args.request:
            try:
                request = onboarding.load_request(args.request)
            except onboarding.RequestError as error:
                if "starts with EXAMPLE-" in str(error):
                    print("EXAMPLE- folder; no issue opened.")
                    return 0
                raise
        repository = args.repository or request.get("repository") or ""
        if not repository:
            raise onboarding.RequestError("Refused: repository address is empty.")
        repository = onboarding.clean_repository_address(repository)
        onboarding.validate_email(request.get("email"))
        note = str(request.get("note") or "").strip()
        if len(note) > onboarding.MAX_NOTE_LENGTH:
            raise onboarding.RequestError(
                "Refused: note is longer than %d characters."
                % onboarding.MAX_NOTE_LENGTH
            )
        folder = os.path.basename(str(args.folder or "").rstrip("/"))
        if not folder:
            folder = customer_scan.report_slug(repository)
        if owner_dues.is_example_folder(folder):
            print("EXAMPLE- folder; no issue opened.")
            return 0
        report_path = args.report_path or ("customers/%s/FIRST-REPORT.md" % folder)
        if client is None:
            token = (
                args.token
                or os.environ.get("GH_TOKEN")
                or os.environ.get("GITHUB_TOKEN")
                or ""
            )
            client = Client(token)
        outcome = open_new_customer_issue(
            repository,
            folder,
            report_path,
            args.repo,
            owner=args.owner,
            client=client,
            name=request.get("name", ""),
            note=request.get("note", ""),
            customers_dir=args.customers_dir,
        )
    except Exception as error:  # noqa: BLE001 - one plain line naming repo and error
        print(
            "new customer issue for %s in %s: %s"
            % (repository or "unknown", args.repo, _reason(error)),
            file=sys.stderr,
        )
        return 2
    print(outcome["line"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
