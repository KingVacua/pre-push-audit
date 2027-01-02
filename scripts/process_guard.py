#!/usr/bin/env python3
"""Check the process rules in every repository of config/organizer.json (P88/P99, K-105/K-110).

For every repository in the organizer list (all 18, including a repository
that is switched off), the guard reads the default branch through the GitHub
API with GET requests only and checks five rules:

1. Every workflow file in `.github/workflows/` has a `concurrency:` group,
   except a deploy or release workflow (the file name or the workflow name
   contains the word `deploy`, `deployment` or `release`).
2. Every job has `timeout-minutes`, except a reusable-workflow call job
   (`uses:` at job level with no steps of its own).
3. The repository has an `AGENTS.md` at its root with at least four process
   lines: work on a branch and not on `main`, open a pull request, merge only
   when every job passed, and never weaken a check.
4. No workflow pushes to a protected branch, except the known customer-report
   writers in KingVacua/pre-push-audit (`customer-intake.yml`,
   `customer-monthly.yml`, `customer-onboard.yml`, `customer-scan.yml`,
   `customers-watch.yml`, `customer-trial.yml` and `free-owner-run.yml`, which
   commits the append-only free run record), and the one site status writer in
   KingVacua/vacua-site (`payment-links-check.yml`, which commits only the money
   link status file for the owner dashboard). A push with a branch variable in
   the refspec (`$branch`) is dynamic and is skipped; a bare `git push` or a
   push of `HEAD` targets the default branch.
5. Every workflow with a `schedule:` trigger also declares
   `workflow_dispatch`, so the repository's self-check can dispatch it and a
   person can run it by hand (P88, K-110).

The guard prints one line per repository, then `ok (N repos)` when every
repository is clean. It exits 1 on any finding and 2 when the check itself
cannot run (no token, an unreadable organizer file or an API error).

This guard is read-only: it sends only GET requests and never changes a file,
a branch, an issue or a pull request in any repository.

Usage:
    python3 scripts/process_guard.py --organizer config/organizer.json

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shlex
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    import check_workflows
except ImportError:  # pragma: no cover - the script is normally run from scripts/
    check_workflows = None

DEFAULT_API = "https://api.github.com"
DEFAULT_ORGANIZER = os.path.join("config", "organizer.json")
FROZEN_REPOS = frozenset(
    {
        "KingVacua/VacuaInterval",
        "KingVacua/VacuaInterval-Canon",
        "KingVacua/VacuaInterval-GraphicNovel",
        "KingVacua/VacuaInterval-RiftWardens",
        "KingVacua/vacua-site",
    }
)
REQUIREMENT_NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[A-Za-z0-9._,-]+\])?\s*(.*)$")
REQUIREMENT_EXACT_RE = re.compile(r"^==[A-Za-z0-9][A-Za-z0-9._+!-]*$")
TIMEOUT_SECONDS = 30
CUSTOMER_WRITER_REPO = "KingVacua/pre-push-audit"
KNOWN_CUSTOMER_WRITERS = frozenset(
    {
        "customer-intake.yml",
        "customer-monthly.yml",
        "customer-onboard.yml",
        "customer-scan.yml",
        "customers-watch.yml",
        "customer-trial.yml",
        "free-owner-run.yml",
    }
)
KNOWN_STATUS_WRITERS = {
    ("KingVacua/vacua-site", "payment-links-check.yml"): (
        "commits only app/data/payment_links_status.json for the owner dashboard"
    ),
}
WORKFLOW_PATH = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
DEPLOY_OR_RELEASE = re.compile(r"(^|[^a-z])(deploy|deployment|release)([^a-z]|$)")
AGENTS_PATTERNS = (
    (
        "branch",
        re.compile(
            r"(?im)^.*\bbranch(?:es)?\b.*\b(never|not|no)\b.*\b(main|master)\b.*$"
        ),
    ),
    ("pull request", re.compile(r"(?im)^.*\bpull request\b.*$")),
    (
        "all jobs pass",
        re.compile(
            r"(?im)^.*\b(every|all)\s+(job|check)s?\b.*\b(pass|passed|green)\b.*$"
        ),
    ),
    (
        "never weaken a check",
        re.compile(
            r"(?im)^.*\bnever\s+(weaken|skip|remove|disable|delete)\b.*"
            r"\b(check|checks|test|tests|rule|rules|gate|gates|job|jobs)\b.*$"
        ),
    ),
)
PUSH_RE = re.compile(r"\bgit\s+push\b(.*)")
SHELL_SPLIT = re.compile(r"&&|\|\||[;|]")
PUSH_OPTIONS_WITH_VALUE = ("-o", "--push-option", "--repo", "--receive-pack", "--exec")


class GuardError(Exception):
    """The guard itself could not read a repository or run the check."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _http_get_json(url, token):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer %s" % token,
            "User-Agent": "kingvacua-process-guard",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read(300).decode("utf-8", "replace").replace("\n", " ").strip()
        except (AttributeError, OSError):
            detail = ""
        message = "HTTP %s" % getattr(error, "code", "error")
        if detail:
            message += " (%s)" % detail
        raise GuardError(message + ".", status=getattr(error, "code", None)) from error
    except (urllib.error.URLError, OSError) as error:
        raise GuardError("request failed (%s)." % error) from error
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise GuardError("returned invalid JSON (%s)." % error) from error


def load_organizer(path):
    """Return the repository names in the organizer list, in file order."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, UnicodeError, ValueError) as error:
        raise GuardError("cannot read organizer file %s: %s." % (path, error)) from error
    rows = data.get("repositories") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise GuardError("organizer file %s has no repositories list." % path)
    repos = []
    for row in rows:
        name = row.get("repository") if isinstance(row, dict) else None
        if not isinstance(name, str) or "/" not in name:
            raise GuardError("organizer file %s has a row with no repository name." % path)
        if name not in repos:
            repos.append(name)
    return repos


def parse_workflow(text):
    """Return the parsed workflow mapping, or None when it cannot be parsed."""
    if check_workflows is None:
        return None
    try:
        doc = check_workflows.load_yaml(text)
    except Exception:  # noqa: BLE001 - an unreadable file is a finding
        return None
    return doc.data if isinstance(doc.data, dict) else None


def is_deploy_or_release(filename, data):
    name = str(data.get("name") or "") if isinstance(data, dict) else ""
    return DEPLOY_OR_RELEASE.search((filename + " " + name).lower()) is not None


def has_concurrency(data):
    concurrency = data.get("concurrency") if isinstance(data, dict) else None
    if isinstance(concurrency, dict):
        return bool(str(concurrency.get("group") or "").strip())
    if isinstance(concurrency, str):
        return bool(concurrency.strip())
    return False


def missing_timeouts(data):
    """Return the job ids that run steps and have no timeout-minutes."""
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, dict):
        return []
    missing = []
    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            continue
        if "uses" in job and "steps" not in job:
            continue
        value = job.get("timeout-minutes")
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(str(job_id))
    return missing


def workflow_events(data):
    """Return the trigger names of a parsed workflow."""
    triggers = data.get("on") if isinstance(data, dict) else None
    if isinstance(triggers, str):
        return {triggers}
    if isinstance(triggers, list):
        return {item for item in triggers if isinstance(item, str)}
    if isinstance(triggers, dict):
        return set(triggers)
    return set()


def unpinned_requirements(text):
    """Return P99 findings for unpinned or ranged lines in requirements.txt."""
    findings = []
    for number, raw in enumerate(str(text or "").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = REQUIREMENT_NAME_RE.match(line)
        if not match:
            findings.append(
                "requirements.txt:%d: P99 cannot parse requirement %r; pin it as package==<version>"
                % (number, line)
            )
            continue
        name, rest = match.group(1), match.group(2).strip()
        if not rest:
            findings.append(
                "requirements.txt:%d: P99 unpinned requirement %s; pin it as %s==<version>"
                % (number, line, name)
            )
        elif not REQUIREMENT_EXACT_RE.match(rest):
            findings.append(
                "requirements.txt:%d: P99 ranged requirement %s; pin it with =="
                % (number, line)
            )
    return findings


def missing_agents_lines(text):
    if text is None:
        return ["no AGENTS.md"]
    missing = []
    for label, pattern in AGENTS_PATTERNS:
        if not pattern.search(text):
            missing.append("AGENTS.md missing process line: %s" % label)
    return missing


def _decode_blob(data):
    if not isinstance(data, dict):
        raise GuardError("blob response is not an object.")
    content = data.get("content")
    if not isinstance(content, str):
        raise GuardError("blob response has no content.")
    if data.get("encoding") == "base64" or data.get("encoding") is None:
        try:
            raw = base64.b64decode(content)
        except (ValueError, TypeError) as error:
            raise GuardError("blob content is not valid base64.") from error
        return raw.decode("utf-8", "replace")
    return content


def push_commands(run_text):
    """Yield the target refspecs of every `git push` in a run block."""
    for line in str(run_text or "").splitlines():
        for match in PUSH_RE.finditer(line):
            segment = SHELL_SPLIT.split(match.group(1))[0]
            try:
                tokens = shlex.split(segment, comments=True)
            except ValueError:
                tokens = segment.split()
            remote = None
            refspecs = []
            index = 0
            stop = False
            while index < len(tokens):
                token = tokens[index]
                if token.startswith((">", "2>", "<")):
                    break
                if token.startswith("-"):
                    if token in PUSH_OPTIONS_WITH_VALUE:
                        index += 2
                        continue
                    index += 1
                    continue
                if remote is None:
                    remote = token
                    index += 1
                    continue
                refspecs.append(token)
                index += 1
            if stop:
                break
            for refspec in refspecs or [None]:
                yield refspec


def refspec_target(refspec, default_branch):
    """Return the pushed branch name, or None for a dynamic refspec."""
    if refspec is None:
        return default_branch
    if "$" in refspec or "{" in refspec or "}" in refspec:
        return None
    spec = refspec[1:] if refspec.startswith("+") else refspec
    if ":" in spec:
        _source, _sep, spec = spec.partition(":")
    if not spec or spec == "HEAD":
        return default_branch
    spec = spec.lstrip("/")
    if spec.startswith("refs/heads/"):
        spec = spec[len("refs/heads/") :]
    elif spec.startswith("refs/"):
        return None
    return spec or default_branch


def _api_get(url, token, fetch, allow_404=False):
    getter = _http_get_json if fetch is None else fetch
    try:
        return getter(url, token)
    except GuardError as error:
        if allow_404 and error.status == 404:
            return None
        raise


def check_repo(repo, token, api_url=DEFAULT_API, fetch=None):
    """Return the list of finding strings for one repository."""
    base = "%s/repos/%s" % (api_url.rstrip("/"), repo)
    findings = []

    info = _api_get(base, token, fetch)
    if not isinstance(info, dict):
        raise GuardError("repository response is not an object.")
    default_branch = str(info.get("default_branch") or "main")

    tree_url = "%s/git/trees/%s?recursive=1" % (
        base,
        urllib.parse.quote(default_branch, safe=""),
    )
    tree = _api_get(tree_url, token, fetch)
    entries = tree.get("tree") if isinstance(tree, dict) else None
    if not isinstance(entries, list):
        raise GuardError("tree response has no tree list.")
    blobs = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "blob":
            continue
        path = entry.get("path")
        sha = entry.get("sha")
        if not isinstance(path, str) or not isinstance(sha, str):
            continue
        if path in ("AGENTS.md", "requirements.txt") or WORKFLOW_PATH.match(path):
            blobs[path] = sha

    def read_text(path):
        data = _api_get("%s/git/blobs/%s" % (base, blobs[path]), token, fetch)
        return _decode_blob(data)

    agents_text = read_text("AGENTS.md") if "AGENTS.md" in blobs else None
    findings.extend(missing_agents_lines(agents_text))

    if "requirements.txt" in blobs and repo not in FROZEN_REPOS:
        findings.extend(unpinned_requirements(read_text("requirements.txt")))

    branch_cache = {}

    def is_protected(branch):
        if branch not in branch_cache:
            url = "%s/branches/%s" % (
                base,
                urllib.parse.quote(branch, safe=""),
            )
            data = _api_get(url, token, fetch, allow_404=True)
            branch_cache[branch] = bool(data and data.get("protected"))
        return branch_cache[branch]

    for path in sorted(p for p in blobs if WORKFLOW_PATH.match(p)):
        filename = path.rsplit("/", 1)[-1]
        text = read_text(path)
        data = parse_workflow(text)
        if data is None:
            findings.append("cannot parse workflow: %s" % path)
            continue
        if not is_deploy_or_release(filename, data) and not has_concurrency(data):
            findings.append("no concurrency group: %s" % path)
        for job_id in missing_timeouts(data):
            findings.append(
                'missing timeout-minutes: %s job "%s"' % (path, job_id)
            )
        events = workflow_events(data)
        if "schedule" in events and "workflow_dispatch" not in events:
            findings.append(
                "scheduled workflow has no workflow_dispatch trigger: %s" % path
            )
        if repo == CUSTOMER_WRITER_REPO and filename in KNOWN_CUSTOMER_WRITERS:
            continue
        if (repo, filename) in KNOWN_STATUS_WRITERS:
            continue
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, dict):
            continue
        pushed = []
        for job in jobs.values():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for step in steps:
                if not isinstance(step, dict):
                    continue
                for refspec in push_commands(step.get("run")):
                    target = refspec_target(refspec, default_branch)
                    if target and target not in pushed:
                        pushed.append(target)
        for branch in pushed:
            if is_protected(branch):
                findings.append(
                    "pushes to protected branch %s: %s" % (branch, path)
                )
    return findings


def main(argv=None, fetch=None, environ=None):
    """Run the guard. Return 0 when clean, 1 on findings, 2 on error."""
    parser = argparse.ArgumentParser(
        description="Check the process rules in every organizer repository (P88, K-105)."
    )
    parser.add_argument(
        "--organizer",
        default=DEFAULT_ORGANIZER,
        help="path to the organizer list (default: config/organizer.json)",
    )
    parser.add_argument(
        "--api-url", default=None, help="GitHub API base URL (default: GITHUB_API_URL)"
    )
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    token = env.get("GH_TOKEN") or env.get("GITHUB_TOKEN") or ""
    if not token:
        print(
            "::error title=Process guard failed::No token in GH_TOKEN or GITHUB_TOKEN; "
            "cannot check the repositories."
        )
        return 2
    try:
        repos = load_organizer(args.organizer)
    except GuardError as error:
        print("::error title=Process guard failed::%s" % error)
        return 2
    api_url = args.api_url or env.get("GITHUB_API_URL") or DEFAULT_API
    total_repos = len(repos)
    finding_repos = 0
    total_findings = 0
    had_error = False
    for repo in repos:
        try:
            findings = check_repo(repo, token, api_url=api_url, fetch=fetch)
        except GuardError as error:
            print("%s: error: %s" % (repo, error))
            had_error = True
            continue
        if findings:
            finding_repos += 1
            total_findings += len(findings)
            print("%s: %s" % (repo, "; ".join(findings)))
        else:
            print("%s: ok" % repo)
    if had_error:
        print("process guard could not read every repository (%d repos)." % total_repos)
        return 2
    if total_findings:
        print(
            "process guard: %d finding(s) in %d of %d repos."
            % (total_findings, finding_repos, total_repos)
        )
        return 1
    print("ok (%d repos)" % total_repos)
    return 0


if __name__ == "__main__":
    sys.exit(main())
