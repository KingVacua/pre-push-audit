#!/usr/bin/env python3
"""Repository Organizer switch and dry-run report (P90).

The organizer is off by default. It reads `config/organizer.json`:

    {
      "schema_version": 1,
      "enabled": false,                 <- master switch
      "repositories": [
        {"repository": "owner/name", "enabled": false}   <- one switch per repo
      ]
    }

A repository is on only when the master switch and its own switch are both
true. When a repository is off, the script prints one line saying so and does
nothing else.

When a repository is on, the script prints a plain dry-run report of what it
would organize:

- labels it would add from a small standard set;
- open issues with no label;
- open issues quiet for 30 days or more;
- branches quiet for 30 days or more (never closed without a yes);
- missing issue and pull request templates;
- a missing plain README that says what the repository does and how to run it.

This piece is read-only. It sends GET requests only to GitHub and writes
nothing anywhere, inside or outside this repository.

Usage:
    python3 scripts/repo_organizer.py --dry-run
    python3 scripts/repo_organizer.py --dry-run --settings config/organizer.json
    python3 scripts/repo_organizer.py --dry-run --today 2026-12-24

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SETTINGS = os.path.join(ROOT, "config", "organizer.json")
DEFAULT_API = "https://api.github.com"
SCHEMA_VERSION = 1
QUIET_DAYS = 30
PER_PAGE = 100
MAX_PAGES = 20
TIMEOUT_SECONDS = 30
SETTINGS_KEYS = {"schema_version", "enabled", "repositories"}
REPO_ENTRY_KEYS = {"repository", "enabled"}
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DEFAULT_LABELS = (
    "bug",
    "enhancement",
    "documentation",
    "question",
    "help wanted",
    "good first issue",
)
TEMPLATE_PATHS = {
    "issue template": (".github/ISSUE_TEMPLATE", ".github/ISSUE_TEMPLATE.md"),
    "pull request template": (
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/pull_request_template.md",
    ),
}
RUN_WORDS = ("run", "install", "usage", "start", "setup", "make")


class OrganizerError(Exception):
    """Bad settings, a bad report input, or a failed GitHub read."""


def _check_bool(value, label):
    if not isinstance(value, bool):
        raise OrganizerError("%s must be true or false, got %r." % (label, value))
    return value


def load_settings(path):
    """Return validated settings, or None when the settings file is missing."""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as error:
        raise OrganizerError("cannot read settings file %s: %s." % (path, error)) from error
    except ValueError as error:
        raise OrganizerError("settings file %s is not valid JSON: %s." % (path, error)) from error
    if not isinstance(data, dict):
        raise OrganizerError("settings file %s must be a JSON object." % path)
    unknown = sorted(set(data) - SETTINGS_KEYS)
    if unknown:
        raise OrganizerError(
            "settings file %s has unknown keys: %s." % (path, ", ".join(unknown))
        )
    version = data.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise OrganizerError(
            "settings file %s schema_version must be %d." % (path, SCHEMA_VERSION)
        )
    if "enabled" not in data:
        raise OrganizerError("settings file %s must have a master enabled switch." % path)
    master = _check_bool(data.get("enabled"), "master enabled switch in %s" % path)
    raw_repos = data.get("repositories")
    if not isinstance(raw_repos, list):
        raise OrganizerError(
            "settings file %s must have a repositories list with one switch per repository."
            % path
        )
    repositories = []
    seen = set()
    for index, entry in enumerate(raw_repos, 1):
        label = "repository entry %d in %s" % (index, path)
        if not isinstance(entry, dict):
            raise OrganizerError("%s must be a JSON object." % label)
        unknown = sorted(set(entry) - REPO_ENTRY_KEYS)
        if unknown:
            raise OrganizerError(
                "%s has unknown keys: %s." % (label, ", ".join(unknown))
            )
        name = entry.get("repository")
        if not isinstance(name, str) or not REPO_NAME_RE.match(name):
            raise OrganizerError(
                "%s repository must be owner/name, got %r." % (label, name)
            )
        if name in seen:
            raise OrganizerError("%s lists %s more than once." % (label, name))
        seen.add(name)
        if "enabled" not in entry:
            raise OrganizerError("%s for %s must have an enabled switch." % (label, name))
        enabled = _check_bool(entry.get("enabled"), "enabled switch for %s" % name)
        repositories.append({"repository": name, "enabled": enabled})
    return {"master": master, "repositories": repositories}


def parse_today(value):
    """Return a UTC date from YYYY-MM-DD, or today when value is None."""
    if not value:
        return datetime.datetime.now(datetime.timezone.utc).date()
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as error:
        raise OrganizerError("--today must be YYYY-MM-DD, got %r." % value) from error


def _iso_date(value):
    if not isinstance(value, str) or len(value) < 10:
        raise OrganizerError("date %r is not an ISO timestamp." % (value,))
    try:
        return datetime.date.fromisoformat(value[:10])
    except ValueError as error:
        raise OrganizerError("date %r is not an ISO timestamp." % (value,)) from error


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
        raise OrganizerError(message + ".") from error
    except (urllib.error.URLError, OSError) as error:
        raise OrganizerError("GET %s failed (%s)." % (url, error)) from error
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise OrganizerError("GET %s returned invalid JSON (%s)." % (url, error)) from error


def _get(fetch, url, token, optional=False):
    return fetch(url, token, optional=optional)


def _paged(fetch, url, token, label):
    """Return all rows of a list endpoint, with a page limit."""
    rows = []
    separator = "&" if "?" in url else "?"
    for page in range(1, MAX_PAGES + 1):
        data = _get(fetch, "%s%sper_page=%d&page=%d" % (url, separator, PER_PAGE, page), token)
        if not isinstance(data, list):
            raise OrganizerError(
                "%s returned %s, not a list." % (label, type(data).__name__)
            )
        rows.extend(data)
        if len(data) < PER_PAGE:
            return rows
    raise OrganizerError(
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


def _plain_readme(text):
    """True when README text says what the repository does and how to run it."""
    if text is None:
        return False
    stripped = text.strip()
    if len(stripped) < 80 or "#" not in stripped:
        return False
    lower = stripped.lower()
    return any(word in lower for word in RUN_WORDS)


def _title_text(value, limit=60):
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def fetch_facts(repo, token, today, fetch):
    """Read the facts one dry-run report needs with GET requests only."""
    api = DEFAULT_API
    base = "%s/repos/%s" % (api, repo)
    meta = _get(fetch, base, token)
    if not isinstance(meta, dict):
        raise OrganizerError("repository %s returned %s, not an object." % (repo, type(meta).__name__))
    default_branch = meta.get("default_branch")

    labels = _paged(fetch, "%s/labels" % base, token, "labels for %s" % repo)
    label_names = []
    for row in labels:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise OrganizerError("labels for %s returned a row with no name." % repo)
        label_names.append(row["name"])

    issues = _paged(fetch, "%s/issues?state=open" % base, token, "open issues for %s" % repo)
    unlabeled = []
    quiet_issues = []
    for row in issues:
        if not isinstance(row, dict):
            raise OrganizerError("open issues for %s returned a row that is not an object." % repo)
        if "pull_request" in row:
            continue
        number = row.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise OrganizerError("open issues for %s returned a row with no issue number." % repo)
        row_labels = row.get("labels") or []
        if not isinstance(row_labels, list):
            raise OrganizerError("issue #%d for %s has labels that are not a list." % (number, repo))
        if not row_labels:
            unlabeled.append(number)
        updated = _iso_date(row.get("updated_at"))
        days = (today - updated).days
        if days >= QUIET_DAYS:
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
            raise OrganizerError("branches for %s returned a row with no name." % repo)
        name = row["name"]
        if name == default_branch:
            continue
        commits = _get(fetch, "%s/commits/%s?per_page=1" % (base, name), token)
        if not isinstance(commits, list):
            raise OrganizerError(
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
        if days >= QUIET_DAYS:
            quiet_branches.append(
                {
                    "name": name,
                    "committed": committed.isoformat(),
                    "days": days,
                }
            )

    templates_missing = []
    for label, paths in sorted(TEMPLATE_PATHS.items()):
        found = False
        for rel in paths:
            if _get(fetch, "%s/contents/%s" % (base, rel), token, optional=True) is not None:
                found = True
                break
        if not found:
            templates_missing.append(label)

    readme_row = _get(fetch, "%s/readme" % base, token, optional=True)
    if readme_row is None:
        readme_state = "missing"
    elif _plain_readme(_decode_content(readme_row)):
        readme_state = "plain"
    else:
        readme_state = "needs work"

    return {
        "labels": label_names,
        "unlabeled": sorted(set(unlabeled)),
        "quiet_issues": quiet_issues,
        "quiet_branches": quiet_branches,
        "templates_missing": templates_missing,
        "readme_state": readme_state,
    }


def build_report_lines(repo, facts):
    """Return the plain report lines for one repository that is on."""
    existing = {name.lower() for name in facts["labels"]}
    add_labels = [label for label in DEFAULT_LABELS if label.lower() not in existing]
    unlabeled = ", ".join("#%d" % number for number in facts["unlabeled"]) or "none"
    quiet_issues = "; ".join(
        '#%d "%s" last updated %s (%d days)'
        % (item["number"], item["title"], item["updated"], item["days"])
        for item in facts["quiet_issues"]
    ) or "none"
    quiet_branches = "; ".join(
        "%s last commit %s (%d days)"
        % (item["name"], item["committed"], item["days"])
        for item in facts["quiet_branches"]
    ) or "none"
    missing_templates = ", ".join(facts["templates_missing"]) or "none"
    state = facts["readme_state"]
    if state == "missing":
        readme = "yes (no README found)"
    elif state == "plain":
        readme = "no"
    else:
        readme = "yes (README does not say what it does and how to run it)"
    return [
        "%s: on - dry run report; no changes written." % repo,
        "  labels to add: %s" % (", ".join(add_labels) or "none"),
        "  issues with no label: %s" % unlabeled,
        "  quiet issues (30 days or more): %s" % quiet_issues,
        "  quiet branches (30 days or more): %s" % quiet_branches,
        "  missing templates: %s" % missing_templates,
        "  missing plain README: %s" % readme,
    ]


def _off_lines(settings):
    lines = []
    for entry in settings["repositories"]:
        repo = entry["repository"]
        if not settings["master"]:
            lines.append("%s: off - master switch is off; nothing to do." % repo)
        else:
            lines.append("%s: off - repository switch is off; nothing to do." % repo)
    return lines


def main(argv=None, fetch=None, environ=None):
    """Run the organizer dry run. Return 0 on a report, 2 on a bad setting or read."""
    parser = argparse.ArgumentParser(
        description="Repository Organizer switch and read-only dry-run report (P90)."
    )
    parser.add_argument(
        "--settings",
        default=DEFAULT_SETTINGS,
        help="path to config/organizer.json (default: repo settings file)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the report; this piece writes nothing anywhere",
    )
    parser.add_argument(
        "--today",
        default=None,
        help="UTC date YYYY-MM-DD used for the 30-day quiet test (default: today)",
    )
    args = parser.parse_args(argv)
    if fetch is None:
        fetch = _http_get
    env = os.environ if environ is None else environ
    token = env.get("GITHUB_TOKEN") or env.get("GH_TOKEN") or ""
    try:
        settings = load_settings(args.settings)
        if settings is None:
            print(
                "Repository Organizer: settings file not found at %s; "
                "organizer is off for every repository." % args.settings
            )
            return 0
        today = parse_today(args.today)
        if not settings["master"]:
            for line in _off_lines(settings):
                print(line)
            return 0
        if not args.dry_run:
            print("Repository Organizer: dry run only; no changes are written.")
        for entry in settings["repositories"]:
            repo = entry["repository"]
            if not entry["enabled"]:
                print("%s: off - repository switch is off; nothing to do." % repo)
                continue
            facts = fetch_facts(repo, token, today, fetch)
            for line in build_report_lines(repo, facts):
                print(line)
        return 0
    except OrganizerError as error:
        print("Repository Organizer: %s" % error)
        return 2


if __name__ == "__main__":
    sys.exit(main())
