#!/usr/bin/env python3
"""Classify, and heal only safe failures, from workflow runs or live responses (P97, K-106).

A verdict has one class from the fixed list, one evidence line, one cause
entry (K id) from plans/knowledge/ci-causes.md, and one plan.

  python3 scripts/failure_triage.py --repo KingVacua/Orca --run-id 51581851042
  python3 scripts/failure_triage.py --repo KingVacua/Orca --log-file job.txt \
      --run-id 51581851042 --workflow "Apollyon heartbeat" --job pulse \
      --step "Commit refreshed snapshot" --run-url https://github.com/...
  python3 scripts/failure_triage.py --repo KingVacua/Orca --run-id 51581851042 --heal
  python3 scripts/failure_triage.py --preflight --repo KingVacua/pre-push-audit \
      --branch <branch> --head-sha <sha> --pr-number <n> --comment
  python3 scripts/failure_triage.py --runtime

Heal boundaries (never a silent edit to main):
  flake-timing  one API rerun of the failed jobs, only on attempt 1 and not
                when the flake ledger already records a later success;
  timeout       a pull request that raises only the failed job's timeout-minutes;
  missing-tool  a pull request that adds the recorded install step to the job.
Every other class, every frozen repo with an open process-guard finding, and
any uncertain case writes a fix brief instead. A missing secret is named, never
read or printed.

The token comes from GH_TOKEN or GITHUB_TOKEN and is never printed. The
preflight mode comments on a pull request at most once (marker), only when a
completed failed run exists on the pull request's last commit. The runtime
mode checks https://vacuainterval.com and classifies a broken response the same
way. Exit codes: 0 clean/report/brief, 1 runtime break, 2 tool error.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLAKES_FILE = os.path.join(ROOT, "plans", "knowledge", "flakes.json")
DEFAULT_API = "https://api.github.com"
DEFAULT_BASE_URL = "https://vacuainterval.com"
RUNTIME_FALLBACK_IP = "216.24.57.16"
TIMEOUT_SECONDS = 30
MAX_EVIDENCE = 420
MAX_LOGS_PER_RUN = 5
PREFLIGHT_MARKER = "<!-- failure-triage-preflight -->"

CLASSES = (
    "flake-timing",
    "missing-tool",
    "missing-secret",
    "permission",
    "timeout",
    "dependency-drift",
    "oversized-file",
    "data-or-db",
    "real-code",
    "unknown",
)
HEALABLE = frozenset({"flake-timing", "timeout", "missing-tool"})
FROZEN_REPOS = frozenset(
    {
        "KingVacua/VacuaInterval",
        "KingVacua/VacuaInterval-Canon",
        "KingVacua/VacuaInterval-GraphicNovel",
        "KingVacua/VacuaInterval-RiftWardens",
        "KingVacua/vacua-site",
    }
)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
REDACT_RE = re.compile(r"(?i)\b(token|secret|password|authorization)(\s*[=:]\s*)(\S+)")

# One rule per class. The first class with a matching line wins, except that a
# run recorded in plans/knowledge/flakes.json is flake-timing (K-76).
RULES = (
    (
        "permission",
        "K-101",
        (
            re.compile(r"GH006: Protected branch update failed", re.I),
            re.compile(r"protected branch hook declined", re.I),
            re.compile(r"Resource not accessible by integration", re.I),
            re.compile(r"refusing to allow .* to .* workflow", re.I),
            re.compile(r"remote: Permission to .* denied", re.I),
            re.compile(r"\b403 Forbidden\b", re.I),
        ),
    ),
    (
        "missing-secret",
        "K-94",
        (
            re.compile(r"Input required and not supplied:\s*[A-Za-z0-9_]+", re.I),
            re.compile(r"The [A-Z][A-Z0-9_]* secret is missing", re.I),
            re.compile(r"Missing required (?:secret|environment variable|variable|setting)", re.I),
            re.compile(r"\b[A-Z][A-Z0-9_]*(?:TOKEN|KEY|SECRET|PASSWORD)\b.*\b(?:is missing|not set|is required)\b"),
            re.compile(r"\bsecret .* not found\b", re.I),
        ),
    ),
    (
        "oversized-file",
        "K-106",
        (
            re.compile(r"exceeds GitHub's file size limit", re.I),
            re.compile(r"GH001: Large files detected", re.I),
            re.compile(r"remote: error: File .+ is [0-9.]+ MB", re.I),
            re.compile(r"File .+ is [0-9.]+ MB; this exceeds", re.I),
        ),
    ),
    (
        "missing-tool",
        "K-3",
        (
            re.compile(r"ModuleNotFoundError: No module named ['\"][^'\"]+['\"]"),
            re.compile(r"ImportError: No module named [A-Za-z0-9_.]+"),
            re.compile(r"(?:bash|sh): (?:line \d+: )?[A-Za-z0-9_.-]+: command not found"),
            re.compile(r"\b[A-Za-z0-9_.-]+: command not found\b"),
        ),
    ),
    (
        "dependency-drift",
        "K-46",
        (
            re.compile(r"Could not find a version that satisfies", re.I),
            re.compile(r"No matching distribution found for", re.I),
            re.compile(r"ResolutionImpossible", re.I),
            re.compile(r"npm ERR! ERESOLVE", re.I),
            re.compile(r"does not support the .* runner image", re.I),
            re.compile(r"Cannot install .* because", re.I),
        ),
    ),
    (
        "timeout",
        "K-86",
        (
            re.compile(r"has exceeded the maximum execution time of \d+ minutes", re.I),
            re.compile(r"The job running on runner .* exceeded", re.I),
            re.compile(r"Timeout reached .* maximum execution time", re.I),
        ),
    ),
    (
        "data-or-db",
        "K-81",
        (
            re.compile(r"\bstate=STALE\b", re.I),
            re.compile(r"\bSTALE reason=", re.I),
            re.compile(r"sqlite3\.OperationalError", re.I),
            re.compile(r"database is locked", re.I),
            re.compile(r"could not connect to server", re.I),
            re.compile(r"relation .* does not exist", re.I),
            re.compile(r"\b(?:OperationalError|IntegrityError)\b"),
            re.compile(r"JSONDecodeError: Expecting value", re.I),
        ),
    ),
    (
        "flake-timing",
        "K-76",
        (
            re.compile(r"\bTimeoutExpired\b"),
            re.compile(r"timed out waiting|timed out after \d", re.I),
            re.compile(r"LOAD FAIL: .*over (?:budget|the spike ceiling)", re.I),
            re.compile(r"server tick .* over (?:the )?(?:budget|ceiling)", re.I),
            re.compile(r"\bFAIL: test_[A-Za-z0-9_]*(?:timeout|timing|clock|race|flake)[A-Za-z0-9_]*", re.I),
            re.compile(r"(?:AssertionError|FAIL).*\b(?:timeout|timing|elapsed|deadline|clock)\b", re.I),
        ),
    ),
    (
        "real-code",
        "K-47",
        (
            re.compile(r"^FAIL: test_"),
            re.compile(r"^FAILED \("),
            re.compile(r"\bAssertionError\b"),
            re.compile(r"Traceback \(most recent call last\)"),
            re.compile(r": P\d+ "),
            re.compile(r"\btests? failed\b", re.I),
        ),
    ),
)
K_ENTRY = {cls: k for cls, k, _patterns in RULES}
K_ENTRY["unknown"] = "none"

SECRET_PATTERNS = (
    re.compile(r"Input required and not supplied:\s*([A-Za-z0-9_]+)", re.I),
    re.compile(r"The ([A-Z][A-Z0-9_]*) secret is missing", re.I),
    re.compile(r"Missing required (?:secret|environment variable|variable|setting)[^A-Za-z0-9_]*([A-Z][A-Z0-9_]*)", re.I),
    re.compile(r"\b([A-Z][A-Z0-9_]*(?:TOKEN|KEY|SECRET|PASSWORD))\b[^\n]*\b(?:is missing|not set|is required)\b"),
    re.compile(r"\bsecret\s+([A-Za-z0-9_]+)\s+not found\b", re.I),
)
TOOL_PATTERNS = (
    re.compile(r"ModuleNotFoundError: No module named ['\"]([^'\"]+)['\"]"),
    re.compile(r"ImportError: No module named ([A-Za-z0-9_.]+)"),
    re.compile(r"(?:bash|sh): (?:line \d+: )?([A-Za-z0-9_.-]+): command not found"),
    re.compile(r"\b([A-Za-z0-9_.-]+): command not found\b"),
)
INSTALL_STEPS = {
    "pytest": "python3 -m pip install pytest",
    "ruff": "python3 -m pip install ruff",
    "yaml": "python3 -m pip install pyyaml",
    "pyyaml": "python3 -m pip install pyyaml",
    "requests": "python3 -m pip install requests",
    "gdtoolkit": "python3 -m pip install gdtoolkit",
    "gdlint": "python3 -m pip install gdtoolkit",
    "gdformat": "python3 -m pip install gdtoolkit",
    "gdparse": "python3 -m pip install gdtoolkit",
    "shellcheck": "sudo apt-get update && sudo apt-get install -y shellcheck",
    "jq": "sudo apt-get update && sudo apt-get install -y jq",
    "ffmpeg": "sudo apt-get update && sudo apt-get install -y ffmpeg",
}
APT_TOOLS = frozenset({"shellcheck", "jq", "ffmpeg", "git", "curl", "wget"})
FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})


class TriageError(Exception):
    """The tool itself could not run (token, transport, API or input error)."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def clean_line(raw):
    text = str(raw or "").lstrip("\ufeff")
    text = ANSI_RE.sub("", text)
    text = "".join(ch if ch == "\t" or ch.isprintable() else " " for ch in text)
    return text.strip()


def redact(text):
    return REDACT_RE.sub(lambda m: m.group(1) + m.group(2) + "***", str(text or ""))


def evidence_text(line, limit=MAX_EVIDENCE):
    text = redact(clean_line(line))
    if len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    return text


def log_lines(text):
    lines = [clean_line(line) for line in str(text or "").splitlines()]
    return [(number, line) for number, line in enumerate(lines, 1) if line]


def missing_setting(lines):
    for _number, line in lines:
        for pattern in SECRET_PATTERNS:
            match = pattern.search(line)
            if match:
                return match.group(1)
    return ""


def tool_name(lines):
    for _number, line in lines:
        for pattern in TOOL_PATTERNS:
            match = pattern.search(line)
            if match:
                name = match.group(1)
                if "." in name:
                    name = name.split(".", 1)[0]
                return name
    return ""


def install_step_for(tool):
    if not tool:
        return ""
    lower = tool.lower()
    if lower in INSTALL_STEPS:
        return INSTALL_STEPS[lower], lower
    if lower in APT_TOOLS:
        return "sudo apt-get update && sudo apt-get install -y %s" % lower, lower
    if re.match(r"^[A-Za-z0-9_.-]+$", tool):
        package = tool.replace("_", "-").lower()
        return "python3 -m pip install %s" % package, package
    return "", tool


def known_flake(repo, run_id):
    """Return the matching flakes.json entry, or None."""
    if not run_id:
        return None
    try:
        with open(FLAKES_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    for entry in data.get("flakes", []):
        if not isinstance(entry, dict):
            continue
        if entry.get("repo") != repo:
            continue
        run_ids = entry.get("run_ids") or []
        if run_id in run_ids or str(run_id) in {str(item) for item in run_ids}:
            return entry
    return None


def classify_text(text, repo="", run_id=None):
    """Return (class, K entry, (line no, text), matched classes, flake entry)."""
    lines = log_lines(text)
    matches = []
    for cls, k_entry, patterns in RULES:
        found = None
        for pattern in patterns:
            for number, line in lines:
                if pattern.search(line):
                    found = (cls, k_entry, number, line)
                    break
            if found:
                break
        if found:
            matches.append(found)
    flake = known_flake(repo, run_id)
    if flake is not None:
        evidence = None
        for number, line in lines:
            if re.search(r"state=STALE|\bSTALE reason=|over budget|TimeoutExpired|timed out|FAIL: test_", line, re.I):
                evidence = (number, line)
                break
        if evidence is None:
            for number, line in lines:
                if re.search(r"Process completed with exit code [1-9]|##\[error\]", line, re.I):
                    evidence = (number, line)
            if evidence is None and lines:
                evidence = lines[-1]
        if evidence is not None:
            return "flake-timing", K_ENTRY["flake-timing"], evidence, {"flake-timing"}, flake
    if matches:
        cls, k_entry, number, line = matches[0]
        return cls, k_entry, (number, line), {item[0] for item in matches}, None
    evidence = None
    for number, line in reversed(lines):
        if re.search(r"##\[error\]|Process completed with exit code|error|fail", line, re.I):
            evidence = (number, line)
            break
    if evidence is None and lines:
        evidence = lines[-1]
    if evidence is None:
        evidence = (0, "(no log lines)")
    return "unknown", "none", evidence, {"unknown"}, None


def plan_for(cls, k_entry, repo, workflow, job, step, run_id, evidence, flake=None):
    if cls == "flake-timing":
        return (
            "rerun the failed jobs once with the API; if the rerun fails again the class "
            "is wrong, so hand the exact evidence line and run link to the fix chat."
        )
    if cls == "timeout":
        return (
            "open a pull request that raises only job `%s` `timeout-minutes` (at most 60); "
            "never change every job or the workflow default." % job
        )
    if cls == "missing-tool":
        tool = tool_name([(1, evidence)])
        command, package = install_step_for(tool)
        if command:
            return (
                "open a pull request that adds the recorded install step `%s` to job `%s` "
                "before the failing step." % (command, job)
            )
        return "add the missing tool to the workflow setup in a pull request, then rerun the job."
    if cls == "missing-secret":
        name = missing_setting([(1, evidence)])
        if not name:
            name = "(name not shown in the log)"
        return (
            "fix brief for the fix chat: set the repository secret `%s` in %s "
            "(never print or store its value)." % (name, repo)
        )
    if cls == "permission":
        return (
            "fix brief for the fix chat: add only the missing job scope or, for a protected "
            "branch, write through a pull request or the status branch; never force-push main."
        )
    if cls == "dependency-drift":
        return (
            "fix brief for the fix chat: pin a compatible tool, module, runner image or lock "
            "file version in a pull request; do not skip the check."
        )
    if cls == "oversized-file":
        return (
            "fix brief for the fix chat: remove the large file from git history or use a "
            "release artifact; do not add it to main."
        )
    if cls == "data-or-db":
        return (
            "fix brief for the fix chat: check the schedule state or database data that "
            "produced this line and heal the missing run or bad row; do not loosen the check."
        )
    if cls == "real-code":
        return (
            "fix brief for the fix chat: fix the failing test or guard finding in a pull "
            "request with the exact evidence line; never weaken the check."
        )
    return (
        "fix brief for the fix chat: add one exact failure line and a new K entry in "
        "plans/knowledge/ci-causes.md before retrying; this class is still guessing."
    )


class Verdict:
    def __init__(self, **values):
        self.__dict__.update(values)

    def lines(self):
        out = [
            "repo: %s" % self.repo,
            "workflow: %s" % (self.workflow or "unknown"),
            "job: %s" % (self.job or "unknown"),
            "step: %s" % (self.step or "unknown"),
            "head_sha: %s" % (self.head_sha or "unknown"),
            "run_url: %s" % (self.run_url or "unknown"),
            "class: %s" % self.cause_class,
            "cause: %s" % self.k_entry,
            ("evidence: line %s: %s" % (self.evidence_number, evidence_text(self.evidence_line)))
            if self.evidence_number
            else ("evidence: %s" % evidence_text(self.evidence_line)),
            "plan: %s" % self.plan,
        ]
        if self.cause_class == "missing-secret":
            name = self.missing_setting or "(name not shown in the log)"
            out.append("secret: %s (for Jermont; value never read or printed)" % name)
        return out


def make_verdict(
    repo,
    text,
    workflow="",
    job="",
    step="",
    head_sha="",
    run_url="",
    run_id=None,
    run_attempt=1,
    workflow_file="",
    job_id=None,
):
    cause_class, k_entry, (number, line), matched, flake = classify_text(text, repo, run_id)
    plan = plan_for(cause_class, k_entry, repo, workflow, job, step, run_id, line, flake)
    return Verdict(
        repo=repo,
        workflow=workflow,
        job=job,
        step=step,
        head_sha=head_sha,
        run_url=run_url,
        cause_class=cause_class,
        k_entry=k_entry,
        evidence_number=number,
        evidence_line=line,
        matched_classes=matched,
        flake=flake,
        plan=plan,
        run_id=run_id,
        run_attempt=run_attempt,
        workflow_file=workflow_file,
        job_id=job_id,
        missing_setting=missing_setting([(number, line)]),
    )


def brief_lines(verdict, reason=""):
    out = ["brief:"]
    if reason:
        out.append("  reason: %s" % reason)
    out.extend("  " + line for line in verdict.lines())
    if verdict.run_url:
        out.append("  fix-chat: %s %s %s" % (verdict.repo, verdict.cause_class, verdict.run_url))
    else:
        out.append("  fix-chat: %s %s" % (verdict.repo, verdict.cause_class))
    if verdict.cause_class == "missing-secret":
        out.append(
            "  for-jermont: set repository secret %s in %s."
            % (verdict.missing_setting or "(name not shown in the log)", verdict.repo)
        )
    return out


# --------------------------------------------------------------------------
# GitHub API client (token never printed; transport is injectable for tests)


class GitHubClient:
    def __init__(self, token, base=DEFAULT_API, transport=None):
        self.token = token or ""
        self.base = (base or DEFAULT_API).rstrip("/")
        self.transport = transport or self._urllib_transport
        if not self.token:
            raise TriageError("no token in GH_TOKEN or GITHUB_TOKEN")

    def _urllib_transport(self, method, url, body, headers):
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            if error.code in (301, 302, 303, 307, 308):
                location = error.headers.get("Location")
                if location:
                    follow = dict(headers)
                    parsed = urllib.parse.urlparse(location)
                    if parsed.netloc and parsed.netloc != "api.github.com":
                        follow.pop("Authorization", None)
                    request = urllib.request.Request(location, headers=follow, method="GET")
                    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                        return response.status, dict(response.headers), response.read()
            data = error.read() if hasattr(error, "read") else b""
            return error.code, dict(error.headers or {}), data
        except urllib.error.URLError as error:
            reason = error.reason
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                raise TriageError("request timed out: %s" % redact(str(reason)[:160]))
            raise TriageError("cannot reach GitHub API: %s" % redact(str(reason)[:160]))
        except TimeoutError:
            raise TriageError("request timed out")

    def request(self, method, path, payload=None, raw=False, allow_redirects=True):
        url = path if path.startswith("http") else self.base + path
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "failure-triage",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer %s" % self.token
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, response_headers, body = self.transport(method, url, data, headers)
        if status >= 400:
            detail = body.decode("utf-8", "replace")[:200] if isinstance(body, (bytes, bytearray)) else str(body)[:200]
            raise TriageError("GitHub API %s %s returned HTTP %s: %s" % (method, path.split("?")[0], status, redact(detail)), status=status)
        if raw:
            return body
        if not body:
            return {}
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            return {}

    def get_json(self, path):
        return self.request("GET", path)

    def post_json(self, path, payload=None):
        return self.request("POST", path, payload=payload if payload is not None else {})

    def post(self, path, payload=None):
        return self.post_json(path, payload)

    def put_json(self, path, payload):
        return self.request("PUT", path, payload=payload)

    def download(self, path):
        body = self.request("GET", path, raw=True)
        if isinstance(body, str):
            return body
        return body.decode("utf-8", "replace")


def client_from_env(api_base=DEFAULT_API):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        raise TriageError("no token in GH_TOKEN or GITHUB_TOKEN")
    return GitHubClient(token, base=api_base)


# --------------------------------------------------------------------------
# Run and log discovery


def failed_jobs_of(client, repo, run_id):
    data = client.get_json("/repos/%s/actions/runs/%s/jobs?filter=latest&per_page=100" % (repo, run_id))
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return []
    failed = [
        job
        for job in jobs
        if isinstance(job, dict)
        and str(job.get("conclusion") or "").lower() in FAILED_CONCLUSIONS
    ]
    return failed


def first_failed_step(job):
    for step in job.get("steps") or []:
        if str(step.get("conclusion") or "").lower() in ("failure", "timed_out"):
            return step.get("name") or ""
    return ""


def verdict_from_run(client, repo, run_id):
    run = client.get_json("/repos/%s/actions/runs/%s" % (repo, run_id))
    if not isinstance(run, dict) or not run.get("id"):
        raise TriageError("run %s not found in %s" % (run_id, repo))
    jobs = failed_jobs_of(client, repo, run_id)
    if not jobs:
        raise TriageError("run %s has no failed job" % run_id)
    job = jobs[0]
    job_id = job.get("id")
    step = first_failed_step(job)
    log = ""
    errors = []
    for candidate in jobs:
        cid = candidate.get("id")
        if not cid:
            continue
        try:
            log = client.download("/repos/%s/actions/jobs/%s/logs" % (repo, cid))
            if log.strip():
                job = candidate
                job_id = cid
                step = first_failed_step(candidate)
                break
        except TriageError as error:
            errors.append(str(error))
    if not log.strip():
        raise TriageError("cannot read logs for run %s: %s" % (run_id, "; ".join(errors) or "empty log"))
    workflow_file = str(run.get("path") or "")
    verdict = make_verdict(
        repo,
        log,
        workflow=str(run.get("name") or workflow_file or "unknown"),
        job=str(job.get("name") or "unknown"),
        step=step or "unknown",
        head_sha=str(run.get("head_sha") or ""),
        run_url=str(run.get("html_url") or "https://github.com/%s/actions/runs/%s" % (repo, run_id)),
        run_id=int(run_id),
        run_attempt=int(run.get("run_attempt") or 1),
        workflow_file=workflow_file,
        job_id=job_id,
    )
    return verdict, run


# --------------------------------------------------------------------------
# Heal actions (only flake-timing, timeout, missing-tool)


def _jobs_block(lines):
    """Return (job_id, start, end) blocks under top-level jobs:."""
    starts = []
    jobs_line = None
    for index, line in enumerate(lines):
        if re.match(r"^jobs:\s*$", line):
            jobs_line = index
            continue
        if jobs_line is not None and index > jobs_line and re.match(r"^  [A-Za-z0-9_-]+:\s*$", line):
            starts.append((line.strip().rstrip(":"), index))
    blocks = []
    for pos, (job_id, start) in enumerate(starts):
        end = starts[pos + 1][1] if pos + 1 < len(starts) else len(lines)
        blocks.append((job_id, start, end))
    return blocks


def _find_job_block(text, job_name):
    lines = text.splitlines(keepends=True)
    blocks = _jobs_block(lines)
    if not blocks:
        return lines, None
    wanted = (job_name or "").strip().strip("'\"")
    for job_id, start, end in blocks:
        block = "".join(lines[start:end])
        name_match = re.search(r"(?m)^\s+name:\s*(.+?)\s*$", block)
        name = name_match.group(1).strip().strip("'\"") if name_match else job_id
        if name == wanted or job_id == wanted or name.lower() == wanted.lower():
            return lines, (job_id, start, end)
    return lines, None


def raise_job_timeout(text, job_name, delta=10, cap=60):
    """Raise only the named job timeout-minutes. Return (new_text, old, new, error)."""
    lines, block = _find_job_block(text, job_name)
    if block is None:
        return None, None, None, "job %r not found in the workflow file" % job_name
    job_id, start, end = block
    for index in range(start, end):
        match = re.match(r"^(\s+timeout-minutes:\s*)(\d+)(\s*(?:#.*)?\r?\n?)$", lines[index])
        if not match:
            continue
        old = int(match.group(2))
        if old >= cap:
            return None, old, None, "job %r already has timeout-minutes %d (maximum %d)" % (job_id, old, cap)
        new = min(cap, old + delta)
        lines[index] = match.group(1) + str(new) + match.group(3)
        return "".join(lines), old, new, ""
    return None, None, None, "job %r has no timeout-minutes to raise" % job_id


def add_install_step(text, job_name, install_command, step_label, failing_step=""):
    """Insert one install step before the failing step (or at setup start)."""
    lines, block = _find_job_block(text, job_name)
    if block is None:
        return None, "job %r not found in the workflow file" % job_name
    job_id, start, end = block
    insert_at = None
    indent = "        "
    steps_line = None
    for index in range(start, end):
        if re.match(r"^\s+steps:\s*$", lines[index]):
            steps_line = index
            step_spacing = len(lines[index]) - len(lines[index].lstrip(" "))
            indent = " " * (step_spacing + 2)
            break
    if steps_line is None:
        return None, "job %r has no steps list" % job_id
    if failing_step:
        step_re = re.compile(r"^(\s*)-\s+")
        starts = [i for i in range(steps_line + 1, end) if step_re.match(lines[i])]
        for index in starts:
            next_start = next((n for n in starts if n > index), end)
            chunk = "".join(lines[index:next_start])
            if failing_step in chunk:
                match = step_re.match(lines[index])
                indent = match.group(1)
                insert_at = index
                break
    if insert_at is None:
        insert_at = steps_line + 1
    step_lines = [
        "%s- name: Install %s\n" % (indent, step_label),
        "%s  run: %s\n" % (indent, install_command),
    ]
    new_lines = lines[:insert_at] + step_lines + lines[insert_at:]
    return "".join(new_lines), ""


def _slug(text):
    value = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return value[:40] or "job"


def open_workflow_pr(client, repo, workflow_file, branch, title, body, edit_fn):
    """Open a PR that applies edit_fn to the current default-branch workflow."""
    info = client.get_json("/repos/%s" % repo)
    default_branch = str(info.get("default_branch") or "main")
    ref = client.get_json("/repos/%s/git/ref/heads/%s" % (repo, urllib.parse.quote(default_branch, safe="")))
    base_sha = (ref.get("object") or {}).get("sha") if isinstance(ref, dict) else ""
    if not base_sha:
        raise TriageError("cannot read %s head for %s" % (default_branch, repo))
    path = workflow_file.lstrip("/")
    quoted_path = urllib.parse.quote(path, safe="/")
    content = client.get_json("/repos/%s/contents/%s?ref=%s" % (repo, quoted_path, urllib.parse.quote(default_branch, safe="")))
    if not isinstance(content, dict) or not content.get("sha") or "content" not in content:
        raise TriageError("cannot read %s from %s" % (path, repo))
    current = base64.b64decode(content.get("content") or "").decode("utf-8", "replace")
    new_text, edit_line = edit_fn(current)
    body = "\n".join(
        [PREFLIGHT_MARKER, "Failure triage heal for `%s`" % repo, ""]
        + body.splitlines()
        + ["change: %s" % edit_line, "", "This PR changes one job only and never pushes to main."]
    )
    client.post_json(
        "/repos/%s/git/refs" % repo,
        {"ref": "refs/heads/%s" % branch, "sha": base_sha},
    )
    client.put_json(
        "/repos/%s/contents/%s" % (repo, quoted_path),
        {
            "message": title,
            "content": base64.b64encode(new_text.encode("utf-8")).decode("ascii"),
            "branch": branch,
            "sha": content.get("sha"),
        },
    )
    pr = client.post_json(
        "/repos/%s/pulls" % repo,
        {"title": title, "head": branch, "base": default_branch, "body": body},
    )
    return str(pr.get("html_url") or pr.get("number") or branch)


def _pr_body(verdict):
    return "\n".join(verdict.lines())


def heal_verdict(verdict, client, run=None):
    """Return list of output lines for --heal. Never edits main directly."""
    if verdict.repo in FROZEN_REPOS:
        return ["heal skipped: %s is on the frozen list (open process-guard findings); brief only" % verdict.repo] + brief_lines(verdict)
    if verdict.cause_class not in HEALABLE:
        return brief_lines(verdict)
    if verdict.cause_class == "flake-timing":
        if not verdict.run_id:
            return ["heal skipped: a rerun needs --run-id"] + brief_lines(verdict)
        flake = verdict.flake
        if flake and flake.get("later_success_time"):
            return [
                "heal skipped: the flake ledger already records a later success (%s); no second rerun"
                % flake.get("later_success_time")
            ] + brief_lines(verdict)
        if verdict.run_attempt != 1:
            return ["heal skipped: run is attempt %d; only one rerun is allowed" % verdict.run_attempt] + brief_lines(verdict)
        client.post_json("/repos/%s/actions/runs/%s/rerun-failed-jobs" % (verdict.repo, verdict.run_id))
        return ["healed: rerun requested once for the failed jobs of run %s" % verdict.run_id]
    if verdict.cause_class == "timeout":
        if not verdict.workflow_file:
            return ["heal skipped: no workflow file path for this run"] + brief_lines(verdict)
        if not verdict.run_id:
            return ["heal skipped: a timeout PR needs --run-id"] + brief_lines(verdict)
        chosen = {}

        def edit_text(current):
            new_text, old, new, error = raise_job_timeout(current, verdict.job)
            if error:
                raise TriageError(error)
            chosen.update(old=old, new=new)
            return new_text, "job `%s` timeout-minutes %s -> %s (one job only)" % (verdict.job, old, new)

        branch = "failure-triage/run-%s-timeout-%s" % (verdict.run_id, _slug(verdict.job))
        title = "Failure triage: raise job `%s` timeout-minutes" % verdict.job
        try:
            url = open_workflow_pr(
                client, verdict.repo, verdict.workflow_file, branch, title, _pr_body(verdict), edit_text
            )
        except TriageError as error:
            return ["heal skipped: %s" % error] + brief_lines(verdict)
        return [
            "healed: opened pull request %s (job %s timeout-minutes %s -> %s)"
            % (url, verdict.job, chosen.get("old"), chosen.get("new"))
        ]
    # missing-tool
    if not verdict.workflow_file:
        return ["heal skipped: no workflow file path for this run"] + brief_lines(verdict)
    if not verdict.run_id:
        return ["heal skipped: a missing-tool PR needs --run-id"] + brief_lines(verdict)
    tool = tool_name([(verdict.evidence_number, verdict.evidence_line)])
    command, package = install_step_for(tool)
    if not command:
        return ["heal skipped: no recorded install step for tool %r" % tool] + brief_lines(verdict)

    def edit_text(current):
        new_text, error = add_install_step(current, verdict.job, command, package, verdict.step)
        if error:
            raise TriageError(error)
        return new_text, "add step `%s` to job `%s`" % (command, verdict.job)

    branch = "failure-triage/run-%s-tool-%s" % (verdict.run_id, _slug(package))
    title = "Failure triage: install %s for job `%s`" % (package, verdict.job)
    try:
        url = open_workflow_pr(
            client, verdict.repo, verdict.workflow_file, branch, title, _pr_body(verdict), edit_text
        )
    except TriageError as error:
        return ["heal skipped: %s" % error] + brief_lines(verdict)
    return ["healed: opened pull request %s (installed %s in job %s)" % (url, package, verdict.job)]


# --------------------------------------------------------------------------
# Preflight for pull requests


def verdict_from_run_summary(client, repo, run):
    run_id = run.get("id")
    verdict, _run = verdict_from_run(client, repo, run_id)
    return verdict


def preflight_comment_body(verdicts, head_sha):
    lines = [
        PREFLIGHT_MARKER,
        "## Failure triage preflight",
        "",
        "Prediction for `%s` before merge (watch-only; not a required check):" % head_sha[:12],
        "",
    ]
    for verdict in verdicts:
        lines.extend("```")
        lines.extend(verdict.lines())
        lines.append("```")
    lines.append("")
    lines.append("Heal only runs by hand; this comment changes no file and no branch.")
    return "\n".join(lines)


def existing_preflight_comment(client, repo, pr_number):
    url = "/repos/%s/issues/%s/comments?per_page=100" % (repo, pr_number)
    data = client.get_json(url)
    comments = data if isinstance(data, list) else []
    for comment in comments:
        if isinstance(comment, dict) and PREFLIGHT_MARKER in str(comment.get("body") or ""):
            return comment.get("html_url") or str(comment.get("id") or "found")
    return ""


def run_preflight(args, client=None):
    repo = args.repo
    if not repo or not REPO_RE.match(repo):
        raise TriageError("--repo must be owner/name")
    if not args.branch or not args.head_sha:
        raise TriageError("--preflight needs --branch and --head-sha")
    if client is None:
        client = client_from_env(args.api_base)
    query = urllib.parse.urlencode({"head_sha": args.head_sha, "per_page": 100})
    data = client.get_json("/repos/%s/actions/runs?%s" % (repo, query))
    runs = data.get("workflow_runs") if isinstance(data, dict) else []
    failed = []
    for run in runs or []:
        if not isinstance(run, dict):
            continue
        if str(run.get("status") or "") != "completed":
            continue
        if str(run.get("conclusion") or "").lower() not in FAILED_CONCLUSIONS:
            continue
        if str(run.get("head_sha") or "") != str(args.head_sha):
            continue
        if args.current_run_id and str(run.get("id")) == str(args.current_run_id):
            continue
        failed.append(run)
    if not failed:
        print("preflight: no failed runs on %s for %s" % (args.head_sha[:12], args.branch))
        return 0
    verdicts = []
    errors = []
    for run in failed[:MAX_LOGS_PER_RUN]:
        try:
            verdicts.append(verdict_from_run_summary(client, repo, run))
        except TriageError as error:
            errors.append("%s: %s" % (run.get("id"), error))
    if not verdicts:
        print("preflight: failed runs found but no log could be read: %s" % "; ".join(errors))
        return 0
    print("preflight prediction for %s (%s):" % (args.branch, args.head_sha[:12]))
    for verdict in verdicts:
        for line in verdict.lines():
            print("  " + line)
        print("")
    if args.comment:
        if not args.pr_number:
            print("preflight comment skipped: --pr-number is missing")
            return 0
        existing = existing_preflight_comment(client, repo, args.pr_number)
        if existing:
            print("preflight comment already posted (%s); not duplicated" % existing)
            return 0
        body = preflight_comment_body(verdicts, args.head_sha)
        result = client.post("/repos/%s/issues/%s/comments" % (repo, args.pr_number), {"body": body})
        posted = result.get("html_url") if isinstance(result, dict) else None
        print("preflight comment posted: %s" % (posted or args.pr_number))
    return 0


# --------------------------------------------------------------------------
# Runtime check for the live site


def _curl_get_via_ip(host, path, ip, timeout=20):
    url = "https://%s%s" % (host, path)
    command = [
        "curl", "-sS", "--max-time", str(timeout),
        "--resolve", "%s:443:%s" % (host, ip),
        "-w", "\n%{http_code}", url,
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout + 5)
    except subprocess.TimeoutExpired:
        raise TimeoutError("curl timed out")
    if proc.returncode == 28:
        raise TimeoutError("curl timed out")
    if proc.returncode != 0:
        raise OSError(proc.stderr.strip()[:160] or "curl failed")
    body, _sep, code = proc.stdout.rpartition("\n")
    try:
        status = int(code.strip())
    except ValueError:
        raise OSError("curl returned no status code")
    return status, body


def fetch_url(url, timeout=20, ip=RUNTIME_FALLBACK_IP):
    """GET a live URL; return (status, body). Raise TimeoutError on timeout."""
    parsed = urllib.parse.urlparse(url)
    request = urllib.request.Request(
        url, headers={"User-Agent": "failure-triage", "Accept": "text/html,*/*"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace") if hasattr(error, "read") else ""
        return error.code, body
    except urllib.error.URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)) or "timed out" in str(error.reason).lower():
            raise TimeoutError(str(error.reason))
        if isinstance(error.reason, socket.gaierror) or "name or service not known" in str(error.reason).lower():
            return _curl_get_via_ip(parsed.hostname or "vacuainterval.com", parsed.path or "/", ip, timeout)
        return _curl_get_via_ip(parsed.hostname or "vacuainterval.com", parsed.path or "/", ip, timeout)
    except (TimeoutError, socket.timeout) as error:
        raise TimeoutError(str(error))


def runtime_failure_verdict(url, check, detail, cls="real-code", k_entry="K-47", plan=""):
    evidence = "%s %s" % (check, detail)
    if not plan:
        if cls == "timeout":
            plan = "fix brief for the fix chat: the live check timed out; check the site and its host, then rerun the runtime job."
        elif cls == "data-or-db":
            plan = "fix brief for the fix chat: the live page no longer shows the expected price data; fix the site data on a branch and rerun the runtime job (never edit vacua-site from this repo)."
        else:
            plan = "fix brief for the fix chat: restore the live route or response on a branch of the site repo, then rerun the runtime job (never edit vacua-site from this repo)."
    verdict = Verdict(
        repo="KingVacua/vacua-site",
        workflow="runtime check",
        job="live site",
        step=url,
        head_sha="live",
        run_url=url,
        cause_class=cls,
        k_entry=k_entry,
        evidence_number=None,
        evidence_line=evidence,
        matched_classes={cls},
        flake=None,
        plan=plan,
        run_id=None,
        run_attempt=1,
        workflow_file="",
        job_id=None,
        missing_setting="",
    )
    return verdict


CONSTRUCTION_MARKER = "under construction"
CONSTRUCTION_ENV_VALUES = frozenset({"1", "true", "yes", "on"})


def _construction_marker(body):
    return CONSTRUCTION_MARKER in str(body or "").lower()


def _runtime_construction(fetch, base, construction=None, environ=None):
    """Return True when the live site is closed for construction.

    Uses an explicit value when given, then VACUA_CONSTRUCTION from the
    environment, and otherwise reads the live root response: a 503 that names
    the construction screen means construction is on. A timeout or any other
    response means the full live checks run.
    """
    if construction is not None:
        return bool(construction)
    source = os.environ if environ is None else environ
    raw = str(source.get("VACUA_CONSTRUCTION", "")).strip().lower()
    if raw:
        return raw in CONSTRUCTION_ENV_VALUES
    try:
        status, body = fetch(base + "/")
    except Exception:
        return False
    return status == 503 and _construction_marker(body)


def check_runtime(fetch=None, base=DEFAULT_BASE_URL, print_lines=True, construction=None, environ=None):
    """Return (exit_code, result lines). Checks root, /pricing and /fix-log.

    While construction mode is on, the three closed public routes must answer
    503 with the construction screen. After cutover they must answer 200, and
    /pricing must still carry the expected price.
    """
    fetch = fetch or fetch_url
    base = base.rstrip("/")
    results = []
    under_construction = _runtime_construction(fetch, base, construction, environ)
    if under_construction:
        closed = lambda status, body: status == 503 and _construction_marker(body)
        checks = (
            ("root", base + "/", closed, "503 under construction"),
            ("pricing", base + "/pricing", closed, "503 under construction"),
            ("fix-log", base + "/fix-log", closed, "503 under construction"),
        )
    else:
        checks = (
            ("root", base + "/", lambda status, body: status == 200, "200"),
            ("pricing", base + "/pricing", lambda status, body: status == 200 and "$9.77" in str(body), "200 with $9.77"),
            ("fix-log", base + "/fix-log", lambda status, body: status == 200, "200"),
        )
    failed = False
    for name, url, ok_fn, expected in checks:
        try:
            status, body = fetch(url)
            error = ""
        except TimeoutError as exc:
            status, body, error = None, "", "timed out: %s" % redact(str(exc)[:160])
        except Exception as exc:  # network error is a failed check, not a crash
            status, body, error = None, "", "request error: %s" % redact(str(exc)[:160])
        if error:
            failed = True
            line = "FAIL %s: %s" % (url, error)
            results.append(line)
            cls, k_entry = ("timeout", "K-86") if error.startswith("timed out") else ("unknown", "none")
            verdict = runtime_failure_verdict(url, name, error, cls, k_entry)
            results.extend("  " + item for item in verdict.lines() if item.startswith(("class:", "cause:", "evidence:", "plan:")))
            continue
        if ok_fn(status, body):
            if under_construction:
                extra = " under construction"
            else:
                extra = " with $9.77" if name == "pricing" and "$9.77" in body else ""
            results.append("PASS %s: status %s%s" % (url, status, extra))
            continue
        failed = True
        if not under_construction and name == "pricing" and status == 200 and "$9.77" not in body:
            results.append("FAIL %s: status 200 but the body has no $9.77" % url)
            verdict = runtime_failure_verdict(url, name, "returned HTTP 200 but the body has no $9.77", "data-or-db", "K-81")
        elif status is None:
            results.append("FAIL %s: no status code" % url)
            verdict = runtime_failure_verdict(url, name, "returned no status code", "unknown", "none")
        else:
            results.append("FAIL %s: status %s (expected %s)" % (url, status, expected))
            verdict = runtime_failure_verdict(
                url, name, "returned HTTP %s (expected %s)" % (status, expected)
            )
        results.extend("  " + item for item in verdict.lines() if item.startswith(("class:", "cause:", "evidence:", "plan:")))
    if print_lines:
        for line in results:
            print(line)
    return (1 if failed else 0), results


# --------------------------------------------------------------------------
# CLI


def build_parser():
    parser = argparse.ArgumentParser(description="Classify a failed run, heal safe cases, or check the live site (P97, K-106).")
    parser.add_argument("--repo", help="owner/name of the repository")
    parser.add_argument("--run-id", type=int, help="GitHub Actions run id")
    parser.add_argument("--log-file", help="read a saved job log file instead of the API")
    parser.add_argument("--workflow", default="", help="workflow name for a log file")
    parser.add_argument("--job", default="", help="job name for a log file")
    parser.add_argument("--step", default="", help="step name for a log file")
    parser.add_argument("--head-sha", default="", help="head SHA for a log file or preflight")
    parser.add_argument("--run-url", default="", help="run URL for a log file")
    parser.add_argument("--workflow-file", default="", help="workflow path for a log file")
    parser.add_argument("--heal", action="store_true", help="heal the three safe classes or write the fix brief")
    parser.add_argument("--preflight", action="store_true", help="classify failed runs on a pull request's last commit")
    parser.add_argument("--branch", default="", help="pull request branch for preflight")
    parser.add_argument("--pr-number", type=int, help="pull request number for the preflight comment")
    parser.add_argument("--comment", action="store_true", help="post the preflight verdict on the pull request once")
    parser.add_argument("--current-run-id", default="", help="skip this run id during preflight")
    parser.add_argument("--runtime", action="store_true", help="check the live site and classify a broken response")
    parser.add_argument("--api-base", default=os.environ.get("FAILURE_TRIAGE_API", DEFAULT_API))
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    return parser


def run_report(args, client=None):
    if not args.repo or not REPO_RE.match(args.repo):
        raise TriageError("--repo must be owner/name")
    if args.log_file:
        try:
            with open(args.log_file, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError as error:
            raise TriageError("cannot read log file: %s" % error)
        run_url = args.run_url
        if not run_url and args.run_id:
            run_url = "https://github.com/%s/actions/runs/%s" % (args.repo, args.run_id)
        verdict = make_verdict(
            args.repo,
            text,
            workflow=args.workflow,
            job=args.job,
            step=args.step,
            head_sha=args.head_sha,
            run_url=run_url,
            run_id=args.run_id,
            workflow_file=args.workflow_file,
        )
        if args.heal:
            if client is None:
                client = client_from_env(args.api_base)
            for line in heal_verdict(verdict, client):
                print(line)
            return 0
        for line in verdict.lines():
            print(line)
        return 0
    if not args.run_id:
        raise TriageError("provide --run-id or --log-file")
    if client is None:
        client = client_from_env(args.api_base)
    verdict, run = verdict_from_run(client, args.repo, args.run_id)
    if args.heal:
        for line in heal_verdict(verdict, client, run):
            print(line)
        return 0
    for line in verdict.lines():
        print(line)
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.runtime:
            code, _results = check_runtime(base=args.base_url)
            return code
        if args.preflight:
            return run_preflight(args)
        if args.heal:
            return run_report(args, client_from_env(args.api_base))
        return run_report(args)
    except TriageError as error:
        print("error: %s" % error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 2


if __name__ == "__main__":
    sys.exit(main())
