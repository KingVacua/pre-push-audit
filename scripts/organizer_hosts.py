#!/usr/bin/env python3
"""Repository Organizer host adapters (P90, P91).

A host adapter reads facts for one repository and returns the same fact
dictionary shape. The core rules in `organizer_core.py` turn those facts into
the plain report lines. Today there are two hosts:

- `folder`: a path on disk. No network call.
- `github`: the GitHub API with GET requests only (labels, unlabeled issues,
  quiet issues and branches, plus the file facts from the core).

Add a new host by writing one adapter with the same return shape and adding
its name to `HOSTS`. A GitLab or Bitbucket adapter is the next host to add.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import base64
import datetime
import json
import urllib.error
import urllib.parse
import urllib.request

import organizer_core as core

HOSTS = ("github", "folder")
DEFAULT_API = "https://api.github.com"
PER_PAGE = 100
MAX_PAGES = 20
TIMEOUT_SECONDS = 30
DEFAULT_LABELS = (
    "bug",
    "enhancement",
    "documentation",
    "question",
    "help wanted",
    "good first issue",
)


def _iso_date(value):
    if not isinstance(value, str) or len(value) < 10:
        raise core.OrganizerError("date %r is not an ISO timestamp." % (value,))
    try:
        return datetime.date.fromisoformat(value[:10])
    except ValueError as error:
        raise core.OrganizerError("date %r is not an ISO timestamp." % (value,)) from error


def _http_get(url, token, optional=False):
    """GET one GitHub JSON resource. Return None on 404 when optional."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "kingvacua-repository-organizer",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer %s" % token
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        if optional and getattr(error, "code", None) == 404:
            return None
        detail = ""
        try:
            detail = error.read(300).decode("utf-8", "replace").replace("\n", " ").strip()
        except (AttributeError, OSError):
            detail = ""
        message = "GET %s returned HTTP %s" % (url, getattr(error, "code", "error"))
        if detail:
            message += " (%s)" % detail
        raise core.OrganizerError(message + ".") from error
    except (urllib.error.URLError, OSError) as error:
        raise core.OrganizerError("GET %s failed (%s)." % (url, error)) from error
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise core.OrganizerError("GET %s returned invalid JSON (%s)." % (url, error)) from error


def _get(fetch, url, token, optional=False):
    return fetch(url, token, optional=optional)


def _paged(fetch, url, token, label):
    """Return all rows of a list endpoint, with a page limit."""
    rows = []
    separator = "&" if "?" in url else "?"
    for page in range(1, MAX_PAGES + 1):
        data = _get(fetch, "%s%sper_page=%d&page=%d" % (url, separator, PER_PAGE, page), token)
        if not isinstance(data, list):
            raise core.OrganizerError(
                "%s returned %s, not a list." % (label, type(data).__name__)
            )
        rows.extend(data)
        if len(data) < PER_PAGE:
            return rows
    raise core.OrganizerError(
        "%s did not end after %d pages of %d rows." % (label, MAX_PAGES, PER_PAGE)
    )


def _decode_content(row):
    """Return text from a GitHub contents row, or None when unreadable."""
    if not isinstance(row, dict):
        return None
    content = row.get("content")
    encoding = row.get("encoding")
    if isinstance(content, str) and encoding == "base64":
        try:
            return base64.b64decode(content).decode("utf-8", "replace")
        except (ValueError, TypeError):
            return None
    return None


def _title_text(value, limit=60):
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def _issue_title(row):
    """Return a clean issue title, or an empty string when unreadable."""
    if not isinstance(row, dict):
        return ""
    value = row.get("title")
    if not isinstance(value, str) or not value.strip():
        return ""
    return _title_text(value)


def _issue_url(row):
    """Return an http(s) issue link, or an empty string when unreadable."""
    if not isinstance(row, dict):
        return ""
    value = row.get("html_url")
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not (value.startswith("https://") or value.startswith("http://")):
        return ""
    if any(char.isspace() for char in value):
        return ""
    return value


def folder_facts(path):
    """Return facts for one plain folder on disk. No network call."""
    return core.read_folder_facts(path)


def github_facts(repo, token, today, fetch, api_url=DEFAULT_API):
    """Return facts for one GitHub repository with GET requests only."""
    base = "%s/repos/%s" % (api_url.rstrip("/"), repo)
    meta = _get(fetch, base, token)
    if not isinstance(meta, dict):
        raise core.OrganizerError(
            "repository %s returned %s, not an object." % (repo, type(meta).__name__)
        )
    default_branch = meta.get("default_branch")

    labels = _paged(fetch, "%s/labels" % base, token, "labels for %s" % repo)
    label_names = []
    for row in labels:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise core.OrganizerError("labels for %s returned a row with no name." % repo)
        label_names.append(row["name"])

    issues = _paged(fetch, "%s/issues?state=open" % base, token, "open issues for %s" % repo)
    unlabeled = {}
    quiet_issues = []
    for row in issues:
        if not isinstance(row, dict):
            raise core.OrganizerError(
                "open issues for %s returned a row that is not an object." % repo
            )
        if "pull_request" in row:
            continue
        number = row.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise core.OrganizerError(
                "open issues for %s returned a row with no issue number." % repo
            )
        row_labels = row.get("labels") or []
        if not isinstance(row_labels, list):
            raise core.OrganizerError(
                "issue #%d for %s has labels that are not a list." % (number, repo)
            )
        if not row_labels and number not in unlabeled:
            title = _issue_title(row)
            url = _issue_url(row)
            if not title or not url:
                # One extra GET for this issue at most. A failed read never
                # stops the report; the line then says the title was not read.
                try:
                    detail = _get(
                        fetch,
                        "%s/issues/%d" % (base, number),
                        token,
                        optional=True,
                    )
                except core.OrganizerError:
                    detail = None
                if isinstance(detail, dict):
                    if not title:
                        title = _issue_title(detail)
                    if not url:
                        url = _issue_url(detail)
            if not url:
                url = "https://github.com/%s/issues/%d" % (repo, number)
            unlabeled[number] = {
                "number": number,
                "title": title or None,
                "url": url,
            }
        updated = _iso_date(row.get("updated_at"))
        days = (today - updated).days
        if days >= 30:
            quiet_issues.append(
                {
                    "number": number,
                    "title": _title_text(row.get("title")),
                    "updated": updated.isoformat(),
                    "days": days,
                }
            )

    branches = _paged(fetch, "%s/branches" % base, token, "branches for %s" % repo)
    quiet_branches = []
    for row in branches:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise core.OrganizerError("branches for %s returned a row with no name." % repo)
        name = row["name"]
        if name == default_branch:
            continue
        encoded = urllib.parse.quote(name, safe="")
        commits = _get(
            fetch, "%s/commits?sha=%s&per_page=1" % (base, encoded), token
        )
        if not isinstance(commits, list):
            raise core.OrganizerError(
                "commit list for branch %s in %s returned %s, not a list."
                % (name, repo, type(commits).__name__)
            )
        if not commits:
            continue
        commit = commits[0].get("commit") if isinstance(commits[0], dict) else None
        date_value = None
        if isinstance(commit, dict):
            committer = commit.get("committer")
            author = commit.get("author")
            if isinstance(committer, dict):
                date_value = committer.get("date")
            if not date_value and isinstance(author, dict):
                date_value = author.get("date")
        committed = _iso_date(date_value)
        days = (today - committed).days
        if days >= 30:
            quiet_branches.append(
                {
                    "name": name,
                    "committed": committed.isoformat(),
                    "days": days,
                }
            )

    templates_missing = []
    for label, paths in sorted(core.TEMPLATE_PATHS_GITHUB.items()):
        found = False
        for rel in paths:
            if _get(fetch, "%s/contents/%s" % (base, rel), token, optional=True) is not None:
                found = True
                break
        if not found:
            templates_missing.append(label)

    readme_row = _get(fetch, "%s/readme" % base, token, optional=True)
    readme_text = _decode_content(readme_row) if readme_row is not None else None

    top_level = []
    listing = _get(fetch, "%s/contents/" % base, token, optional=True)
    if isinstance(listing, list):
        for row in listing:
            if not isinstance(row, dict):
                continue
            name = row.get("name")
            kind = row.get("type", "file")
            if isinstance(name, str) and kind == "file":
                top_level.append(name)

    return {
        "labels": label_names,
        "apply_labels": True,
        "unlabeled": [unlabeled[number] for number in sorted(unlabeled)],
        "quiet_issues": quiet_issues,
        "quiet_branches": quiet_branches,
        "templates_missing": templates_missing,
        "readme_state": core.readme_state(readme_text),
        "how_to_run": core.readme_has_run_section(readme_text),
        "top_level_unclear": core.unclear_top_level(top_level),
    }
