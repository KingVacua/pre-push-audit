#!/usr/bin/env python3
"""Run the canonical workflow checker on one open pull request before merge.

For one repository and pull request number, this script fetches the pull
request's changed files with the GitHub API, applies them to a scratch copy of
a fresh clone of the repository's main branch, and runs the canonical checker
from this repository the same way `.github/workflows/check-workflows.yml`
does. It compares the scratch findings with the fresh main findings and prints
only the findings the pull request would add, one plain line each with file and
line. It exits 1 when the pull request would add a finding, 0 when clean, and 2
when the PR or an API call cannot be read; an error is never printed as clean.

With `--all-repos` it scans every open pull request in every repository in
`contract/contract.json`. The pull request files come from the files API patch
and are applied to a fresh clone of main. A patch conflict is recorded as an
owner-issue finding with the PR link, not treated as clean. Only paths the
canonical checker reads (workflows, config,
shared files, scripts, tests and hooks) are applied when a pull request touches
workflow or config files; a pull request with no workflow or config change is
reported as no workflow or config change and adds no finding. Schedule clashes
are checked directly with `schedule_map.scan_local_repo`, the shared cron
expansion and clash code that rule P60 uses.

The all-repositories mode keeps one issue in this repository, titled
`Open pull request preflight findings`, updated in place. Each open pull request
that would add a canonical finding appears with its PR link, the finding and
the UTC day it was last seen. A merged or closed pull request drops out on the
next run. If a repository cannot be read, the script says so plainly, keeps the
previous rows for that repository, and does not mark it clean. A closed issue is
reopened in place; no new issue is opened for a repeat run. The script never
pushes, never comments on another repository, never merges and never edits
another repository. Its workflow uses `issues: write` only for this ledger.

Usage:
    python3 scripts/pr_preflight.py <owner/repo> <pr-number>
    python3 scripts/pr_preflight.py --all-repos --contract contract/contract.json \
        --issue-repo KingVacua/pre-push-audit

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
CANONICAL_ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import ecosystem_report  # noqa: E402
import open_repeat_issues  # noqa: E402
import report_safety as safety  # noqa: E402
import schedule_map  # noqa: E402

DEFAULT_CONTRACT = os.path.join(CANONICAL_ROOT, "contract", "contract.json")
DEFAULT_ISSUE_REPO = "KingVacua/pre-push-audit"
ISSUE_TITLE = "Open pull request preflight findings"
MARKER = "<!-- pr-preflight -->"
STATE_RE = re.compile(r"<!-- pr-preflight-state: (\{.*?\}) -->", re.S)
FINDING_RE = re.compile(
    r"^(?P<label>.+?):(?P<line>\d+): (?P<rule>P[0-9]+(?:-P[0-9]+)?) (?P<message>.*)$"
)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
CHECK_TIMEOUT = 600
MAX_FILE_BYTES = 1024 * 1024

# Paths the canonical checker reads. A PR that touches none of these is a
# no-workflow-change PR. When a PR touches one, all code/config patches are
# applied so a new script used by a new workflow is present in the scratch copy.
RELEVANT_EXACT = {
    "ci-audit.yml",
    ".pre-push-audit.conf.example",
    ".github/dependabot.yml",
    ".github/dependabot.yaml",
    "ecosystem/registry.json",
    "roles.json",
    "ops/hosted-gate/checks/faults.py",
    "hooks/pre-push-audit.sh",
    "install.sh",
    "scripts/check_workflows.py",
    ".github/self-check/check_template.py",
    "scripts/self_check.py",
    "scripts/heal_missed_schedules.py",
}
APPLY_PREFIXES = (
    ".github/",
    "config/",
    "contract/",
    "scripts/",
    "tests/",
    "hooks/",
    "ecosystem/",
    "ops/",
    "roles.json",
    "install.sh",
    "ci-audit.yml",
)


class PreflightError(RuntimeError):
    """Base error for one PR or scan. Never printed as clean."""


class PreflightApiError(PreflightError):
    """The GitHub API could not be read or written."""


class PreflightConflictError(PreflightError):
    """The PR change does not apply cleanly to current main."""


class PreflightCheckError(PreflightError):
    """The canonical checker could not run or crashed."""


class Client(open_repeat_issues.Client):
    """GitHub API client with PATCH for the one ledger issue."""

    def patch(self, path, payload):
        """Update one issue and return the API response."""
        return self.request("PATCH", path, payload=payload)


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def reason(error, limit=300):
    """Return one short plain line for an API or checker error."""
    return safety.one_line(error, limit)


def format_utc(moment):
    """Return the UTC day used for the last-seen column."""
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%d")


def normalize_rel(path):
    """Return a safe repository-relative path or raise PreflightError."""
    text = str(path or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    if not text or text.startswith("/") or "\x00" in text:
        raise PreflightError("unsafe pull request path `%s`" % path)
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise PreflightError("unsafe pull request path `%s`" % path)
    return text


def is_relevant_path(path):
    """True when the canonical checker reads this workflow or config path."""
    text = str(path or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    if not text:
        return False
    if text.startswith(".github/workflows/") and text.endswith((".yml", ".yaml")):
        return True
    if text in RELEVANT_EXACT:
        return True
    if text.startswith(".github/workflow-") and text.endswith(".txt"):
        return True
    if text.startswith("config/") or text.startswith("contract/"):
        return True
    return False


def should_apply_path(path):
    """True when this changed path belongs in the checker scratch copy."""
    text = str(path or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    if is_relevant_path(text):
        return True
    return any(text == prefix or text.startswith(prefix) for prefix in APPLY_PREFIXES)


def load_contract_repos(path):
    """Read the sorted repository list from the contract."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise PreflightError("%s has no repos object" % path)
    names = sorted(str(name) for name in repos)
    bad = [name for name in names if not REPO_RE.match(name)]
    if bad:
        raise PreflightError("%s has a bad repository name: %s" % (path, ", ".join(bad)))
    return names


# --------------------------------------------------------------------------- #
# GitHub API reads
# --------------------------------------------------------------------------- #


def get_pr(client, repo, number):
    """Fetch one pull request."""
    path = "/repos/%s/pulls/%d" % (repo, int(number))
    try:
        data = client.get(path)
    except Exception as error:  # noqa: BLE001 - one unreadable PR is plain
        raise PreflightApiError(reason(error)) from error
    if not isinstance(data, dict):
        raise PreflightApiError("the pull request response for %s#%s is not an object" % (repo, number))
    return data


def list_open_pulls(client, repo):
    """Fetch every open pull request for one repository."""
    pulls = []
    for page in range(1, 11):
        path = "/repos/%s/pulls?%s" % (
            repo,
            query({"page": page, "per_page": 100, "state": "open"}),
        )
        try:
            data = client.get(path)
        except Exception as error:  # noqa: BLE001
            raise PreflightApiError(reason(error)) from error
        if not isinstance(data, list):
            raise PreflightApiError("the open pull requests response for %s is not a list" % repo)
        for item in data:
            if not isinstance(item, dict):
                continue
            if str(item.get("state") or "open").lower() != "open":
                continue
            numbers = item.get("number")
            if not isinstance(numbers, int) or numbers <= 0:
                continue
            pulls.append(item)
        if len(data) < 100:
            break
    return pulls


def list_pr_files(client, repo, number):
    """Fetch every changed file of one pull request."""
    files = []
    for page in range(1, 11):
        path = "/repos/%s/pulls/%d/files?%s" % (
            repo,
            int(number),
            query({"page": page, "per_page": 100}),
        )
        try:
            data = client.get(path)
        except Exception as error:  # noqa: BLE001
            raise PreflightApiError(reason(error)) from error
        if not isinstance(data, list):
            raise PreflightApiError("the pull request files response for %s#%s is not a list" % (repo, number))
        for item in data:
            if isinstance(item, dict) and item.get("filename"):
                files.append(item)
        if len(data) < 100:
            break
    return files


# --------------------------------------------------------------------------- #
# Clone and patch
# --------------------------------------------------------------------------- #


def clone_repository(repo, target, token="", clone_root=None):
    """Make a fresh clone of main in target."""
    if clone_root:
        short = repo.replace("/", "__")
        candidates = [
            os.path.join(clone_root, short),
            os.path.join(clone_root, repo.split("/", 1)[-1]),
            os.path.join(clone_root, repo),
        ]
        source = next((path for path in candidates if os.path.isdir(path)), None)
        if source is None:
            raise PreflightError("no fixture clone for %s in %s" % (repo, clone_root))
        url = source
    else:
        url = "https://github.com/%s.git" % repo
    env = dict(os.environ)
    if token and not clone_root:
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = "AUTHORIZATION: basic " + _basic_auth(token)
    try:
        result = subprocess.run(
            ["git", "clone", "--depth", "1", "--quiet", url, target],
            capture_output=True,
            text=True,
            timeout=300,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PreflightError("could not clone %s: %s" % (repo, reason(error))) from error
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise PreflightError(
            "could not clone %s: %s" % (repo, detail[-1] if detail else "exit %d" % result.returncode)
        )


def _basic_auth(token):
    import base64

    return base64.b64encode(("x-access-token:%s" % token).encode("utf-8")).decode("ascii")


def build_patch(item):
    """Build one git apply patch from a GitHub files API entry."""
    filename = normalize_rel(item.get("filename"))
    status = str(item.get("status") or "modified")
    patch = item.get("patch")
    if not isinstance(patch, str) or not patch.strip():
        if status == "added" and not item.get("changes"):
            return "diff --git a/%s b/%s\nnew file mode 100644\n" % (filename, filename), filename, "empty"
        raise PreflightError(
            "changed file `%s` has no GitHub patch, so it cannot be applied safely" % filename
        )
    if "diff --git " not in patch:
        lines = ["diff --git a/%s b/%s" % (filename, filename)]
    else:
        lines = []
    if status == "added":
        lines.extend(["new file mode 100644", "--- /dev/null", "+++ b/%s" % filename])
    elif status == "removed":
        lines.extend(["deleted file mode 100644", "--- a/%s" % filename, "+++ /dev/null"])
    elif status == "renamed":
        old = normalize_rel(item.get("previous_filename") or filename)
        lines = [
            "diff --git a/%s b/%s" % (old, filename),
            "rename from %s" % old,
            "rename to %s" % filename,
            "--- a/%s" % old,
            "+++ b/%s" % filename,
        ]
    else:
        lines.extend(["--- a/%s" % filename, "+++ b/%s" % filename])
    lines.append(patch.rstrip("\n") + "\n")
    return "\n".join(lines), filename, "patch"


def file_blob_sha(path):
    """Return the git blob SHA of a file on disk."""
    with open(path, "rb") as handle:
        data = handle.read()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def apply_pr_changes(scratch, files, repo="", number=0):
    """Apply changed files to scratch. Return the applied paths."""
    applied = []
    for item in files:
        filename = normalize_rel(item.get("filename"))
        if not should_apply_path(filename):
            continue
        target = os.path.join(scratch, *filename.split("/"))
        status = str(item.get("status") or "modified")
        head_sha = str(item.get("sha") or "").strip().lower()
        if status in ("added", "modified") and head_sha and os.path.isfile(target):
            if file_blob_sha(target) == head_sha:
                continue
        if status == "removed" and not os.path.exists(target):
            continue
        patch_text, filename, mode = build_patch(item)
        if mode == "empty":
            target = os.path.join(scratch, *filename.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8"):
                pass
            applied.append(filename)
            continue
        try:
            result = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", "-"],
                input=patch_text,
                cwd=scratch,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PreflightError("could not apply %s: %s" % (filename, reason(error))) from error
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            raise PreflightConflictError(
                "%s#%s changed file `%s` does not apply cleanly to current main: %s"
                % (repo, number, filename, detail[-1] if detail else "git apply exit %d" % result.returncode)
            )
        applied.append(filename)
    try:
        subprocess.run(
            ["git", "add", "-A"],
            cwd=scratch,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    return applied


# --------------------------------------------------------------------------- #
# Canonical checker
# --------------------------------------------------------------------------- #


def canonical_commands(root, repo):
    """Return the same per-repository checks the nightly workflow checker runs."""
    setup = os.path.join(CANONICAL_ROOT, "scripts")
    commands = [
        (
            "P1-P20",
            "check_all.py",
            [
                os.path.join(setup, "check_all.py"),
                root,
                "--repo-name",
                repo,
                "--skip-p25",
                "--skip-p26",
            ],
        ),
        (
            "P10",
            "check_hook_drift.py",
            [
                os.path.join(setup, "check_hook_drift.py"),
                root,
                "--repo-name",
                repo,
                "--canonical",
                os.path.join(CANONICAL_ROOT, "hooks", "pre-push-audit.sh"),
            ],
        ),
    ]
    if repo == "KingVacua/StepOne":
        commands.append(
            (
                "P21",
                "check_checker_drift.py",
                [
                    os.path.join(setup, "check_checker_drift.py"),
                    root,
                    "--repo-name",
                    repo,
                    "--canonical",
                    os.path.join(setup, "check_workflows.py"),
                    "--required",
                ],
            )
        )
    commands.extend(
        [
            (
                "P22",
                "check_self_check_drift.py",
                [
                    os.path.join(setup, "check_self_check_drift.py"),
                    root,
                    "--repo-name",
                    repo,
                    "--canonical",
                    os.path.join(setup, "self_check.py"),
                    "--contract",
                    os.path.join(CANONICAL_ROOT, "contract", "contract.json"),
                ],
            ),
            (
                "P57",
                "check_shared_drift.py",
                [
                    os.path.join(setup, "check_shared_drift.py"),
                    root,
                    "--repo-name",
                    repo,
                    "--table",
                    os.path.join(CANONICAL_ROOT, "config", "shared-files.json"),
                    "--canonical-dir",
                    CANONICAL_ROOT,
                    "--contract",
                    os.path.join(CANONICAL_ROOT, "contract", "contract.json"),
                ],
            ),
            (
                "P23",
                "check_ci_audit_drift.py",
                [os.path.join(setup, "check_ci_audit_drift.py"), root, "--repo-name", repo],
            ),
            (
                "P24",
                "check_action_pin_agreement.py",
                [
                    os.path.join(setup, "check_action_pin_agreement.py"),
                    root,
                    "--repo-name",
                    repo,
                ],
            ),
        ]
    )
    if repo == "KingVacua/pre-push-audit":
        commands.append(
            (
                "P25",
                "check_workflow_state.py",
                [
                    os.path.join(setup, "check_workflow_state.py"),
                    root,
                    "--repo-name",
                    repo,
                ],
            )
        )
    return commands


def run_canonical(root, repo):
    """Run the canonical checker on root. Return [(label, line, rule, message)]."""
    findings = []
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for rules, script, args in canonical_commands(root, repo):
        try:
            result = subprocess.run(
                [sys.executable] + args,
                cwd=CANONICAL_ROOT,
                capture_output=True,
                text=True,
                timeout=CHECK_TIMEOUT,
                env=env,
            )
        except subprocess.TimeoutExpired as error:
            raise PreflightCheckError(
                "checker %s timed out after %d seconds on %s" % (script, CHECK_TIMEOUT, repo)
            ) from error
        except OSError as error:
            raise PreflightCheckError(
                "checker %s could not start on %s: %s" % (script, repo, reason(error))
            ) from error
        parsed = []
        for line in (result.stdout or "").splitlines():
            match = FINDING_RE.match(line.strip())
            if not match:
                continue
            parsed.append(
                (
                    match.group("label"),
                    int(match.group("line")),
                    match.group("rule"),
                    match.group("message").strip(),
                )
            )
        for item in parsed:
            message = item[3]
            if "the check itself failed" in message or "the check did not run" in message:
                raise PreflightCheckError(
                    "%s: %s" % (repo, " ".join(item))
                )
        if result.returncode != 0 and not parsed:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            text = detail[-1] if detail else "exit %d" % result.returncode
            raise PreflightCheckError(
                "checker %s did not run on %s (exit %d): %s"
                % (script, repo, result.returncode, text)
            )
        findings.extend(parsed)
    unique = []
    seen = set()
    for item in findings:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def format_finding(item):
    """Format one canonical finding as one plain line."""
    return "%s:%d: %s %s" % item


def new_findings(baseline, scratch):
    """Return findings in scratch that were not already on fresh main."""
    base_keys = {(label, rule, message) for label, _line, rule, message in baseline}
    out = []
    for item in scratch:
        if (item[0], item[2], item[3]) in base_keys:
            continue
        out.append(item)
    return out


def schedule_key(clash):
    """Return the stable identity of one schedule clash."""
    return (
        clash["minute"],
        clash["file_a"],
        clash["file_b"],
        tuple(clash["crons_a"]),
        tuple(clash["crons_b"]),
    )


def new_schedule_findings(before, after, repo, number):
    """Return plain P60 lines for schedule problems this PR adds or moves.

    Both scans come from `schedule_map.scan_local_repo()`, the shared cron
    expansion and clash code used by rule P60. A clash already on fresh main
    is not new; a PR that removes a clash adds no line; a PR that touches no
    cron adds no line.
    """
    prefix = "%s#%s: P60 " % (repo, number)
    base_errors = {
        (error.get("file"), error.get("message"))
        for error in before.get("parse_errors") or []
    }
    base_clashes = {
        schedule_key(clash) for clash in before.get("clashes") or []
    }
    lines = []
    for error in after.get("parse_errors") or []:
        key = (error.get("file"), error.get("message"))
        if key in base_errors:
            continue
        lines.append(
            "%s%s cannot parse workflow schedule: %s"
            % (prefix, error.get("file"), error.get("message"))
        )
    for clash in after.get("clashes") or []:
        if schedule_key(clash) in base_clashes:
            continue
        crons_a = "; ".join(clash["crons_a"]) or "(none)"
        crons_b = "; ".join(clash["crons_b"]) or "(none)"
        lines.append(
            "%s%s (cron: %s) and %s (cron: %s) clash at %s UTC"
            % (
                prefix,
                clash["file_a"],
                crons_a,
                clash["file_b"],
                crons_b,
                clash["minute"],
            )
        )
    unique = []
    seen = set()
    for line in lines:
        if line in seen:
            continue
        seen.add(line)
        unique.append(line)
    return unique


# --------------------------------------------------------------------------- #
# Preflight one PR and scan
# --------------------------------------------------------------------------- #


def preflight_pr(read_client, repo, pr, workspace, token="", clone_root=None, cache=None):
    """Check one PR against fresh main. Return a result dict."""
    number = pr.get("number")
    files = list_pr_files(read_client, repo, number)
    relevant = [item for item in files if is_relevant_path(item.get("filename"))]
    if not relevant:
        return {
            "repo": repo,
            "number": number,
            "title": str(pr.get("title") or ""),
            "url": str(pr.get("html_url") or "https://github.com/%s/pull/%s" % (repo, number)),
            "no_change": True,
            "applied": [],
            "findings": [],
        }
    if cache is not None and repo in cache:
        entry = cache[repo]
    else:
        base = os.path.join(workspace, "base", repo.replace("/", "__"))
        os.makedirs(os.path.dirname(base), exist_ok=True)
        clone_repository(repo, base, token=token, clone_root=clone_root)
        baseline = run_canonical(base, repo)
        schedule_baseline = schedule_map.scan_local_repo(base, repo)
        entry = {
            "root": base,
            "baseline": baseline,
            "schedule_baseline": schedule_baseline,
        }
        if cache is not None:
            cache[repo] = entry
    scratch = tempfile.mkdtemp(prefix="pr-%s-" % number, dir=workspace)
    try:
        shutil.rmtree(scratch)
        shutil.copytree(entry["root"], scratch, symlinks=True)
        applied = apply_pr_changes(scratch, files, repo=repo, number=number)
        scratch_findings = run_canonical(scratch, repo)
        schedule_scratch = schedule_map.scan_local_repo(scratch, repo)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    canonical_new = [
        item
        for item in new_findings(entry["baseline"], scratch_findings)
        if item[2] != schedule_map.RULE
    ]
    findings = [format_finding(item) for item in canonical_new]
    findings.extend(
        new_schedule_findings(
            entry["schedule_baseline"], schedule_scratch, repo, number
        )
    )
    return {
        "repo": repo,
        "number": number,
        "title": str(pr.get("title") or ""),
        "url": str(pr.get("html_url") or "https://github.com/%s/pull/%s" % (repo, number)),
        "no_change": False,
        "applied": applied,
        "findings": findings,
    }


def previous_state(existing):
    """Read prior rows from the one issue body."""
    if not existing:
        return []
    body = str(existing.get("body") or "")
    match = STATE_RE.search(body)
    if not match:
        return []
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return []
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        findings = row.get("findings")
        if not isinstance(findings, list) or not findings:
            continue
        clean.append(
            {
                "repo": str(row.get("repo") or ""),
                "number": int(row.get("number") or 0),
                "title": str(row.get("title") or ""),
                "url": str(row.get("url") or ""),
                "last_seen": str(row.get("last_seen") or ""),
                "findings": [str(line) for line in findings],
            }
        )
    return clean


def issue_number(issue):
    try:
        return safety.positive_id(issue.get("number"), "issue number")
    except (ValueError, AttributeError):
        return 10 ** 18


def find_issue(issue_client, issue_repo):
    """Find the one ledger issue, open or closed, without creating one."""
    try:
        issues = open_repeat_issues.list_issues(issue_client, issue_repo)
    except Exception as error:  # noqa: BLE001
        raise PreflightApiError(
            "could not read issues in %s: %s" % (issue_repo, reason(error))
        ) from error
    matches = []
    for issue in issues:
        title = str(issue.get("title") or "")
        body = str(issue.get("body") or "")
        if title == ISSUE_TITLE or MARKER in body:
            matches.append(issue)
    if not matches:
        return None
    opened = [item for item in matches if str(item.get("state") or "").lower() == "open"]
    return sorted(opened or matches, key=issue_number)[0]


def _cell(value, limit=500):
    text = safety.safe_text(value, limit)
    return text.replace("|", "\\|")


def render_issue(rows, errors, day):
    """Render the one owner issue with findings and scan errors."""
    lines = [
        MARKER,
        "Open pull request preflight scan on %s (UTC)." % day,
        "",
        "| Repo | Pull request | Last seen | Finding |",
        "| --- | --- | --- | --- |",
    ]
    if rows:
        for row in sorted(rows, key=lambda item: (item["repo"], int(item["number"]))):
            link = "[#%s %s](%s)" % (row["number"], _cell(row.get("title") or "", 120), row.get("url") or "")
            for finding in row.get("findings") or []:
                lines.append(
                    "| `%s` | %s | %s | `%s` |"
                    % (_cell(row["repo"], 140), link, _cell(row.get("last_seen") or day, 20), _cell(finding))
                )
    else:
        lines.append("| _none_ | _none_ | - | No open pull request finding. |")
    if errors:
        lines.extend(
            [
                "",
                "Scan errors (those repositories were not marked clean, and their prior rows are kept):",
                "",
            ]
        )
        for error in errors:
            lines.append("- `%s`: %s" % (_cell(error.get("repo") or "scan", 140), _cell(error.get("message") or "")))
    state = json.dumps({"rows": rows}, sort_keys=True, separators=(",", ":"))
    state = state.replace("--", "\\u002d\\u002d")
    lines.extend(["", "<!-- pr-preflight-state: %s -->" % state])
    return "\n".join(lines) + "\n"


def update_issue(issue_client, issue_repo, existing, rows, errors, day):
    """Create or update the one ledger issue in place."""
    body = render_issue(rows, errors, day)
    if existing is not None:
        number = safety.positive_id(existing.get("number"), "issue number")
        payload = {"body": body}
        if str(existing.get("state") or "").lower() != "open":
            payload["state"] = "open"
        try:
            issue_client.patch("/repos/%s/issues/%d" % (issue_repo, number), payload)
        except Exception as error:  # noqa: BLE001
            raise PreflightApiError(
                "could not update issue #%d in %s: %s" % (number, issue_repo, reason(error))
            ) from error
        return "updated", number
    try:
        created = issue_client.post(
            "/repos/%s/issues" % issue_repo,
            {
                "title": ISSUE_TITLE,
                "body": body,
                "assignees": [issue_repo.split("/", 1)[0]],
            },
        )
    except Exception as error:  # noqa: BLE001
        raise PreflightApiError(
            "could not create the issue in %s: %s" % (issue_repo, reason(error))
        ) from error
    number = None
    if isinstance(created, dict) and created.get("number") is not None:
        try:
            number = safety.positive_id(created.get("number"), "issue number")
        except ValueError:
            number = None
    return "created", number


def scan_all_open(read_client, repos, workspace, token="", clone_root=None, now=None):
    """Scan every open PR. Return (rows, errors)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    day = format_utc(now)
    rows = []
    errors = []
    cache = {}
    for repo in repos:
        try:
            pulls = list_open_pulls(read_client, repo)
        except Exception as error:  # noqa: BLE001 - one unreadable repo is plain
            errors.append({"repo": repo, "message": "api error: %s" % reason(error)})
            continue
        for pr in pulls:
            number = pr.get("number")
            try:
                result = preflight_pr(
                    read_client,
                    repo,
                    pr,
                    workspace,
                    token=token,
                    clone_root=clone_root,
                    cache=cache,
                )
            except PreflightConflictError as error:
                detail = reason(error)
                prefix = "%s#%s " % (repo, number)
                if detail.startswith(prefix):
                    detail = detail[len(prefix):]
                rows.append(
                    {
                        "repo": repo,
                        "number": number,
                        "title": str(pr.get("title") or ""),
                        "url": str(pr.get("html_url") or "https://github.com/%s/pull/%s" % (repo, number)),
                        "last_seen": day,
                        "findings": ["conflict: %s" % detail],
                    }
                )
                continue
            except PreflightApiError as error:
                errors.append({"repo": repo, "message": "api error: %s" % reason(error)})
                continue
            except PreflightError as error:
                errors.append({"repo": repo, "message": reason(error)})
                continue
            if result.get("findings"):
                rows.append(
                    {
                        "repo": repo,
                        "number": number,
                        "title": result.get("title") or "",
                        "url": result.get("url") or "",
                        "last_seen": day,
                        "findings": result["findings"],
                    }
                )
    return rows, errors


def main(
    argv=None,
    read_client=None,
    issue_client=None,
    now=None,
    clone_root=None,
):
    parser = argparse.ArgumentParser(
        description="Run the canonical workflow checker on open pull requests before merge."
    )
    parser.add_argument("repo", nargs="?", default="", help="repository owner/name for one PR")
    parser.add_argument("pr", nargs="?", default="", help="pull request number for one PR")
    parser.add_argument(
        "--all-repos",
        action="store_true",
        help="scan every open pull request in every repository in the contract",
    )
    parser.add_argument(
        "--contract",
        default=DEFAULT_CONTRACT,
        help="path to contract/contract.json (default: repository contract)",
    )
    parser.add_argument(
        "--issue-repo",
        default=DEFAULT_ISSUE_REPO,
        help="repository that holds the one owner issue (default: KingVacua/pre-push-audit)",
    )
    parser.add_argument(
        "--no-issue",
        action="store_true",
        help="do not create or update the owner ledger issue",
    )
    args = parser.parse_args(argv)
    now = now or dt.datetime.now(dt.timezone.utc)
    read_token = os.environ.get("GH_TOKEN", "").strip()
    if read_client is None:
        read_client = Client(read_token)
    issue_token = (
        os.environ.get("ISSUE_TOKEN", "").strip()
        or os.environ.get("GITHUB_TOKEN", "").strip()
        or os.environ.get("GH_TOKEN", "").strip()
    )
    if issue_client is None:
        issue_client = Client(issue_token)
    if args.all_repos:
        if args.repo or args.pr:
            print("Error: --all-repos takes no repo or PR number.", file=sys.stderr)
            return 2
        try:
            repos = load_contract_repos(args.contract)
        except (OSError, ValueError, PreflightError) as error:
            print("Error: Could not read the contract: %s" % reason(error), file=sys.stderr)
            return 2
        existing = None
        previous = []
        if not args.no_issue:
            try:
                existing = find_issue(issue_client, args.issue_repo)
            except PreflightError as error:
                print("Error: Could not read the ledger issue: %s" % reason(error), file=sys.stderr)
                return 2
            previous = previous_state(existing)
        workspace = tempfile.mkdtemp(prefix="pr-preflight-")
        try:
            rows, errors = scan_all_open(
                read_client,
                repos,
                workspace,
                token=read_token,
                clone_root=clone_root,
                now=now,
            )
        finally:
            shutil.rmtree(workspace, ignore_errors=True)
        failed_repos = set()
        for error in errors:
            failed_repos.add(error.get("repo") or "")
        preserved = [row for row in previous if row.get("repo") in failed_repos]
        known = {(row["repo"], int(row["number"])) for row in rows}
        for row in preserved:
            if (row["repo"], int(row["number"])) not in known:
                rows.append(row)
        rows.sort(key=lambda item: (item["repo"], int(item["number"])))
        for row in rows:
            prefix = "%s#%s: " % (row["repo"], row["number"])
            for finding in row.get("findings") or []:
                print(finding if finding.startswith(prefix) else prefix + finding)
        for error in errors:
            print("Scan error: %s" % error.get("message"))
        if not args.no_issue:
            try:
                action, number = update_issue(
                    issue_client,
                    args.issue_repo,
                    existing,
                    rows,
                    errors,
                    format_utc(now),
                )
            except PreflightError as error:
                print("Error: Could not update the ledger issue: %s" % reason(error), file=sys.stderr)
                return 2
            if number:
                print("PR preflight issue #%d: %s." % (number, action))
            else:
                print("PR preflight issue: %s." % action)
        if errors:
            print("PR preflight: %d repositories could not all be checked; not marked clean." % len(errors))
            return 2
        if rows:
            print("PR preflight: %d open pull request(s) would add a finding." % len(rows))
            return 1
        print("PR preflight: no open pull request finding.")
        return 0
    if not args.repo or not args.pr:
        print("Error: give a repository and pull request number, or use --all-repos.", file=sys.stderr)
        return 2
    if not REPO_RE.match(args.repo):
        print("Error: repository must be owner/name.", file=sys.stderr)
        return 2
    try:
        number = int(args.pr)
    except (TypeError, ValueError):
        print("Error: pull request number must be a positive integer.", file=sys.stderr)
        return 2
    if number <= 0:
        print("Error: pull request number must be a positive integer.", file=sys.stderr)
        return 2
    try:
        pr = get_pr(read_client, args.repo, number)
    except PreflightError as error:
        print("%s#%d: api error: %s" % (args.repo, number, reason(error)), file=sys.stderr)
        return 2
    state = str(pr.get("state") or "open").lower()
    if state != "open":
        print("%s#%d: pull request is %s; no open pull request finding." % (args.repo, number, state))
        return 0
    workspace = tempfile.mkdtemp(prefix="pr-preflight-")
    try:
        result = preflight_pr(
            read_client,
            args.repo,
            pr,
            workspace,
            token=read_token,
            clone_root=clone_root,
        )
    except PreflightApiError as error:
        print("%s#%d: api error: %s" % (args.repo, number, reason(error)), file=sys.stderr)
        return 2
    except PreflightConflictError as error:
        print("%s#%d: conflict: %s" % (args.repo, number, reason(error)), file=sys.stderr)
        return 2
    except PreflightError as error:
        print("%s#%d: error: %s" % (args.repo, number, reason(error)), file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    if result.get("no_change"):
        print(
            "%s#%d: no workflow or config change; no pull request finding."
            % (args.repo, number)
        )
        return 0
    for finding in result.get("findings") or []:
        print(finding)
    if result.get("findings"):
        return 1
    print("%s#%d: no pull request finding." % (args.repo, number))
    return 0


if __name__ == "__main__":
    sys.exit(main())
