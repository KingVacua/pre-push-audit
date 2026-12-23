#!/usr/bin/env python3
"""Find workflow uses of missing repository secrets or variables (rule P81).

Rule P81 (K-94) reads every `.github/workflows/*.yml` (and `.yaml`) file in a
repository and finds every use of `secrets.NAME`, `secrets[NAME]` and
`vars.NAME` (and `vars[NAME]`, with or without quotes) in the file text.

The names a repository has come from the GitHub REST API with the token in
`GH_TOKEN`:

    GET /repos/{owner}/{repo}/actions/secrets
    GET /repos/{owner}/{repo}/actions/variables

The answer is cached per repository for one run, so a run over several
repositories calls the API once for each repository.

A finding is reported only when a name is used by a step that no `if:` and no
`continue-on-error` protects, so a missing name would fail the run. A use in a
step or job `if:` expression is itself a guard, so it is not a finding:

    <repo>/.github/workflows/<file>.yml:<line>: P81 <secrets|vars> NAME is used but the repo does not have it

`GITHUB_TOKEN` is exempt because GitHub always provides it. A job that
declares `environment:` is exempt too: the repository API cannot list
environment-scoped secrets or variables, so the checker cannot see them.
This is a known limit: a name used in a job with an `environment:` key is
left alone, and only repository-level names are checked.

When `GH_TOKEN` is missing the checker prints `P81: skipped, no GH_TOKEN` and
exits 0. When the API answers 403 or 404 for a repository the checker prints
that repository as skipped and continues with the others. Other API errors are
printed as a checker failure, because a run that fails is not a clean run.

Usage:
    python3 scripts/check_missing_secrets.py <repo-root> [--repo-name owner/name]
    python3 scripts/check_missing_secrets.py <repo-root> --clones clones

With `--clones DIR` the script also checks every repository in the repo
contract (`contract/contract.json` by default) that has a checkout in DIR.

Output: one line per finding, then a count. Exit 1 when there are findings or
the check itself fails, 0 when clean or skipped.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import workflow_text as check_workflows

RULE = "P81"
CAUSE = "K-94"
CONTRACT = os.path.join("contract", "contract.json")
API_URL = "https://api.github.com"
TIMEOUT_SECONDS = 30
BUILTIN_NAMES = {"GITHUB_TOKEN"}
REF_RE = re.compile(
    r"(?<![A-Za-z0-9_.$-])(?P<kind>secrets|vars)\s*(?:"
    r"\.\s*(?P<dot>[A-Za-z_][A-Za-z0-9_]*)"
    r"|\[\s*(?:'(?P<sq>[A-Za-z0-9_]+)'|\"(?P<dq>[A-Za-z0-9_]+)\""
    r"|(?P<bare>[A-Za-z_][A-Za-z0-9_]*))\s*\]"
    r")"
)


class ApiSkip(Exception):
    """The API answered 403 or 404 for this repository."""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


def label_of(rel, repo_name):
    """The output path of one file inside a repo checkout."""
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    """One finding as the tuple that check_all.py uses."""
    return (label_of(rel, repo_name), int(line), RULE, message)


def check_line(label, line, message):
    """One formatted finding line."""
    return "%s:%d: %s %s" % (label, int(line), RULE, message)


# --------------------------------------------------------------------------- #
# GitHub API
# --------------------------------------------------------------------------- #


def _get_json(url, token):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer %s" % token,
            "User-Agent": "pre-push-audit-P81",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8"))


def _list_names(repo_name, section, token, per_page, api_url):
    names = set()
    seen = 0
    page = 1
    quoted = urllib.parse.quote(repo_name, safe="/")
    while True:
        url = "%s/repos/%s/actions/%s?per_page=%d&page=%d" % (
            api_url.rstrip("/"),
            quoted,
            section,
            per_page,
            page,
        )
        try:
            data = _get_json(url, token)
        except urllib.error.HTTPError as error:
            # HTTPError is a file-like response in Python 3.14; close it before
            # raising so its wrapper does not warn later during cleanup.
            status = error.code
            error.close()
            if status in (403, 404):
                raise ApiSkip(status)
            raise RuntimeError(
                "GitHub API returned %d for %s %s" % (status, repo_name, section)
            )
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise RuntimeError(
                "GitHub API call failed for %s %s: %s"
                % (repo_name, section, check_workflows.short_text(error))
            )
        items = data.get(section) if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise RuntimeError(
                "GitHub API response for %s %s has no `%s` list"
                % (repo_name, section, section)
            )
        for item in items:
            if isinstance(item, dict) and item.get("name"):
                names.add(str(item["name"]))
        seen += len(items)
        total = data.get("total_count") if isinstance(data, dict) else None
        if not items or len(items) < per_page:
            break
        if isinstance(total, int) and seen >= total:
            break
        page += 1
        if page > 100:
            break
    return names


def fetch_repo_names(repo_name, token, api_url=None):
    """Return ('ok', secrets, variables) or ('skipped', status, None)."""
    if "/" not in repo_name:
        raise ValueError("repo name must be owner/name, got `%s`" % repo_name)
    api = api_url or os.environ.get("GITHUB_API_URL") or API_URL
    try:
        secrets = _list_names(repo_name, "secrets", token, 100, api)
        variables = _list_names(repo_name, "variables", token, 30, api)
    except ApiSkip as skip:
        return ("skipped", skip.status, None)
    return (
        "ok",
        {name.upper() for name in secrets},
        {name.upper() for name in variables},
    )


# --------------------------------------------------------------------------- #
# Workflow scan
# --------------------------------------------------------------------------- #


def _truthy(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() not in ("", "false", "0", "no", "off")


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _job_ranges(doc, raw):
    """Map each job name to its (start, end) 1-based line range."""
    data = doc.data if isinstance(doc.data, dict) else {}
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return {}
    starts = sorted((doc.line(("jobs", job_name), 1), job_name) for job_name in jobs)
    ranges = {}
    for index, (start, job_name) in enumerate(starts):
        end = starts[index + 1][0] - 1 if index + 1 < len(starts) else len(raw)
        ranges[job_name] = (start, end)
    return ranges


def _step_ranges(doc, raw):
    """Return every step's line range and whether if/continue-on-error protects it."""
    data = doc.data if isinstance(doc.data, dict) else {}
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return []
    ranges = []
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        job_protected = _truthy(job.get("continue-on-error"))
        env_job = "environment" in job and job.get("environment") not in (None, "")
        job_if_lines = set()
        if "if" in job:
            job_if_lines.add(doc.line(("jobs", job_name, "if"), 1))
            if job.get("if") is None:
                job_if_lines.add(doc.line(("jobs", job_name), 1))
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            path = ("jobs", job_name, "steps", index)
            start = doc.line(path, 1)
            dash_indent = _indent(raw[start - 1]) if 0 < start <= len(raw) else 0
            end = len(raw)
            for number in range(start + 1, len(raw) + 1):
                line = raw[number - 1]
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                if _indent(line) <= dash_indent:
                    end = number - 1
                    break
            if_lines = set(job_if_lines)
            if "if" in step:
                if_lines.add(doc.line(path + ("if",), 1))
                if step.get("if") is None:
                    if_lines.add(start)
            ranges.append(
                {
                    "job": job_name,
                    "start": start,
                    "end": end,
                    "env_job": env_job,
                    "protected": job_protected
                    or bool(str(step.get("if") or "").strip())
                    or _truthy(step.get("continue-on-error")),
                    "if_lines": if_lines,
                }
            )
    return ranges


def scan_uses(text):
    """Return (line, kind, name) for every secret or variable use in text."""
    uses = []
    for number, raw_line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cleaned = check_workflows._strip_comment(raw_line)
        if not cleaned.strip():
            continue
        for match in REF_RE.finditer(cleaned):
            kind = match.group("kind")
            name = (
                match.group("dot")
                or match.group("sq")
                or match.group("dq")
                or match.group("bare")
            )
            if not name or name.upper() in BUILTIN_NAMES:
                continue
            uses.append((number, kind, name))
    return uses


def _workflow_uses(root, path, rel, repo_name):
    """Return (candidate uses, findings) for one workflow file."""
    findings = []
    try:
        text = check_workflows.read_workflow_file(path)
    except check_workflows.WorkflowReadError as error:
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow %s Its secret and variable uses cannot be checked" % error,
                repo_name,
            )
        )
        return [], findings
    is_flow_root, flow_problem = check_workflows.flow_root_state(text)
    if is_flow_root:
        if flow_problem is not None:
            findings.append(
                finding_tuple(
                    rel,
                    1,
                    "workflow cannot be parsed (%s). Its secret and variable uses cannot be checked"
                    % flow_problem,
                    repo_name,
                )
            )
        return [], findings
    try:
        doc = check_workflows.load_yaml(text, strict=True)
    except Exception as error:  # noqa: BLE001 - a bad workflow must fail loud
        findings.append(
            finding_tuple(
                rel,
                1,
                "workflow cannot be parsed (%s). Its secret and variable uses cannot be checked"
                % check_workflows.short_text(error),
                repo_name,
            )
        )
        return [], findings
    problem = check_workflows.workflow_structure_problem(doc)
    if problem:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s. Its secret and variable uses cannot be checked" % problem,
                repo_name,
            )
        )
        return [], findings

    raw = text.replace("\r\n", "\n").split("\n")
    uses = scan_uses(text)
    if not uses:
        return [], findings
    steps = _step_ranges(doc, raw)
    job_ranges = _job_ranges(doc, raw)
    data = doc.data if isinstance(doc.data, dict) else {}
    job_env = {}
    job_if_lines = {}
    for job_name, (start, end) in job_ranges.items():
        job = (data.get("jobs") or {}).get(job_name)
        job_env[job_name] = isinstance(job, dict) and (
            "environment" in job and job.get("environment") not in (None, "")
        )
        job_if_lines[job_name] = set()
        if isinstance(job, dict) and "if" in job:
            job_if_lines[job_name].add(doc.line(("jobs", job_name, "if"), 1))
            if job.get("if") is None:
                job_if_lines[job_name].add(doc.line(("jobs", job_name), 1))

    candidates = []
    for line, kind, name in uses:
        job_name = None
        for job, (start, end) in job_ranges.items():
            if start <= line <= end:
                job_name = job
                break
        if job_name is not None and job_env.get(job_name):
            continue
        protected = False
        for step in steps:
            if step["start"] <= line <= step["end"]:
                if step["protected"] or line in step["if_lines"]:
                    protected = True
                break
        else:
            if job_name is not None and line in job_if_lines.get(job_name, ()):
                # A job-level `if:` is a guard by itself, including on a
                # reusable workflow call job that has no steps.
                protected = True
        if protected:
            continue
        candidates.append((rel, line, kind, name))
    return candidates, findings


def _scan_repo(root, repo_name):
    """Return (candidate uses, findings) for one repository checkout."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError("%s is not a directory." % root)
    findings = []
    candidates = []
    paths, problems = check_workflows.workflow_scan(root)
    for rel, problem in problems:
        findings.append(
            finding_tuple(
                rel,
                1,
                "%s Its secret and variable uses cannot be checked" % problem,
                repo_name,
            )
        )
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        file_candidates, file_findings = _workflow_uses(root, path, rel, repo_name)
        candidates.extend(file_candidates)
        findings.extend(file_findings)
    return candidates, findings


# --------------------------------------------------------------------------- #
# Checker entry points
# --------------------------------------------------------------------------- #


def collect_findings(root, repo_name="", token=None, fetcher=None, cache=None):
    """Return (finding tuples, skipped status) for one repository checkout.

    `skipped` is None on a normal run, or the 403/404 status when the API
    could not list the names for this repository. `fetcher` can be replaced
    in tests with a function `(repo_name, token) -> (status, secrets, vars)`.
    """
    candidates, findings = _scan_repo(root, repo_name)
    if not candidates:
        return findings, None
    if "/" not in repo_name:
        return findings, None
    fetch = fetcher or fetch_repo_names
    if cache is None:
        cache = {}
    key = repo_name.lower()
    if key not in cache:
        cache[key] = fetch(repo_name, token)
    result = cache[key]
    if not result or len(result) < 3 or result[0] != "ok":
        status = result[1] if result and len(result) > 1 else "error"
        return findings, status
    secrets = {str(name).upper() for name in (result[1] or ())}
    variables = {str(name).upper() for name in (result[2] or ())}
    for rel, line, kind, name in candidates:
        pool = secrets if kind == "secrets" else variables
        if name.upper() in pool:
            continue
        message = "%s %s is used but the repo does not have it" % (kind, name)
        findings.append((label_of(rel, repo_name), int(line), RULE, message))
    unique, seen = [], set()
    for item in sorted(findings, key=lambda item: (item[0], item[1], item[2], item[3])):
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique, None


def check_findings(root, repo_name="", token=None, fetcher=None, cache=None):
    """Return every P81 finding in one checkout as tuples."""
    findings, _skipped = collect_findings(root, repo_name, token, fetcher, cache)
    return findings


def check(root, repo_name="", token=None, fetcher=None, cache=None):
    """Return P81 finding lines in the checker output format."""
    return [
        check_line(label, line, message)
        for label, line, rule, message in check_findings(
            root, repo_name, token, fetcher, cache
        )
        if rule == RULE
    ]


def contract_repos(path):
    """Return the sorted `owner/name` list from a contract file."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        raise ValueError("%s has no `repos` object with at least one repository." % path)
    return sorted(str(name) for name in repos)


def find_clone(clones, repo_name):
    """Return the checkout path for one repo in a clones folder, or None."""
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
        description="Find workflow uses of missing repository secrets and variables."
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

    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        print("P81: skipped, no GH_TOKEN")
        return 0

    root = os.path.abspath(args.root)
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    cache = {}
    targets = [(root, repo_name)]
    try:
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
                targets.append((clone, listed))
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        print(
            check_line(
                "checker",
                1,
                "the check itself failed (%s: %s). A run that fails is not a clean "
                "run. Read the log and fix scripts/check_missing_secrets.py (%s)."
                % (
                    type(error).__name__,
                    check_workflows.short_text(error),
                    CAUSE,
                ),
            )
        )
        print("1 findings")
        return 1

    findings = []
    for target, name in targets:
        if "/" not in name:
            print("P81: skipped %s, no owner/name to query" % name)
            continue
        try:
            target_findings, skipped = collect_findings(
                target, name, token, fetch_repo_names, cache
            )
        except Exception as error:  # noqa: BLE001 - one repo must not hide the others
            findings.append(
                (
                    "checker",
                    1,
                    RULE,
                    "the check itself failed (%s: %s). A run that fails is not a "
                    "clean run. Read the log and fix scripts/check_missing_secrets.py (%s)."
                    % (type(error).__name__, check_workflows.short_text(error), CAUSE),
                )
            )
            continue
        if skipped is not None:
            print("P81: skipped %s, GitHub API returned %s" % (name, skipped))
            continue
        findings.extend(target_findings)

    findings.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    for label, line, rule, message in findings:
        print(check_line(label, line, message))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
