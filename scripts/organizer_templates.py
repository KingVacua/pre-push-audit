#!/usr/bin/env python3
"""Preview and, only with the write switch on, add the two missing templates.

The Repository Organizer can add one issue template and one pull request
template to a repository that has neither. This tool has two modes for one
named repository:

- `--preview` prints the exact two files with their full content and path. It
  writes nothing and calls no host. It works for either live repository,
  KingVacua/pre-push-audit and KingVacua/db-hygiene-audit.
- `--write` opens one pull request on a new branch with those two files. It
  runs only when the top-level `allow_template_pull_requests` switch in
  `config/organizer.json` is `true` and the repository is on in the same
  settings file.

The write path refuses plainly when the switch is off, when the repository is
not listed or is switched off, when the repository already has an issue
template or a pull request template, or when the branch already exists. It
never force-pushes and never overwrites an existing template. The pull request
has no auto-merge marker and the tool never merges it: a person reviews the
files and merges the pull request by hand.

This tool does not change the daily report path and does not change any label
path.

Usage:
    python3 scripts/organizer_templates.py --preview --repo KingVacua/pre-push-audit
    python3 scripts/organizer_templates.py --preview --repo KingVacua/db-hygiene-audit
    python3 scripts/organizer_templates.py --write --repo KingVacua/pre-push-audit

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

import organizer_core as core  # noqa: E402
import repo_organizer as organizer  # noqa: E402

DEFAULT_API = "https://api.github.com"
TIMEOUT_SECONDS = 30
SWITCH_NAME = "allow_template_pull_requests"
BRANCH_PREFIX = "organizer-templates-"
PR_TITLE = "Add the missing issue and pull request templates"
PR_BODY = """This pull request adds one issue template and one pull request template to this repository.

Files added:
- `{issue_path}`
- `{pull_path}`

The Repository Organizer opened this pull request with `scripts/organizer_templates.py`. It does not merge it and will not merge it. A person must review this pull request and merge it by hand.

<!-- organizer-templates:hand-merge -->
"""
COMMIT_MESSAGE = "Add the missing issue and pull request templates"

ISSUE_TEMPLATE_CONTENT = """---
name: Issue
about: Report a problem or ask for a change
title: ""
labels: ""
assignees: ""
---

## What is wrong or what do you want

## How to reproduce it

## What you expected

## What you saw

## How to check it
"""

PULL_REQUEST_TEMPLATE_CONTENT = """## What this changes

## Why

## How it was checked
"""

TEMPLATE_FILES = (
    {
        "name": "issue template",
        "path": ".github/ISSUE_TEMPLATE/issue.md",
        "content": ISSUE_TEMPLATE_CONTENT,
    },
    {
        "name": "pull request template",
        "path": ".github/PULL_REQUEST_TEMPLATE.md",
        "content": PULL_REQUEST_TEMPLATE_CONTENT,
    },
)


class ApiError(core.OrganizerError):
    """One GitHub API call failed. `status` is the HTTP code when there is one."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _github_call(token, api_url=DEFAULT_API):
    """Return a callable that sends one GitHub API request and returns JSON."""

    base = api_url.rstrip("/")

    def call(method, path, fields=None):
        url = base + path
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-repository-organizer",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = "Bearer %s" % token
        data = None
        if fields is not None:
            data = json.dumps(fields).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = error.read(300).decode("utf-8", "replace").replace("\n", " ").strip()
            except (AttributeError, OSError):
                detail = ""
            message = "%s %s returned HTTP %s" % (
                method,
                url,
                getattr(error, "code", "error"),
            )
            if detail:
                message += " (%s)" % detail
            raise ApiError(message + ".", getattr(error, "code", None)) from error
        except (urllib.error.URLError, OSError) as error:
            raise ApiError("%s %s failed (%s)." % (method, url, error)) from error
        if not body:
            return {}
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeError, ValueError) as error:
            raise ApiError(
                "%s %s returned invalid JSON (%s)." % (method, url, error)
            ) from error

    return call


def _get_optional(api_call, path):
    """GET one resource. Return None when GitHub answers 404 or the host says None."""
    try:
        return api_call("GET", path, None)
    except core.OrganizerError as error:
        if getattr(error, "status", None) == 404:
            return None
        raise


def preview_lines(repo, allow_templates):
    """Return the plain preview lines for one repository. No network call."""
    lines = [
        "Repository Organizer template preview for %s" % repo,
        "Dry run only: no file is written and no pull request is opened.",
        "Write switch %s: %s" % (SWITCH_NAME, "on" if allow_templates else "off"),
        "Templates this preview would add (%d):" % len(TEMPLATE_FILES),
    ]
    for item in TEMPLATE_FILES:
        lines.append("")
        lines.append("Name: %s" % item["name"])
        lines.append("Path: %s" % item["path"])
        lines.append("--- begin %s ---" % item["path"])
        lines.extend(item["content"].splitlines())
        lines.append("--- end %s ---" % item["path"])
    return lines


def _sha_from_ref(ref):
    if isinstance(ref, dict):
        obj = ref.get("object")
        if isinstance(obj, dict) and isinstance(obj.get("sha"), str) and obj["sha"]:
            return obj["sha"]
    raise core.OrganizerError("GitHub returned a branch reference with no commit sha.")


def existing_templates(api_call, repo):
    """Return [(label, path)] for templates the repository already has."""
    found = []
    for label in sorted(core.TEMPLATE_PATHS_GITHUB):
        for rel in core.TEMPLATE_PATHS_GITHUB[label]:
            row = _get_optional(api_call, "/repos/%s/contents/%s" % (repo, rel))
            if row is not None:
                found.append((label, rel))
                break
    return found


def open_template_pull_request(api_call, repo, branch, out=print):
    """Open one pull request with the two missing templates. Return 0 or 2."""
    found = existing_templates(api_call, repo)
    if found:
        if len(found) == len(core.TEMPLATE_PATHS_GITHUB):
            out(
                "%s: already has both the issue template and the pull request "
                "template; nothing to add and no pull request is opened." % repo
            )
        else:
            label, rel = found[0]
            out(
                "%s: already has a %s at %s; refusing to overwrite it and "
                "opening no pull request." % (repo, label, rel)
            )
        return 2
    if _get_optional(api_call, "/repos/%s/git/ref/heads/%s" % (repo, branch)) is not None:
        out(
            "%s: branch %s already exists; refusing to reuse or force it and "
            "opening no pull request." % (repo, branch)
        )
        return 2
    meta = api_call("GET", "/repos/%s" % repo, None)
    default = meta.get("default_branch") if isinstance(meta, dict) else None
    if not isinstance(default, str) or not default:
        raise core.OrganizerError("repository %s returned no default branch." % repo)
    base_sha = _sha_from_ref(
        api_call("GET", "/repos/%s/git/ref/heads/%s" % (repo, default), None)
    )
    commit = api_call("GET", "/repos/%s/git/commits/%s" % (repo, base_sha), None)
    tree = commit.get("tree") if isinstance(commit, dict) else None
    tree_sha = tree.get("sha") if isinstance(tree, dict) else None
    if not isinstance(tree_sha, str) or not tree_sha:
        raise core.OrganizerError("commit %s in %s returned no tree sha." % (base_sha, repo))
    entries = [
        {
            "path": item["path"],
            "mode": "100644",
            "type": "blob",
            "content": item["content"],
        }
        for item in TEMPLATE_FILES
    ]
    new_tree = api_call(
        "POST",
        "/repos/%s/git/trees" % repo,
        {"base_tree": tree_sha, "tree": entries},
    )
    new_tree_sha = new_tree.get("sha") if isinstance(new_tree, dict) else None
    if not isinstance(new_tree_sha, str) or not new_tree_sha:
        raise core.OrganizerError("GitHub did not return a tree sha for %s." % repo)
    new_commit = api_call(
        "POST",
        "/repos/%s/git/commits" % repo,
        {"message": COMMIT_MESSAGE, "tree": new_tree_sha, "parents": [base_sha]},
    )
    new_commit_sha = new_commit.get("sha") if isinstance(new_commit, dict) else None
    if not isinstance(new_commit_sha, str) or not new_commit_sha:
        raise core.OrganizerError("GitHub did not return a commit sha for %s." % repo)
    api_call(
        "POST",
        "/repos/%s/git/refs" % repo,
        {"ref": "refs/heads/%s" % branch, "sha": new_commit_sha},
    )
    issue_path = TEMPLATE_FILES[0]["path"]
    pull_path = TEMPLATE_FILES[1]["path"]
    pr = api_call(
        "POST",
        "/repos/%s/pulls" % repo,
        {
            "title": PR_TITLE,
            "body": PR_BODY.format(issue_path=issue_path, pull_path=pull_path),
            "head": branch,
            "base": default,
        },
    )
    number = pr.get("number") if isinstance(pr, dict) else None
    if isinstance(number, bool) or not isinstance(number, int):
        raise core.OrganizerError("GitHub did not return a pull request number for %s." % repo)
    url = pr.get("html_url") if isinstance(pr.get("html_url"), str) else ""
    line = (
        "%s: opened pull request #%d with the issue template and the pull "
        "request template." % (repo, number)
    )
    if url:
        line += " %s" % url
    out(line)
    out(
        "A person must review the pull request and merge it by hand. "
        "The organizer never merges a template pull request."
    )
    return 0


def main(argv=None, api_call=None, out=print, environ=None):
    """Preview or open one template pull request. Return 0 on ok, 2 on a refusal."""
    parser = argparse.ArgumentParser(
        description="Preview or open one Repository Organizer template pull request."
    )
    parser.add_argument("--repo", required=True, help="repository owner/name")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--preview",
        action="store_true",
        help="print the exact template files and write nothing",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="open one pull request with the missing templates when the write switch is on",
    )
    parser.add_argument(
        "--settings",
        default=organizer.DEFAULT_SETTINGS,
        help="path to config/organizer.json (default: repo settings file)",
    )
    parser.add_argument(
        "--today",
        default=None,
        help="UTC date YYYY-MM-DD used in the branch name (default: today)",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="GitHub token (default: GITHUB_TOKEN or GH_TOKEN from the environment)",
    )
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        if not organizer.REPO_NAME_RE.match(args.repo):
            raise core.OrganizerError(
                "repository must be owner/name, got %r." % args.repo
            )
        settings = organizer.load_settings(args.settings)
        allow_templates = bool(settings and settings.get(SWITCH_NAME))
        if args.preview:
            for line in preview_lines(args.repo, allow_templates):
                out(line)
            return 0
        if settings is None:
            out(
                "Repository Organizer: settings file not found at %s; "
                "%s is off; no pull request is opened." % (args.settings, SWITCH_NAME)
            )
            return 2
        if not allow_templates:
            out(
                "Repository Organizer: template pull requests are off; %s is "
                "false in %s. Set it to true after a person reviews the "
                "preview." % (SWITCH_NAME, args.settings)
            )
            return 2
        entry = None
        for candidate in settings["repositories"]:
            if candidate["repository"] == args.repo:
                entry = candidate
                break
        if entry is None:
            out(
                "Repository Organizer: %s is not listed in the organizer "
                "settings; no pull request is opened." % args.repo
            )
            return 2
        if not settings["master"] or not entry["enabled"]:
            out(
                "Repository Organizer: %s is switched off in the organizer "
                "settings; no pull request is opened." % args.repo
            )
            return 2
        today = organizer.parse_today(args.today)
        branch = "%s%s" % (BRANCH_PREFIX, today.isoformat())
        token = args.token or env.get("GITHUB_TOKEN") or env.get("GH_TOKEN") or ""
        caller = api_call if api_call is not None else _github_call(token)
        return open_template_pull_request(caller, args.repo, branch, out)
    except core.OrganizerError as error:
        out("Repository Organizer: %s" % error)
        return 2


if __name__ == "__main__":
    sys.exit(main())
