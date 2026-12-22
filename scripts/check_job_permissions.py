#!/usr/bin/env python3
"""Compare each GitHub Actions job token with what its steps need (rule P73, K-88).

K-88 was a red `automations` daily digest: `.github/workflows/scheduled-job.yml`
set top-level `permissions: contents: read`, the `digest` job had no
`permissions:` block, and inherited that list. Every unlisted scope became
`none`. The job ran `jobs/scheduled-job.mjs digest` -> `readRepo()`, which calls
`GET /repos/{repo}/issues`, and the request returned 403. The job's own token
could not read issues. The sibling `check` job had its own block with
`issues: write`, so it passed.

Rule P73 reads every workflow file in a checkout and works out what each job
needs from what it runs:

- inline `gh`, `curl`, `git push` and GitHub API calls;
- `actions/github-script` scripts;
- known release, package and comment actions;
- local Python, JavaScript and Node scripts the job calls, following local
  imports.

It then compares those needs with the token the job gets. A job's own
`permissions:` block replaces the top-level block, and an unlisted scope is
`none`. It refuses to pass, one plain line per fault, when:

1. a job reads issues with no `issues` grant;
2. a job needs a write scope it does not have;
3. a job has no `permissions:` block while the workflow sets a top-level list;
4. a workflow or job grants `write-all`;
5. a job grants more than its steps use.

A workflow with no `permissions:` anywhere and no API step passes. A step that
only reads files, runs tests or builds needs no scope. Workflows that do not
parse are left to P43.

Usage:
    python3 scripts/check_job_permissions.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_job_permissions.py <repo-root> --clones clones

Output: one line per finding, `repo/file.yml:line: P73 what is wrong and how to
fix it (K-88).`, then a count. Exit 1 when there are findings or the check
itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys

import workflow_text as check_workflows

RULE = "P73"
CAUSE = "K-88"
CONTRACT = os.path.join("contract", "contract.json")
MAX_SCRIPT_BYTES = 1024 * 1024
MODELED_SCOPES = (
    "actions",
    "checks",
    "contents",
    "issues",
    "packages",
    "pull-requests",
)
WRITE_SCOPES = ("actions", "checks", "contents", "issues", "packages", "pull-requests")

# Endpoint path shapes in scripts and inline commands. A path after a slash
# is an endpoint. A bare path in quotes ("issues", "pulls") needs API context,
# so a text string such as "issues/issue-" in a document check is not one.
ISSUE_PATH_RE = re.compile(r"""[/]issues(?:[/?]|["'`]|$)""")
PULL_PATH_RE = re.compile(r"""[/]pulls(?:[/?]|["'`]|$)""")
RELEASE_PATH_RE = re.compile(r"""[/]releases(?:[/?]|["'`]|$)""")
ACTIONS_PATH_RE = re.compile(
    r"""[/]actions/(?:runs|workflows|artifacts|jobs)(?:[/?]|["'`]|$)"""
)
CHECKS_PATH_RE = re.compile(r"""[/]check-runs(?:[/?]|["'`]|$)""")
CONTENTS_PATH_RE = re.compile(
    r"""[/](?:git/(?:refs|commits|blobs|trees)|contents)(?:[/?]|["'`]|$)"""
)
WEAK_ISSUE_PATH_RE = re.compile(r"""["'`}]issues(?:[/?]|["'`]|$)""")
WEAK_PULL_PATH_RE = re.compile(r"""["'`}]pulls(?:[/?]|["'`]|$)""")
WEAK_RELEASE_PATH_RE = re.compile(r"""["'`}]releases(?:[/?]|["'`]|$)""")
WEAK_ACTIONS_PATH_RE = re.compile(
    r"""["'`}]actions/(?:runs|workflows|artifacts|jobs)(?:[/?]|["'`]|$)"""
)
WEAK_CHECKS_PATH_RE = re.compile(r"""["'`}]check-runs(?:[/?]|["'`]|$)""")
WEAK_CONTENTS_PATH_RE = re.compile(
    r"""["'`}](?:git/(?:refs|commits|blobs|trees)|contents)(?:[/?]|["'`]|$)"""
)
API_CONTEXT_RE = re.compile(
    r"""(?i)(?:\.(?:call|request|fetch)\s*\(|"""
    r"""\b(?:api|client|github|gh|octokit)\b|https?://|/repos/|\bendpoint\b|\burl\b|\bpath\b)"""
)


def _path_match(strong, weak, line):
    if strong.search(line):
        return True
    return bool(weak.search(line) and API_CONTEXT_RE.search(line))

WRITE_METHOD_RE = re.compile(
    r"""(?i)(?:\bPOST\b|\bPATCH\b|\bPUT\b|\bDELETE\b"""
    r"""|\.(?:post|patch|put|delete)\s*\("""
    r"""|\b(?:post|patch|put|delete)\s*\("""
    r"""|\bmethod\s*[:=]\s*["'](?:post|patch|put|delete)["']"""
    r"""|["'](?:POST|PATCH|PUT|DELETE)["'])"""
)
API_CALL_WRITE_RE = re.compile(
    r"""(?i)\b(?:api|client|gh)\.(?:call|request)\(\s*["'`]"""
)
GH_ISSUE_WRITE_RE = re.compile(
    r"\bgh\s+issue\s+(?:create|edit|close|reopen|comment|lock|unlock|delete|transfer|pin|unpin)\b"
)
GH_ISSUE_READ_RE = re.compile(r"\bgh\s+issue\s+(?:list|view|status|diff)\b")
GH_LABEL_WRITE_RE = re.compile(r"\bgh\s+label\s+(?:create|edit|delete|clone)\b")
GH_LABEL_READ_RE = re.compile(r"\bgh\s+label\s+list\b")
GH_PR_WRITE_RE = re.compile(
    r"\bgh\s+pr\s+(?:create|edit|close|reopen|merge|comment|review|ready|lock|unlock)\b"
)
GH_PR_READ_RE = re.compile(r"\bgh\s+pr\s+(?:list|view|status|diff|checks)\b")
GH_RELEASE_WRITE_RE = re.compile(r"\bgh\s+release\s+(?:create|upload|edit|delete)\b")
GH_RELEASE_READ_RE = re.compile(r"\bgh\s+release\s+(?:list|view|download)\b")
GH_WORKFLOW_WRITE_RE = re.compile(r"\bgh\s+workflow\s+(?:run|enable|disable)\b")
GH_WORKFLOW_READ_RE = re.compile(r"\bgh\s+workflow\s+(?:list|view)\b")
GH_RUN_WRITE_RE = re.compile(r"\bgh\s+run\s+(?:rerun|cancel|delete)\b")
GH_RUN_READ_RE = re.compile(r"\bgh\s+run\s+(?:list|view|download|watch)\b")
PACKAGE_COMMAND_RE = re.compile(
    r"""(?i)\b(?:npm\s+publish|twine\s+upload|docker\s+push|podman\s+push|"""
    r"""cargo\s+publish|gem\s+push|nuget\s+push|dotnet\s+nuget\s+push)\b|"""
    r"""\bmvn\b[^\n]*\bdeploy\b|https?://[^\s"']*(?:ghcr\.io|pkg\.github\.com)"""
)
RELEASE_ACTION_RE = re.compile(
    r"""(?i)^(?:softprops/action-gh-release|ncipollo/release-action|"""
    r"""actions/create-release|actions/upload-release-asset|"""
    r"""actions/create-release-action|google-github-actions/release-please-action)@"""
)
PACKAGE_ACTION_RE = re.compile(
    r"""(?i)^(?:pypa/gh-action-pypi-publish|js-devtools/npm-publish|"""
    r"""docker/build-push-action|ghcr\.io/)@"""
)
GITHUB_SCRIPT_RE = re.compile(r"^actions/github-script@", re.I)
CHECKOUT_RE = re.compile(r"^actions/checkout@", re.I)
ISSUES_ACTION_RE = re.compile(
    r"""(?i)^(?:actions/stale|actions/labeler|actions-ecosystem/action-add-labels|"""
    r"""actions-ecosystem/action-remove-labels|git-guardian/issue-labeler)@"""
)
PR_ACTION_RE = re.compile(
    r"""(?i)^(?:actions/create-pull-request|peter-evans/create-pull-request|"""
    r"""peter-evans/close-pull-request|repo-compare/pr-labeler)@"""
)
GH_SCRIPT_ISSUES_WRITE_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.issues\.(?:create|update|createComment|updateComment|"
    r"deleteComment|delete|addLabels|removeLabel|setLabels|addAssignees|removeAssignees|"
    r"lock|unlock|transfer)\b"
)
GH_SCRIPT_ISSUES_READ_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.issues\.(?:get|listForRepo|listForOrg|listComments|"
    r"getComment|listLabelsForRepo|listLabelsOnIssue|listEvents|listEventsForRepo|"
    r"listMilestones|getMilestone|listAssignees|checkUserCanBeAssigned)\b"
)
GH_SCRIPT_PR_WRITE_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.pulls\.(?:create|update|createReview|createReviewComment|"
    r"createReplyForReviewComment|updateReview|updateReviewComment|deleteReviewComment|"
    r"merge|requestReviewers|removeRequestedReviewers|submitReview)\b"
)
GH_SCRIPT_PR_READ_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.pulls\.(?:get|list|listFiles|listComments|"
    r"listReviews|listCommits|getReview|getReviewComment)\b"
)
GH_SCRIPT_RELEASE_WRITE_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.repos\.(?:createRelease|updateRelease|"
    r"uploadReleaseAsset|deleteRelease|deleteReleaseAsset|createOrUpdateFileContents|"
    r"deleteFile|merge)\b"
)
GH_SCRIPT_RELEASE_READ_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.repos\.(?:getRelease|getReleaseByTag|listReleases|"
    r"listReleaseAssets|getContent|getContentFile|downloadArchive)\b"
)
GH_SCRIPT_ACTIONS_WRITE_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.actions\.(?:createWorkflowDispatch|reRunWorkflow|"
    r"cancelWorkflowRun|deleteWorkflowRun|enableWorkflow|disableWorkflow)\b"
)
GH_SCRIPT_ACTIONS_READ_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.actions\.(?:listWorkflowRuns|getWorkflowRun|"
    r"listWorkflowRunArtifacts|downloadArtifact|listJobsForWorkflowRun|listWorkflows|"
    r"getWorkflow|listRepoWorkflows)\b"
)
GH_SCRIPT_CHECKS_WRITE_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.checks\.(?:create|update|rerequestSuite)\b"
)
GH_SCRIPT_CHECKS_READ_RE = re.compile(
    r"(?:github|octokit)(?:\.rest)?\.checks\.(?:get|listForSuite|listForRef|getSuite)\b"
)
LOCAL_PATH_RE = re.compile(
    r"(?<![\w./-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|mjs|js|sh))"
)
JS_IMPORT_FROM_RE = re.compile(
    r"""import\s+(?:[A-Za-z0-9_$*{}\s,]+\s+from\s+)?["'](\.{1,2}/[^"']+)["']"""
)
JS_IMPORT_NAMES_RE = re.compile(
    r"""import\s*\{([^}]*)\}\s*from\s*["'](\.{1,2}/[^"']+)["']"""
)
JS_DEFAULT_IMPORT_RE = re.compile(
    r"""import\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*(?:,\s*\{[^}]*\})?\s*from\s*["'](\.{1,2}/[^"']+)["']"""
)
JS_FUNCTION_RE = re.compile(
    r"""(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\([^)]*\)\s*\{|"""
    r"""(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>\s*\{"""
)
JS_TASKS_RE = re.compile(r"\b(?:const|let|var)\s+tasks\s*=\s*\{")


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = str(message).rstrip()
    if text.endswith("."):
        text = text[:-1]
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text, CAUSE))


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_job_permissions.py (%s)."
        % (RULE, type(error).__name__, check_workflows.short_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _read_text(path, limit=MAX_SCRIPT_BYTES):
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    try:
        if os.path.getsize(path) > limit:
            return None
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def _falseish(value):
    return str(value or "").strip().lower() in ("false", "0", "no", "off", "none")


# --------------------------------------------------------------------------- #
# Permissions
# --------------------------------------------------------------------------- #


def _unquote(value):
    text = str(value).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def parse_permissions(value):
    """Return None when absent, 'read-all'/'write-all', or a scope mapping."""
    if value is None:
        return None
    if isinstance(value, dict):
        result = {}
        for scope, access in value.items():
            result[_unquote(scope)] = _unquote(access).lower()
        return result
    text = _unquote(value).strip()
    if text in ("", "{}", "null", "~"):
        return {}
    lower = text.lower()
    if lower in ("read-all", "write-all"):
        return lower
    if text.startswith("{") and text.endswith("}"):
        inner = text[1:-1].strip()
        if not inner:
            return {}
        result = {}
        for piece in check_workflows._split_flow(inner):
            if ":" not in piece:
                raise ValueError("expected `scope: access` in permissions mapping")
            scope, access = piece.split(":", 1)
            result[_unquote(scope)] = _unquote(access).lower()
        return result
    raise ValueError("invalid permissions value `%s`" % check_workflows.short_text(text, 60))


def _grants(perm, scope, access):
    """True when a parsed permissions value allows access to scope."""
    if perm is None:
        return False
    if perm == "write-all":
        return True
    if perm == "read-all":
        return access == "read"
    if not isinstance(perm, dict):
        return False
    value = perm.get(scope)
    if value == "write":
        return True
    if value == "read" and access == "read":
        return True
    return False


def _effective(top, job):
    """Return the token the job gets and whether the job set its own block."""
    own = parse_permissions(job.get("permissions")) if "permissions" in job else None
    if own is not None:
        return own, "job"
    if top is not None:
        return top, "top"
    return None, "none"


# --------------------------------------------------------------------------- #
# Need extraction
# --------------------------------------------------------------------------- #


def _add(needs, scope, access, reason=None):
    old = needs.get(scope)
    if old != "write":
        if access == "write" or old is None:
            needs[scope] = access
    if reason:
        needs.setdefault("_reasons", {})
        needs["_reasons"].setdefault(scope, set()).add(reason)


def _window(lines, index, before=2, after=3):
    start = max(0, index - before)
    end = min(len(lines), index + after + 1)
    return "\n".join(lines[start:end])


def _active_line(line):
    stripped = line.lstrip()
    if not stripped:
        return False
    if stripped.startswith(("#", "//", "*", "/*", "--")):
        return False
    return True


def _has_write_marker(text):
    return bool(WRITE_METHOD_RE.search(text))


def _split_call_args(text, start):
    """Split the top-level arguments of a call whose `(` is at start."""
    depth = 0
    quote = None
    args = []
    current = []
    index = start
    while index < len(text):
        ch = text[index]
        if quote:
            current.append(ch)
            if ch == "\\":
                if index + 1 < len(text):
                    current.append(text[index + 1])
                index += 2
                continue
            if ch == quote:
                quote = None
            index += 1
            continue
        if ch in "\"'`":
            quote = ch
            current.append(ch)
        elif ch in "([{":
            depth += 1
            current.append(ch)
        elif ch in ")]}":
            depth -= 1
            if depth == 0 and ch == ")":
                args.append("".join(current))
                return args
            current.append(ch)
        elif ch == "," and depth == 1:
            args.append("".join(current))
            current = []
        else:
            current.append(ch)
        index += 1
    return args


def _line_is_api_call_write(line):
    for match in API_CALL_WRITE_RE.finditer(line):
        open_index = line.find("(", match.start())
        if open_index == -1:
            continue
        args = _split_call_args(line, open_index)
        if len(args) < 2:
            continue
        if any(re.search(r"""(?i)method\s*=\s*["']GET["']""", arg) for arg in args):
            continue
        if any(re.search(r"""(?i)["']GET["']""", arg) for arg in args):
            continue
        return True
    return False


def _scan_api_text(text, needs, allow_commands=True):
    """Add needs from one block of Python, JavaScript or shell text."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # Shared GitHub client helper methods such as client.create_issue().
    if re.search(r"\.(?:create_issue|update_issue|save_issue|find_or_create_issue)\s*\(", text):
        _add(needs, "issues", "write", "writes issues")
    elif re.search(r"\.(?:find_issue|list_issues|get_issue|open_issues)\s*\(", text):
        _add(needs, "issues", "read", "reads issues")
    if re.search(r"\.(?:comment_issue|close_issue)\s*\(", text):
        _add(needs, "issues", "write", "writes issues")
    if re.search(r"\.(?:create_comment|update_comment)\s*\(", text):
        _add(needs, "issues", "write", "writes issues")
    if re.search(r"\.(?:latest_backup_artifact|download_artifact|latest_backup_run|list_workflow_runs)\s*\(", text):
        _add(needs, "actions", "read", "reads workflow runs or artifacts")
    if re.search(
        r"""["']issue["']\s*,\s*["'](?:create|edit|comment|close|reopen|delete|lock|unlock|transfer|pin|unpin)["']""",
        text,
    ):
        _add(needs, "issues", "write", "writes issues")
    elif re.search(
        r"""["']issue["']\s*,\s*["'](?:list|view|status|diff)["']""", text
    ):
        _add(needs, "issues", "read", "reads issues")
    # A helper that takes an issue endpoint as a variable and posts to it, such
    # as report.py endpoint=f"{PREFIX}issues/{issue}/comments" then api(endpoint,"POST").
    if re.search(r"""(?:[/"'`}])issues(?:[/?]|["'`])""", text) and re.search(
        r"""(?i)(?:\bapi\s*\([^\n]*["'](?:POST|PATCH|PUT|DELETE)["']|\.(?:post|patch|put|delete)\s*\(|method\s*=\s*["'](?:POST|PATCH|PUT|DELETE)["'])""",
        text,
    ):
        _add(needs, "issues", "write", "writes issues")
    # GitHub Script / Octokit calls.
    if GH_SCRIPT_ISSUES_WRITE_RE.search(text):
        _add(needs, "issues", "write", "writes issues")
    elif GH_SCRIPT_ISSUES_READ_RE.search(text):
        _add(needs, "issues", "read", "reads issues")
    if GH_SCRIPT_PR_WRITE_RE.search(text):
        _add(needs, "pull-requests", "write", "writes a pull request or comment")
    elif GH_SCRIPT_PR_READ_RE.search(text):
        _add(needs, "pull-requests", "read", "reads pull requests")
    if GH_SCRIPT_RELEASE_WRITE_RE.search(text):
        _add(needs, "contents", "write", "writes a release or repository file")
    elif GH_SCRIPT_RELEASE_READ_RE.search(text):
        _add(needs, "contents", "read", "reads repository content")
    if GH_SCRIPT_ACTIONS_WRITE_RE.search(text):
        _add(needs, "actions", "write", "dispatches or changes a workflow run")
    elif GH_SCRIPT_ACTIONS_READ_RE.search(text):
        _add(needs, "actions", "read", "reads workflow runs")
    if GH_SCRIPT_CHECKS_WRITE_RE.search(text):
        _add(needs, "checks", "write", "writes a check run")
    elif GH_SCRIPT_CHECKS_READ_RE.search(text):
        _add(needs, "checks", "read", "reads check runs")

    for index, line in enumerate(lines):
        if not _active_line(line):
            continue
        window = _window(lines, index)
        if _path_match(ISSUE_PATH_RE, WEAK_ISSUE_PATH_RE, line):
            if _has_write_marker(window) or _line_is_api_call_write(line):
                _add(needs, "issues", "write", "writes issues")
            else:
                _add(needs, "issues", "read", "reads issues")
        if _path_match(PULL_PATH_RE, WEAK_PULL_PATH_RE, line):
            write = _has_write_marker(window) or _line_is_api_call_write(line)
            if write:
                reason = (
                    "comments on or writes a pull request"
                    if "comments" in window or "comment" in window
                    else "writes a pull request"
                )
                _add(needs, "pull-requests", "write", reason)
            else:
                _add(needs, "pull-requests", "read", "reads pull requests")
        if _path_match(RELEASE_PATH_RE, WEAK_RELEASE_PATH_RE, line):
            if _has_write_marker(window) or _line_is_api_call_write(line):
                _add(needs, "contents", "write", "writes a release")
            else:
                _add(needs, "contents", "read", "reads a release")
        if _path_match(ACTIONS_PATH_RE, WEAK_ACTIONS_PATH_RE, line):
            if _has_write_marker(window) or _line_is_api_call_write(line):
                _add(needs, "actions", "write", "dispatches or changes a workflow run")
            else:
                _add(needs, "actions", "read", "reads workflow runs")
        if _path_match(CHECKS_PATH_RE, WEAK_CHECKS_PATH_RE, line):
            if _has_write_marker(window) or _line_is_api_call_write(line):
                _add(needs, "checks", "write", "writes a check run")
            else:
                _add(needs, "checks", "read", "reads check runs")
        if _path_match(CONTENTS_PATH_RE, WEAK_CONTENTS_PATH_RE, line):
            if _has_write_marker(window) or _line_is_api_call_write(line):
                _add(needs, "contents", "write", "writes repository content")
            else:
                _add(needs, "contents", "read", "reads repository content")
        # Endpoints that only make sense as a write.
        if re.search(
            r"""actions/(?:workflows|runs)/[^\s\"'`]*(?:dispatches|rerun|enable|disable|cancel)\b""",
            line,
        ):
            _add(needs, "actions", "write", "dispatches or changes a workflow run")

    if not allow_commands:
        return
    joined = "\n".join(
        line for line in lines if _active_line(line)
    )
    _scan_commands(joined, needs)


def _scan_commands(text, needs):
    """Add needs from shell commands in workflow `run:` blocks."""
    # Join backslash-continued shell lines first.
    logical = []
    buffer = ""
    for raw in text.splitlines():
        if raw.rstrip().endswith("\\"):
            buffer += raw.rstrip()[:-1] + " "
            continue
        logical.append(buffer + raw)
        buffer = ""
    if buffer:
        logical.append(buffer)
    for line in logical:
        if not _active_line(line):
            continue
        if GH_ISSUE_WRITE_RE.search(line):
            _add(needs, "issues", "write", "writes issues")
        elif GH_ISSUE_READ_RE.search(line):
            _add(needs, "issues", "read", "reads issues")
        if GH_LABEL_WRITE_RE.search(line):
            _add(needs, "issues", "write", "writes labels")
        elif GH_LABEL_READ_RE.search(line):
            _add(needs, "issues", "read", "reads labels")
        if GH_PR_WRITE_RE.search(line):
            _add(needs, "pull-requests", "write", "writes or comments on a pull request")
        elif GH_PR_READ_RE.search(line):
            _add(needs, "pull-requests", "read", "reads pull requests")
        if GH_RELEASE_WRITE_RE.search(line):
            _add(needs, "contents", "write", "writes a release")
        elif GH_RELEASE_READ_RE.search(line):
            _add(needs, "contents", "read", "reads a release")
        if GH_WORKFLOW_WRITE_RE.search(line):
            _add(needs, "actions", "write", "dispatches or changes a workflow run")
        elif GH_WORKFLOW_READ_RE.search(line):
            _add(needs, "actions", "read", "reads workflows")
        if GH_RUN_WRITE_RE.search(line):
            _add(needs, "actions", "write", "dispatches or changes a workflow run")
        elif GH_RUN_READ_RE.search(line):
            _add(needs, "actions", "read", "reads workflow runs")
        if PACKAGE_COMMAND_RE.search(line):
            _add(needs, "packages", "write", "uploads a package")
        if re.search(r"\bgit\s+push\b", line):
            if not re.search(r"(?i)(?:echo|printf|say|::error|::warning)", line):
                _add(needs, "contents", "write", "pushes a commit")
        # gh api and curl calls to the GitHub API.
        if re.search(r"\bgh\s+api\b", line) or "api.github.com" in line:
            method_write = bool(
                re.search(r"(?i)(?:-X|--method)\s+(?:POST|PATCH|PUT|DELETE)\b", line)
                or re.search(r"(?i)(?:api\.github\.com\s+\S*)\b(?:-f|-F|--field)\b", line)
                or re.search(r"(?i)(?:--request|-X)\s+(?:POST|PATCH|PUT|DELETE)\b", line)
            )
            if _path_match(ISSUE_PATH_RE, WEAK_ISSUE_PATH_RE, line):
                _add(needs, "issues", "write" if method_write else "read",
                     "writes issues" if method_write else "reads issues")
            if _path_match(PULL_PATH_RE, WEAK_PULL_PATH_RE, line):
                _add(needs, "pull-requests", "write" if method_write else "read",
                     "writes or comments on a pull request" if method_write else "reads pull requests")
            if _path_match(RELEASE_PATH_RE, WEAK_RELEASE_PATH_RE, line):
                _add(needs, "contents", "write" if method_write else "read",
                     "writes a release" if method_write else "reads a release")
            if _path_match(ACTIONS_PATH_RE, WEAK_ACTIONS_PATH_RE, line):
                _add(needs, "actions", "write" if method_write else "read",
                     "dispatches or changes a workflow run" if method_write else "reads workflow runs")
            if re.search(r"/actions/workflows/[^\s\"']*/(?:dispatches|enable|disable)\b", line):
                _add(needs, "actions", "write", "dispatches or changes a workflow run")


# --------------------------------------------------------------------------- #
# Local script tracing
# --------------------------------------------------------------------------- #


def _python_module_path(current_path, module, dots, root):
    base = os.path.dirname(current_path)
    for _ in range(max(0, dots - 1)):
        base = os.path.dirname(base)
    rel = module.replace(".", os.sep)
    candidates = []
    for folder in (base, root, os.path.join(root, "scripts")):
        candidates.append(os.path.join(folder, rel + ".py"))
        candidates.append(os.path.join(folder, rel, "__init__.py"))
    for candidate in candidates:
        candidate = os.path.normpath(candidate)
        if os.path.isfile(candidate) and _inside(root, candidate):
            return candidate
    return None


def _python_imports_ast(tree, current_path, root):
    """Return {local name: (module path, imported name or None)}."""
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module = _python_module_path(current_path, alias.name, 0, root)
                if not module:
                    continue
                if alias.asname:
                    imports[alias.asname] = (module, None)
                else:
                    root_name = alias.name.split(".")[0]
                    imports[root_name] = (module, None if "." not in alias.name else None)
        elif isinstance(node, ast.ImportFrom):
            module = _python_module_path(current_path, node.module or "", node.level or 0, root)
            if not module:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                imports[local] = (module, alias.name)
    return imports


def _python_top_functions(tree):
    functions = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[node.name] = node
    return functions


def _python_functions(tree):
    functions = dict(_python_top_functions(tree))
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.setdefault(child.name, child)
    return functions


def _python_attr_flag(test):
    """Return a CLI flag attribute name tested by a simple if, or None."""
    name = None
    for node in ast.walk(test):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in ("args", "options", "opts", "ns"):
                name = node.attr
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "getattr" and len(node.args) >= 2:
                arg = node.args[0]
                const = node.args[1]
                if (
                    isinstance(arg, ast.Name)
                    and arg.id in ("args", "options", "opts", "ns")
                    and isinstance(const, ast.Constant)
                    and isinstance(const.value, str)
                ):
                    name = const.value
    return name


def _python_if_decision(test, tokens, token_text):
    """Return True/False to prune a simple args branch, else None."""
    # if args.command == "run": ...
    if isinstance(test, ast.Compare) and len(test.comparators) == 1:
        left, right, op = test.left, test.comparators[0], test.ops[0]
        if isinstance(right, ast.Constant) and isinstance(right.value, str):
            left_is_command = False
            if isinstance(left, ast.Attribute) and left.attr in (
                "command", "cmd", "action", "task", "mode"
            ):
                left_is_command = True
            if isinstance(left, ast.Name) and left.id in ("command", "cmd", "action", "task"):
                left_is_command = True
            if left_is_command and isinstance(op, (ast.Eq, ast.NotEq)):
                match = right.value in tokens
                if isinstance(op, ast.NotEq):
                    match = not match
                return match
        flag = _python_attr_flag(left)
        if flag and isinstance(right, ast.Constant) and isinstance(right.value, bool):
            present = ("--" + flag.replace("_", "-")) in token_text or ("--" + flag) in token_text
            value = present if isinstance(op, ast.Eq) else (not present)
            return value if right.value else not value
    flag = _python_attr_flag(test)
    if flag:
        present = ("--" + flag.replace("_", "-")) in token_text or ("--" + flag) in token_text
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return not present
        return present
    return None


def _python_calls(node, tokens, token_text):
    """Return call targets in a function, pruning simple CLI flag branches."""
    targets = []

    class Visitor(ast.NodeVisitor):
        def visit_If(self, if_node):
            decision = _python_if_decision(if_node.test, tokens, token_text)
            if decision is True:
                for stmt in if_node.body:
                    self.visit(stmt)
                return
            if decision is False:
                for stmt in if_node.orelse:
                    self.visit(stmt)
                return
            self.generic_visit(if_node)

        def visit_Call(visitor_self, call):
            func = call.func
            if isinstance(func, ast.Name):
                targets.append((func.id, None))
            elif isinstance(func, ast.Attribute):
                if isinstance(func.value, ast.Name):
                    targets.append((func.value.id, func.attr))
                else:
                    targets.append((func.attr, None))
            visitor_self.generic_visit(call)

    Visitor().visit(node)
    return targets


def _python_entry(funcs, args):
    for word in args:
        if word.startswith("-"):
            continue
        clean = word.replace("-", "_")
        if clean in funcs:
            return clean
    for word in args:
        if not word.startswith("-"):
            continue
        clean = word.lstrip("-").replace("-", "_").split("=")[0]
        for candidate in (clean, "run_" + clean, clean + "_main", "run_" + clean + "_main"):
            if candidate in funcs:
                return candidate
    return None


def _python_needs(root, path, needs, cache=None, visited=None, entry=None, args=None, depth=0):
    """Trace one Python module, following local calls and local imports."""
    if depth > 6:
        return
    path = os.path.normpath(path)
    if visited is None:
        visited = set()
    key = (path, entry)
    if key in visited:
        return
    visited.add(key)
    text = _read_text(path)
    if text is None:
        return
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        _scan_api_text(text, needs, allow_commands=False)
        return
    funcs = _python_functions(tree)
    top_funcs = _python_top_functions(tree)
    imports = _python_imports_ast(tree, path, root)
    args = list(args or [])
    tokens = set()
    for word in args:
        if not word.startswith("-"):
            tokens.add(word)
    token_text = " ".join(args)
    if entry is None and "main" in top_funcs:
        entry = "main"
    if entry is None and args:
        entry = _python_entry(top_funcs, args)
    if entry is None:
        # No clear entry: scan module text and follow all local functions.
        _scan_api_text(text, needs, allow_commands=False)
        for func_name in funcs:
            _python_needs(
                root, path, needs, cache, visited, func_name, args, depth + 1
            )
    else:
        queue = [(path, entry)]
        traced = set()
        while queue:
            mod_path, func_name = queue.pop()
            marker = (mod_path, func_name)
            if marker in traced:
                continue
            traced.add(marker)
            if mod_path == path:
                node = funcs.get(func_name)
                mod_funcs = funcs
                mod_imports = imports
                mod_text = text
            else:
                sub_text = _read_text(mod_path)
                if sub_text is None:
                    continue
                try:
                    sub_tree = ast.parse(sub_text)
                except (SyntaxError, ValueError):
                    _scan_api_text(sub_text, needs, allow_commands=False)
                    continue
                mod_funcs = _python_functions(sub_tree)
                mod_imports = _python_imports_ast(sub_tree, mod_path, root)
                mod_text = sub_text
                node = mod_funcs.get(func_name)
            if node is None:
                continue
            segment = ast.get_source_segment(mod_text, node)
            if segment:
                _scan_api_text(segment, needs, allow_commands=False)
            for name, attr in _python_calls(node, tokens, token_text):
                if name in mod_funcs and attr is None:
                    queue.append((mod_path, name))
                elif name in mod_imports:
                    target_module, imported = mod_imports[name]
                    target_func = imported if imported is not None else attr
                    if target_func:
                        queue.append((target_module, target_func))
                elif attr and attr in mod_funcs:
                    queue.append((mod_path, attr))
    # Follow imports lazily loaded inside functions only when traced functions used them.
    # Imports referenced in traced function bodies are resolved above via calls.


def _js_resolve(base_dir, spec, root):
    path = os.path.normpath(os.path.join(base_dir, spec))
    candidates = [path]
    if not os.path.splitext(path)[1]:
        candidates.extend([path + ".mjs", path + ".js", path + ".cjs"])
    for candidate in candidates:
        if os.path.isfile(candidate) and _inside(root, candidate):
            return candidate
    return None


def _js_imports(text, current_path, root):
    """Return {local name: (module path, exported name)} for one JS file."""
    imports = {}
    base_dir = os.path.dirname(current_path)
    for match in JS_IMPORT_NAMES_RE.finditer(text):
        names, spec = match.group(1), match.group(2)
        module = _js_resolve(base_dir, spec, root)
        if not module:
            continue
        for piece in names.split(","):
            piece = piece.strip()
            if not piece:
                continue
            if " as " in piece:
                exported, local = [part.strip() for part in piece.split(" as ", 1)]
            else:
                exported = local = piece
            if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", local):
                imports[local] = (module, exported)
    for match in JS_DEFAULT_IMPORT_RE.finditer(text):
        local, spec = match.group(1), match.group(2)
        module = _js_resolve(base_dir, spec, root)
        if module:
            imports[local] = (module, "default")
    for match in JS_IMPORT_FROM_RE.finditer(text):
        spec = match.group(1)
        module = _js_resolve(base_dir, spec, root)
        if module:
            imports.setdefault(os.path.basename(spec), (module, "*"))
    return imports


def _brace_end(text, open_index):
    """Return the index after the matching closing brace, or len(text)."""
    depth = 0
    quote = None
    index = open_index
    length = len(text)
    while index < length:
        ch = text[index]
        if quote:
            if ch == "\\":
                index += 2
                continue
            if ch == quote:
                quote = None
            index += 1
            continue
        if ch in "\"'`":
            quote = ch
        elif ch == "/" and index + 1 < length and text[index + 1] == "/":
            end = text.find("\n", index)
            if end == -1:
                return length
            index = end
            continue
        elif ch == "/" and index + 1 < length and text[index + 1] == "*":
            end = text.find("*/", index + 2)
            if end == -1:
                return length
            index = end + 2
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return length


JS_FUNC_HEAD_RE = re.compile(
    r"""(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(|"""
    r"""(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\("""
)


def _paren_end(text, open_index):
    depth = 0
    quote = None
    index = open_index
    while index < len(text):
        ch = text[index]
        if quote:
            if ch == "\\":
                index += 2
                continue
            if ch == quote:
                quote = None
            index += 1
            continue
        if ch in "\"'`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _js_functions(text):
    """Return {name: body} for named functions in one JS file."""
    functions = {}
    for match in JS_FUNC_HEAD_RE.finditer(text):
        name = match.group(1) or match.group(2)
        open_index = text.find("(", match.start())
        if open_index == -1:
            continue
        close_index = _paren_end(text, open_index)
        if close_index is None:
            continue
        is_arrow = match.group(2) is not None
        brace = text.find("{", close_index)
        if brace == -1:
            continue
        between = text[close_index + 1:brace].strip()
        if is_arrow:
            if between != "=>":
                continue
        elif between not in ("", "=>"):
            continue
        end = _brace_end(text, brace)
        if name and name not in functions:
            functions[name] = text[match.start():end]
    return functions


def _js_task_entry(text, args):
    """Return the task function for `node file.mjs <task>`, or None."""
    if not args:
        return None
    words = [arg for arg in args if re.match(r"^[A-Za-z0-9_-]+$", arg)]
    if not words:
        return None
    match = JS_TASKS_RE.search(text)
    if match:
        brace = text.find("{", match.start())
        end = _brace_end(text, brace)
        block = text[brace + 1:end - 1]
        mapping = {}
        for item in re.finditer(r"([A-Za-z0-9_-]+)\s*:\s*([A-Za-z_$][A-Za-z0-9_$]*)", block):
            mapping[item.group(1)] = item.group(2)
        for word in reversed(words):
            if word in mapping:
                return mapping[word]
            for key, value in mapping.items():
                if key in word or word.lower() == value.lower().replace("run", ""):
                    return value
    functions = _js_functions(text)
    for word in reversed(words):
        for name in functions:
            if word.lower() == name.lower() or name.lower().endswith(word.lower()):
                return name
    return None


def _js_needs(root, path, needs, cache, visited=None, entry=None, depth=0):
    """Trace one JS module, starting from entry function when given."""
    if depth > 6:
        return
    path = os.path.normpath(path)
    if visited is None:
        visited = set()
    key = (path, entry or None)
    if key in visited:
        return
    visited.add(key)
    text = _read_text(path)
    if text is None:
        return
    functions = _js_functions(text)
    imports = _js_imports(text, path, root)
    if entry and entry in functions:
        start = [entry]
    elif entry and entry in imports:
        module, exported = imports[entry]
        _js_needs(root, module, needs, cache, visited, exported if exported not in ("default", "*") else None, depth + 1)
        return
    else:
        start = []
    if start:
        reached = set()
        queue = list(start)
        while queue:
            name = queue.pop()
            if name in reached:
                continue
            reached.add(name)
            body = functions.get(name)
            if body is None:
                continue
            _scan_api_text(body, needs, allow_commands=False)
            called = set(re.findall(r"\b([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", body))
            called.update(re.findall(r"\.\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", body))
            for target in called:
                if target in functions and target not in reached:
                    queue.append(target)
                if target in imports:
                    module, exported = imports[target]
                    if exported in ("default", "*"):
                        _js_needs(root, module, needs, cache, visited, None, depth + 1)
                    else:
                        _js_needs(root, module, needs, cache, visited, exported, depth + 1)
        # Top-level code outside functions can also make API calls.
        stripped = text
        for body in functions.values():
            stripped = stripped.replace(body, "")
        _scan_api_text(stripped, needs, allow_commands=False)
        return
    _scan_api_text(text, needs, allow_commands=False)
    for module, _exported in imports.values():
        _js_needs(root, module, needs, cache, visited, None, depth + 1)


COMPILE_OR_TEST_LINE_RE = re.compile(
    r"""(?i)(?:-m\s+(?:py_compile|unittest|pytest)\b|\bpy_compile\b|\bcompileall\b|"""
    r"""\bpytest\b|\bunittest\b|\bbash\s+-n\b|\bsh\s+-n\b|node\s+--test\b)"""
)


def _script_paths_in_run(root, run_text):
    """Return existing local .py/.mjs/.js files named by a run command."""
    found = []
    for raw_line in str(run_text).splitlines():
        if COMPILE_OR_TEST_LINE_RE.search(raw_line):
            continue
        for match in LOCAL_PATH_RE.finditer(raw_line):
            token = match.group(1)
            if token.startswith(("./", "../", "/")) or "://" in token:
                continue
            if token.endswith(".sh"):
                continue
            path = os.path.normpath(os.path.join(root, token))
            if not _inside(root, path) or not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if rel.startswith("tests/") or "/tests/" in rel or rel.startswith("hooks/"):
                continue
            if os.path.basename(rel).startswith("test_"):
                continue
            if path not in found:
                found.append(path)
    return found


def _command_args(run_text, token):
    """Return arguments after a script token in a simple command."""
    for match in LOCAL_PATH_RE.finditer(run_text):
        if match.group(1) != token:
            continue
        tail = run_text[match.end():]
        first = tail.splitlines()[0] if tail else ""
        return re.findall(r"[A-Za-z0-9_.-]+", first)[:4]
    return []


def _step_needs(root, step, needs, cache):
    run = check_workflows.run_text(step)
    if run:
        _scan_api_text(run, needs, allow_commands=True)
        for path in _script_paths_in_run(root, run):
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            args = []
            for match in LOCAL_PATH_RE.finditer(run):
                if os.path.normpath(os.path.join(root, match.group(1))) == path:
                    joined = run[match.end():].replace("\\\n", " ")
                    joined_lines = joined.splitlines()
                    tail = joined_lines[0] if joined_lines else ""
                    args = re.findall(r"[A-Za-z0-9_.-]+", tail)[:12]
                    break
            entry = None
            if path.endswith((".js", ".mjs", ".jsx", ".cjs")):
                entry = _js_task_entry(_read_text(path) or "", args)
            elif path.endswith(".py"):
                text = _read_text(path) or ""
                try:
                    tree = ast.parse(text)
                    top_funcs = _python_top_functions(tree)
                    entry = _python_entry(top_funcs, args)
                    if entry is None and "main" in top_funcs:
                        entry = "main"
                except (SyntaxError, ValueError):
                    entry = None
            cache_key = (path, entry, tuple(arg for arg in args if arg.startswith("-")))
            if cache_key in cache:
                temp = cache[cache_key]
            else:
                temp = {}
                if path.endswith(".py"):
                    _python_needs(root, path, temp, None, None, entry, args)
                else:
                    _js_needs(root, path, temp, {}, None, entry)
                cache[cache_key] = temp
            for scope, access in temp.items():
                if scope == "_reasons":
                    for key, reasons in access.items():
                        for reason in reasons:
                            _add(needs, key, temp[key], reason)
                else:
                    _add(needs, scope, access)
    uses = str(step.get("uses") or "").strip()
    if uses:
        lower = uses.lower()
        if CHECKOUT_RE.match(uses):
            _add(needs, "contents", "read", "reads the repository")
        if RELEASE_ACTION_RE.match(uses):
            _add(needs, "contents", "write", "writes a release")
        if PACKAGE_ACTION_RE.match(uses):
            if not lower.startswith("docker/build-push-action@"):
                _add(needs, "packages", "write", "uploads a package")
            else:
                with_data = step.get("with") if isinstance(step.get("with"), dict) else {}
                push = str(with_data.get("push", "")).strip().lower() in ("true", "1", "yes")
                tags = str(with_data.get("tags", ""))
                if push and ("ghcr.io" in tags.lower() or "docker.pkg.github.com" in tags.lower()):
                    _add(needs, "packages", "write", "uploads a package")
        if ISSUES_ACTION_RE.match(uses):
            _add(needs, "issues", "write", "changes issues or pull requests")
        if PR_ACTION_RE.match(uses):
            _add(needs, "pull-requests", "write", "creates or changes a pull request")
        if GITHUB_SCRIPT_RE.match(uses):
            with_data = step.get("with") if isinstance(step.get("with"), dict) else {}
            script = with_data.get("script")
            if isinstance(script, str) and script.strip():
                _scan_api_text(script, needs, allow_commands=False)


def _job_needs(root, job, cache):
    needs = {}
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    for step in steps:
        if isinstance(step, dict):
            _step_needs(root, step, needs, cache)
    return needs


# --------------------------------------------------------------------------- #
# Job comparison
# --------------------------------------------------------------------------- #


def _write_all_findings(rel, line, job_name, repo_name):
    if job_name:
        message = (
            "job `%s` grants `write-all`; grant only the scopes its steps use "
            "under the job `permissions:` block" % job_name
        )
    else:
        message = (
            "workflow grants `write-all`; replace it with the scopes each job uses "
            "under job `permissions:` blocks"
        )
    return finding_tuple(rel, line, message, repo_name)


def _scope_label(scope):
    return "`%s`" % scope


def _missing_scope_message(job_name, scope, access, reasons):
    ordered = sorted(reasons or [])
    if access == "write":
        write_reasons = [item for item in ordered if not item.startswith("reads")]
        reason = (write_reasons or ordered)[0] if ordered else "needs " + scope
    else:
        reason = ordered[0] if ordered else (
            "reads issues" if scope == "issues" and access == "read" else "needs " + scope
        )
    if scope == "issues" and access == "read":
        return (
            "job `%s` reads issues but its token has no `issues` grant; add "
            "`issues: read` under the job `permissions:` block"
            % job_name
        )
    return (
        "job `%s` %s but its token has no `%s: %s` grant; add `%s: %s` "
        "under the job `permissions:` block"
        % (job_name, reason, scope, access, scope, access)
    )


def _check_job(rel, doc, data, job_name, job, top, findings, root, cache, repo_name):
    job_line = doc.line(("jobs", job_name), 1)
    steps = job.get("steps")
    if not isinstance(steps, list) or not steps:
        return
    own = parse_permissions(job.get("permissions")) if "permissions" in job else None
    own_line = doc.line(("jobs", job_name, "permissions"), job_line)
    top_line = doc.line(("permissions",), 1)
    if own == "write-all":
        findings.append(_write_all_findings(rel, own_line, job_name, repo_name))
        return
    full_top = parse_permissions(data.get("permissions")) if "permissions" in data else None
    if full_top == "write-all" and own is None:
        # One workflow-level write-all fault covers every job that inherits it.
        return
    effective, source = _effective(full_top, job)
    if effective == "write-all":
        return
    needs = _job_needs(root, job, cache)
    if own is None and isinstance(full_top, dict) and full_top:
        # self-check-template.yml is a shared canonical copy. Its render job
        # only reads files and inherits contents: read; adding a per-job block
        # in one repo alone would drift the other copies (P57).
        covered_read_only = bool(needs) and all(
            scope == "_reasons" or (access == "read" and _grants(effective, scope, access))
            for scope, access in needs.items()
        )
        shared_template = (
            rel == ".github/workflows/self-check-template.yml"
            and repo_name == "KingVacua/pre-push-audit"
            and covered_read_only
        )
        if not shared_template:
            used = sorted(
                "%s: %s" % (scope, access)
                for scope, access in needs.items()
                if scope != "_reasons"
            )
            needs_text = (
                "it needs %s" % ", ".join("`%s`" % item for item in used)
                if used
                else "it needs no token scope"
            )
            findings.append(
                finding_tuple(
                    rel,
                    job_line,
                    "job `%s` has no `permissions:` block while the workflow sets a "
                    "top-level list (%s); add an explicit job `permissions:` block "
                    "so unlisted scopes are not silently `none`" % (job_name, needs_text),
                    repo_name,
                )
            )
    reasons = needs.get("_reasons", {})
    # Missing scopes.
    for scope in sorted(needs):
        if scope == "_reasons":
            continue
        access = needs[scope]
        if not _grants(effective, scope, access):
            if scope == "issues" and access == "read":
                findings.append(
                    finding_tuple(
                        rel,
                        own_line if source == "job" else job_line,
                        _missing_scope_message(job_name, scope, access, reasons.get(scope)),
                        repo_name,
                    )
                )
            elif access == "write":
                findings.append(
                    finding_tuple(
                        rel,
                        own_line if source == "job" else job_line,
                        _missing_scope_message(job_name, scope, access, reasons.get(scope)),
                        repo_name,
                    )
                )
            # Reads other than issues are intentionally not required: checkout,
            # tests and builds read files without a special token scope.
    # Excess grants are judged only on an explicit job block.
    if source == "job" and isinstance(effective, dict):
        for scope in MODELED_SCOPES:
            granted = effective.get(scope)
            if granted not in ("read", "write"):
                continue
            used = needs.get(scope)
            if granted == "write" and used != "write":
                only = " only reads `%s`" % scope if used == "read" else " does not use `%s`" % scope
                findings.append(
                    finding_tuple(
                        rel,
                        own_line,
                        "job `%s` grants `%s: write` but its steps%s; remove the "
                        "extra write scope" % (job_name, scope, only),
                        repo_name,
                    )
                )
            elif granted == "read" and used not in ("read", "write"):
                findings.append(
                    finding_tuple(
                        rel,
                        own_line,
                        "job `%s` grants `%s: read` but its steps do not use `%s`; "
                        "remove the extra scope" % (job_name, scope, scope),
                        repo_name,
                    )
                )


def _check_workflow(root, path, rel, cache, repo_name):
    text = check_workflows.read_workflow_file(path)
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception:
        # Malformed YAML is left to P43.
        return []
    data = doc.data if isinstance(doc.data, dict) else {}
    jobs = data.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        return []
    findings = []
    top = parse_permissions(data.get("permissions")) if "permissions" in data else None
    if top == "write-all":
        findings.append(
            _write_all_findings(rel, doc.line(("permissions",), 1), None, repo_name)
        )
    # A workflow with no permissions anywhere and no API step is not reported,
    # because no job comparison can fail with an empty need set.
    for job_name, job in jobs.items():
        if not isinstance(job, dict) or "uses" in job:
            continue
        try:
            _check_job(rel, doc, data, job_name, job, top, findings, root, cache, repo_name)
        except Exception as error:  # noqa: BLE001 - one unreadable job is a finding
            findings.append(
                finding_tuple(
                    rel,
                    doc.line(("jobs", job_name), 1),
                    "job `%s` permissions cannot be checked (%s: %s)"
                    % (job_name, type(error).__name__, check_workflows.short_text(error, 120)),
                    repo_name,
                )
            )
    return findings


def check_findings(root, repo_name=""):
    """Return every P73 finding in one checkout as tuples for check_all.py."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    findings = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(rel, 1, "%s Job permissions cannot be checked" % problem, repo_name)
        )
    cache = {}
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        try:
            findings.extend(_check_workflow(root, path, rel, cache, repo_name))
        except check_workflows.WorkflowReadError as error:
            findings.append(
                finding_tuple(
                    rel, 1, "workflow %s Job permissions cannot be checked" % error, repo_name
                )
            )
        except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Job permissions cannot be checked"
                    % check_workflows.short_text(error),
                    repo_name,
                )
            )
    unique, seen = [], set()
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def check(root, repo_name=""):
    """Return finding lines in the checker output format."""
    return [
        "%s:%d: %s %s" % (label, int(line), rule, message)
        for label, line, rule, message in check_findings(root, repo_name)
        if rule == RULE
    ]


def contract_repos(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    return sorted(str(name) for name in repos)


def find_clone(clones, repo_name):
    if not os.path.isdir(clones):
        return None
    short = repo_name.split("/", 1)[-1]
    direct = os.path.join(clones, short)
    if os.path.isdir(direct):
        return direct
    flat = repo_name.replace("/", "-")
    for entry in sorted(os.listdir(clones)):
        candidate = os.path.join(clones, entry)
        if not os.path.isdir(candidate):
            continue
        if entry == flat or entry == repo_name:
            return candidate
    return None


def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Compare job tokens with the scopes their steps need (P73, K-88)."
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--clones",
        default=None,
        help="also check every repo in the contract that has a checkout in this folder",
    )
    parser.add_argument(
        "--contract",
        default=None,
        help="path to contract.json (default <root>/contract/contract.json)",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.short_text(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        findings = check_findings(root, repo_name)
        if args.clones:
            contract = args.contract or os.path.join(root, CONTRACT)
            clones = os.path.abspath(args.clones)
            root_real = os.path.realpath(root)
            for listed in contract_repos(contract):
                if listed == repo_name:
                    continue
                clone = find_clone(clones, listed)
                if clone is None or os.path.realpath(clone) == root_real:
                    continue
                findings.extend(check_findings(clone, listed))
        findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        findings = [
            (
                "checker",
                1,
                RULE,
                "the check itself failed (%s: %s). A run that fails is not a clean run. "
                "Read the log and fix scripts/check_job_permissions.py."
                % (type(error).__name__, check_workflows.short_text(error)),
            )
        ]
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
