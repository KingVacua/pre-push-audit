#!/usr/bin/env python3
"""Run one public repository inside the customer code sandbox room.

The room clones the repository at one pinned commit into a fresh temporary
folder and reads it with no write token. It records a fixed list of checks in
order: inventory, the existing workflow audit, a pip-audit dependency audit
when a Python requirements file exists, and a Python build and test attempt.
Every step has a time limit; a step that hangs becomes a finding and the later
steps still run. A fixed list of scenarios also runs and records whether each
one ran, what happened, and its report class.

It writes two files:

    private.json   the full map: inventory, steps, scenarios and every finding.
    customer.md    only the front: at most the two heaviest items, each with
                   where it starts and why it costs time. It never prints a
                   full issue count.

The report classes are the words in services/report-policy.md: root,
connections, gaps, errors, erroneous matters, malicious data, viruses and
third-party.

Usage:
    python3 scripts/customer_sandbox.py --repository owner/repo --commit <sha>

The default output folder is customers/<slug>/reports/. Pass --out-dir to
write somewhere else.

Plain Python 3. No third-party packages are imported here; pip-audit runs as a
separate command that the workflow installs before the sandbox step.

"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import intelligent_defusion
import product_protections

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_WALL_SECONDS = 1200
DEFAULT_STEP_SECONDS = 300
DEFAULT_CUSTOMERS_DIR = "customers"
DEFAULT_ALLOWLIST_PATH = os.path.join(ROOT, "config", "customer-sandbox-allowlist.json")
MAX_INVENTORY_FILES = 2000
MAX_SCAN_BYTES = 1024 * 1024

CLASSES = (
    "root",
    "connections",
    "gaps",
    "errors",
    "erroneous matters",
    "malicious data",
    "viruses",
    "third-party",
)

SCENARIOS = (
    {"id": "missing_config", "name": "missing config", "class": "gaps"},
    {"id": "corrupt_config", "name": "corrupt config", "class": "erroneous matters"},
    {"id": "empty_secrets", "name": "empty secrets", "class": "gaps"},
    {"id": "network_blocked", "name": "network blocked", "class": "connections"},
    {"id": "registry_unreachable", "name": "registry unreachable", "class": "third-party"},
    {"id": "step_fails_halfway", "name": "a step that fails halfway", "class": "errors"},
    {"id": "cancelled_job", "name": "a cancelled job", "class": "errors"},
    {"id": "fork_pull_request", "name": "a fork pull request", "class": "malicious data"},
    {"id": "schedule", "name": "a schedule", "class": "root"},
    {"id": "manual_run", "name": "a manual run", "class": "root"},
)

SECRET_PATTERNS = (
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("github-fine-grained-token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    (
        "generic-secret",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password)\s*[:=]\s*[\"'][^\"']{8,}[\"']"
        ),
    ),
)

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
}

BUILD_FILE_NAMES = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "Pipfile",
    "poetry.lock",
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Makefile",
    "Dockerfile",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "Gemfile",
    "composer.json",
}

MANIFEST_NAMES = {
    "pyproject.toml",
    "setup.py",
    "Pipfile",
    "poetry.lock",
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "go.mod",
    "Cargo.toml",
    "Gemfile",
    "composer.json",
}

EXTENSIONS = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".java": "Java",
    ".php": "PHP",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cs": "C#",
    ".sh": "Shell",
}

REPO_PART = re.compile(r"^[A-Za-z0-9._-]+$")
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")

NETWORK_ALLOW = {
    "preflight": ["api.github.com"],
    "clone": ["github.com"],
    "inventory": [],
    "workflow_audit": [],
    "dependency_audit": ["pypi.org", "files.pythonhosted.org", "api.osv.dev"],
    "build_test_install": ["pypi.org", "files.pythonhosted.org"],
    "build_test_local": [],
    "scenarios": [],
}


class SandboxError(RuntimeError):
    """The room could not start or the inputs are wrong."""


class Clock:
    """Wall-clock limit for one room."""

    def __init__(self, wall_seconds):
        self.wall_seconds = max(1.0, float(wall_seconds))
        self.started = time.monotonic()

    def remaining(self):
        return max(0.0, self.wall_seconds - (time.monotonic() - self.started))

    def timeout_for(self, step_seconds):
        return max(0.1, min(float(step_seconds), self.remaining() or 0.1))


def parse_repository(value):
    """Return (owner, name) for an `owner/name` value, or raise ValueError."""
    text = str(value or "").strip().strip("/")
    parts = text.split("/")
    if len(parts) != 2 or not all(parts):
        raise ValueError("repository must be written as owner/repo")
    owner, name = parts
    if not REPO_PART.fullmatch(owner) or not REPO_PART.fullmatch(name):
        raise ValueError("repository must be written as owner/repo")
    if owner in (".", "..") or name in (".", ".."):
        raise ValueError("repository must be written as owner/repo")
    return owner, name


def parse_commit(value):
    """Return a full 40-character commit SHA, or raise ValueError."""
    text = str(value or "").strip()
    if not COMMIT_RE.fullmatch(text):
        raise ValueError("commit must be a full 40-character commit SHA")
    return text.lower()


def repository_slug(value):
    """A safe folder name for one repository, such as KingVacua-apollyon-core."""
    owner, name = parse_repository(value)
    return "%s-%s" % (owner, name)


def default_report_dir(value, customers_dir=DEFAULT_CUSTOMERS_DIR):
    """The customer report folder customers/<slug>/reports/."""
    return os.path.join(customers_dir, repository_slug(value), "reports")


def load_allowlist(path=None):
    """Read the fixed repository allowlist; every entry must be owner/repo."""
    allowlist_path = path or DEFAULT_ALLOWLIST_PATH
    try:
        with open(allowlist_path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except OSError as error:
        raise SandboxError("Refused: sandbox allowlist could not be read: %s" % allowlist_path) from error
    except ValueError as error:
        raise SandboxError("Refused: sandbox allowlist is not valid JSON: %s" % allowlist_path) from error
    entries = payload.get("repositories") if isinstance(payload, dict) else None
    if not isinstance(entries, list) or not entries:
        raise SandboxError("Refused: sandbox allowlist has no repositories: %s" % allowlist_path)
    allowed = set()
    for item in entries:
        try:
            owner, name = parse_repository(item)
        except ValueError as error:
            raise SandboxError("Refused: sandbox allowlist has a bad repository: %r" % (item,)) from error
        allowed.add(("%s/%s" % (owner, name)).lower())
    return allowed


def fetch_repository_visibility(repo):
    """Return public or private for one repository, using no token."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    url = "https://api.github.com/repos/%s" % urllib.parse.quote(full_name, safe="/")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "kingvacua-customer-sandbox",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return "private"
        raise SandboxError(
            "Refused: could not check whether %s is public (HTTP %d)." % (full_name, error.code)
        ) from error
    except Exception as error:  # noqa: BLE001 - keep the refusal message clear
        raise SandboxError(
            "Refused: could not check whether %s is public: %s" % (full_name, error)
        ) from error
    if not isinstance(payload, dict):
        raise SandboxError("Refused: could not confirm that %s is public." % full_name)
    return "private" if payload.get("private") else "public"


def check_repository_allowed(repo, allowlist, visibility_lookup=None):
    """Refuse a private repository or a repository not on the fixed allowlist."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    lookup = visibility_lookup or fetch_repository_visibility
    state = lookup(full_name)
    if state == "private":
        raise SandboxError(
            "Refused: %s is private or not public. The sandbox room accepts public repositories only."
            % full_name
        )
    if state != "public":
        raise SandboxError(
            "Refused: %s could not be confirmed as public. The sandbox room accepts public repositories only."
            % full_name
        )
    if full_name.lower() not in allowlist:
        raise SandboxError(
            "Refused: %s is not on the sandbox allowlist. Add it to config/customer-sandbox-allowlist.json first."
            % full_name
        )
    return full_name


def make_finding(source, category, title, where, why_cost, detail="", weight=50, **extra):
    """Return one finding with a report-policy class and a private weight."""
    if category not in CLASSES:
        raise ValueError("finding class must be one of %s" % ", ".join(CLASSES))
    finding = {
        "source": source,
        "class": category,
        "title": str(title),
        "where": str(where),
        "why_cost": str(why_cost),
        "detail": str(detail),
        "first_step": "Start at this place first and prove the smallest safe fix inside the room.",
        "weight": int(weight),
    }
    finding.update(extra)
    return finding


def timeout_finding(stage, seconds):
    """A hang is a finding, never a silent stop."""
    return make_finding(
        stage,
        "errors",
        "hangs past the limit",
        stage,
        "The step used the whole step window and hid the steps after it.",
        "%s hangs past the limit of %s seconds; the process group was stopped and the rest continued."
        % (stage, seconds),
        weight=100,
    )


def _step_env(network_allowed, extra=None):
    """Build a clean child environment with no token and a clear network mode."""
    env = os.environ.copy()
    for key in (
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "ACTIONS_RUNTIME_TOKEN",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "ACTIONS_ID_TOKEN_REQUEST_URL",
        "SSH_AUTH_SOCK",
        "GIT_ASKPASS",
    ):
        env.pop(key, None)
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PIP_NO_INPUT": "1",
        }
    )
    if network_allowed:
        env.pop("PIP_NO_INDEX", None)
    else:
        blocked = "http://127.0.0.1:9"
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env[key] = blocked
        env["NO_PROXY"] = ""
        env["no_proxy"] = ""
        env["PIP_NO_INDEX"] = "1"
    env.update(intelligent_defusion.browser_isolation_env())
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    return env


def run_limited_command(command, cwd, timeout_seconds, env=None):
    """Run one command and stop its whole process group at the time limit."""
    try:
        process = subprocess.Popen(
            list(command),
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as error:
        return {
            "returncode": None,
            "timed_out": False,
            "stdout": "",
            "stderr": str(error),
            "launch_error": str(error),
        }
    try:
        stdout, stderr = process.communicate(timeout=max(0.05, float(timeout_seconds)))
        return {
            "returncode": process.returncode,
            "timed_out": False,
            "stdout": stdout or "",
            "stderr": stderr or "",
        }
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            stdout, stderr = process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            stdout, stderr = process.communicate()
        return {
            "returncode": None,
            "timed_out": True,
            "stdout": stdout or "",
            "stderr": stderr or "",
        }


def clone_pinned(repo, commit, root, clock, step_seconds):
    """Clone one public repo into a fresh temp folder at the pinned commit."""
    destination = os.path.join(root, "repo")
    env = _step_env(True)
    commands = [
        ("git init", ["git", "init", "--quiet", destination]),
        ("git remote add", ["git", "-C", destination, "remote", "add", "origin", "https://github.com/%s.git" % repo]),
        (
            "git fetch",
            [
                "git",
                "-c",
                "credential.helper=",
                "-C",
                destination,
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "origin",
                commit,
            ],
        ),
        ("git checkout", ["git", "-C", destination, "checkout", "--quiet", "--detach", "FETCH_HEAD"]),
    ]
    for label, command in commands:
        result = run_limited_command(command, root, clock.timeout_for(step_seconds), env)
        if result["timed_out"]:
            raise SandboxError("clone step %s hangs past the limit" % label)
        if result.get("launch_error") or result["returncode"] != 0:
            reason = (result.get("stderr") or result.get("launch_error") or "no detail").strip().splitlines()
            raise SandboxError("clone step %s failed: %s" % (label, reason[0] if reason else "unknown error"))
    verify = run_limited_command(
        ["git", "-C", destination, "rev-parse", "HEAD"],
        root,
        clock.timeout_for(step_seconds),
        env,
    )
    if verify["timed_out"] or (verify["stdout"] or "").strip().lower() != commit:
        raise SandboxError("cloned commit does not match the pinned commit")
    return destination


def _read_small_text(path):
    try:
        if os.path.getsize(path) > MAX_SCAN_BYTES:
            return None
        with open(path, "rb") as handle:
            raw = handle.read()
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8", errors="ignore")
    except OSError:
        return None


def inventory_checkout(checkout):
    """Read stack, build files, workflows, manifests and secret-shaped strings."""
    languages = set()
    build_files = []
    workflows = []
    dependency_manifests = []
    python_requirements = []
    secret_hits = []
    scanned_files = 0
    truncated = False
    root = os.path.abspath(checkout)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS)
        for name in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if rel.startswith("../") or rel == "..":
                continue
            scanned_files += 1
            if scanned_files > MAX_INVENTORY_FILES:
                truncated = True
                break
            if name in BUILD_FILE_NAMES or (name.startswith("requirements") and name.endswith(".txt")):
                build_files.append(rel)
            if name.startswith("requirements") and name.endswith(".txt"):
                dependency_manifests.append(rel)
                python_requirements.append(rel)
            elif name in MANIFEST_NAMES:
                dependency_manifests.append(rel)
            if rel.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")):
                workflows.append(rel)
            extension = os.path.splitext(name)[1].lower()
            if extension in EXTENSIONS:
                languages.add(EXTENSIONS[extension])
            if extension == ".py":
                languages.add("Python")
            text = _read_small_text(os.path.join(dirpath, name))
            if text is None:
                continue
            for label, pattern in SECRET_PATTERNS:
                for match in pattern.finditer(text):
                    line_number = text.count("\n", 0, match.start()) + 1
                    secret_hits.append(
                        {"path": rel, "line": line_number, "kind": label, "redacted": True}
                    )
                    if len(secret_hits) >= 50:
                        truncated = True
                        break
                if len(secret_hits) >= 50:
                    break
            if len(secret_hits) >= 50:
                break
        if truncated:
            break

    stack = []
    if "Python" in languages or python_requirements or any(
        name in build_files for name in ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "poetry.lock")
    ):
        stack.append("Python")
    if "package.json" in {os.path.basename(item) for item in build_files} or languages & {"JavaScript", "TypeScript"}:
        stack.append("Node.js")
    for language in ("Go", "Rust", "Ruby", "Java", "PHP", "C", "C++", "C#"):
        if language in languages:
            stack.append(language)
    if not stack:
        stack.append("Unknown")
    return {
        "stack": stack,
        "languages": sorted(languages),
        "build_files": sorted(build_files),
        "workflows": sorted(workflows),
        "dependency_manifests": sorted(dependency_manifests),
        "python_requirements": sorted(python_requirements),
        "secret_shaped_strings": secret_hits,
        "scanned_files": min(scanned_files, MAX_INVENTORY_FILES),
        "truncated": truncated,
    }


def inventory_step(inventory):
    findings = []
    for hit in inventory.get("secret_shaped_strings", []):
        findings.append(
            make_finding(
                "inventory",
                "malicious data",
                "Secret-shaped string in %s" % hit["path"],
                "%s:%d" % (hit["path"], hit["line"]),
                "A committed secret can force a key rotation and block release.",
                "Pattern %s matched; the value is redacted and stays private." % hit["kind"],
                weight=95,
            )
        )
    what = "Inventory found stack %s, %d workflow file(s), %d build file(s), %d manifest(s) and %d secret-shaped string(s)." % (
        ", ".join(inventory["stack"]),
        len(inventory["workflows"]),
        len(inventory["build_files"]),
        len(inventory["dependency_manifests"]),
        len(inventory["secret_shaped_strings"]),
    )
    return {
        "name": "inventory",
        "ran": True,
        "status": "ran",
        "what_happened": what,
        "findings": findings,
    }


def audit_workflows(checkout, repo, clock, step_seconds):
    """Run the existing workflow audit script in the checkout."""
    script = os.path.join(ROOT, "scripts", "check_workflows.py")
    result = run_limited_command(
        [sys.executable, script, checkout, "--repo-name", repo],
        checkout,
        clock.timeout_for(step_seconds),
        _step_env(False),
    )
    if result["timed_out"]:
        finding = timeout_finding("workflow_audit", step_seconds)
        return {
            "name": "workflow_audit",
            "ran": True,
            "status": "timeout",
            "what_happened": "The workflow audit hangs past the limit; stopped and continued.",
            "findings": [finding],
        }
    findings = []
    for line in (result["stdout"] or "").splitlines():
        match = re.match(
            r"^(?P<where>.+):(?P<line>\d+): (?P<rule>P\d+(?:-P\d+)?) (?P<message>.+)$",
            line.strip(),
        )
        if not match:
            continue
        rule = match.group("rule")
        category = "third-party" if rule in ("P2", "P3") else ("gaps" if rule == "P9" else "errors")
        message = match.group("message")
        findings.append(
            make_finding(
                "workflow_audit",
                category,
                "Workflow issue: %s" % message[:110],
                "%s:%s" % (match.group("where"), match.group("line")),
                "This workflow issue can fail a check or leave a gap before release.",
                "%s %s" % (rule, message),
                weight=55,
            )
        )
    if result["returncode"] not in (0, 1) or (result["returncode"] == 1 and not findings):
        error_text = (result.get("stderr") or result.get("stdout") or "unknown error").strip().splitlines()
        detail = error_text[0] if error_text else "unknown error"
        findings.append(
            make_finding(
                "workflow_audit",
                "errors",
                "Workflow audit could not finish",
                "repo root",
                "An incomplete workflow audit hides later workflow faults.",
                detail,
                weight=60,
            )
        )
    status = "ran" if result["returncode"] in (0, 1) else "failed"
    what = "Workflow audit finished with %d finding(s)." % len(findings)
    if findings and result["returncode"] == 0:
        what = "Workflow audit failed with %d finding(s)." % len(findings)
    return {
        "name": "workflow_audit",
        "ran": True,
        "status": status,
        "what_happened": what,
        "findings": findings,
    }


def audit_dependencies(checkout, inventory, clock, step_seconds, pip_audit_command=None):
    """Run pip-audit on each Python requirements manifest, bounded by the limits."""
    requirements = inventory.get("python_requirements") or []
    if not requirements:
        manifests = inventory.get("dependency_manifests") or []
        if manifests:
            detail = (
                "No Python requirements file is present for pip-audit; detected manifest(s): %s."
                % ", ".join(manifests[:10])
            )
            title = "Dependency audit not available for this stack"
        else:
            detail = "No dependency manifest was found, so pip-audit had nothing to read."
            title = "Dependency audit not run: no manifest"
        finding = make_finding(
            "dependency_audit",
            "gaps",
            title,
            "repo root",
            "Known dependency problems stay unmeasured without a pip-audit manifest.",
            detail,
            weight=45,
        )
        return {
            "name": "dependency_audit",
            "ran": False,
            "status": "not_run",
            "what_happened": detail,
            "findings": [finding],
        }

    base = list(pip_audit_command) if pip_audit_command else [sys.executable, "-m", "pip_audit"]
    findings = []
    summaries = []
    status = "ran"
    for requirement in requirements:
        result = run_limited_command(
            base + ["-r", requirement, "--format", "json", "--progress-spinner", "off"],
            checkout,
            clock.timeout_for(step_seconds),
            _step_env(True),
        )
        if result["timed_out"]:
            findings.append(timeout_finding("dependency_audit", step_seconds))
            status = "timeout"
            summaries.append("%s hangs past the limit" % requirement)
            continue
        payload = None
        try:
            payload = json.loads(result["stdout"] or "")
        except ValueError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("dependencies"), list):
            checked = 0
            vulns_seen = 0
            for dependency in payload["dependencies"]:
                if not isinstance(dependency, dict):
                    continue
                checked += 1
                name = str(dependency.get("name") or "dependency")
                version = str(dependency.get("version") or "unknown")
                for vuln in dependency.get("vulns") or []:
                    if not isinstance(vuln, dict):
                        continue
                    vulns_seen += 1
                    vuln_id = str(vuln.get("id") or "vulnerability")
                    fixes = vuln.get("fix_versions") or []
                    fix_text = ", ".join(str(item) for item in fixes) if fixes else "no fixed version listed"
                    findings.append(
                        make_finding(
                            "dependency_audit",
                            "third-party",
                            "Known vulnerability in %s %s" % (name, version),
                            "%s:1" % requirement,
                            "A vulnerable dependency can force an upgrade and a full retest before release.",
                            "%s; fixed in %s" % (vuln_id, fix_text),
                            weight=85,
                        )
                    )
            summaries.append("%s: %d dependencies, %d vulnerability(ies)" % (requirement, checked, vulns_seen))
            if result["returncode"] not in (0, 1):
                status = "failed"
            continue
        error_text = (result.get("stderr") or result.get("stdout") or "unknown error").strip().splitlines()
        detail = error_text[0] if error_text else "unknown error"
        if "No module named pip_audit" in detail or "No module named 'pip_audit'" in detail:
            title = "pip-audit is not installed"
            category = "gaps"
            weight = 70
        else:
            title = "Dependency audit failed for %s" % requirement
            category = "errors"
            weight = 65
        findings.append(
            make_finding(
                "dependency_audit",
                category,
                title,
                "%s:1" % requirement,
                "Dependency risk stays unknown when pip-audit cannot finish.",
                detail,
                weight=weight,
            )
        )
        status = "failed"
        summaries.append("%s: %s" % (requirement, title))
    return {
        "name": "dependency_audit",
        "ran": True,
        "status": status,
        "what_happened": "; ".join(summaries),
        "findings": findings,
    }


def _test_command(work):
    test_files = []
    for dirpath, dirnames, filenames in os.walk(work):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS)
        for name in filenames:
            if name.startswith("test_") and name.endswith(".py"):
                test_files.append(os.path.relpath(os.path.join(dirpath, name), work).replace(os.sep, "/"))
    if not test_files:
        return None
    has_tests_dir = os.path.isdir(os.path.join(work, "tests"))
    unittest_used = False
    for relative in test_files:
        text = _read_small_text(os.path.join(work, relative))
        if text and "unittest" in text:
            unittest_used = True
            break
    if unittest_used:
        command = [sys.executable, "-m", "unittest", "discover"]
        if has_tests_dir:
            command += ["-s", "tests"]
        return command
    if importlib.util.find_spec("pytest"):
        return [sys.executable, "-m", "pytest", "-q"]
    command = [sys.executable, "-m", "unittest", "discover"]
    if has_tests_dir:
        command += ["-s", "tests"]
    return command


def attempt_build_test(checkout, inventory, clock, step_seconds, work_root):
    """Build and test a clean copy when a supported project is detected."""
    stack = inventory.get("stack") or ["Unknown"]
    if "Python" not in stack:
        label = ", ".join(stack)
        detail = (
            "Build and test are out of scope for detected stack %s; Python is supported today."
            % label
        )
        finding = make_finding(
            "build_test",
            "gaps",
            "Build and test out of scope for %s" % label,
            "repo root",
            "The build and test result is unknown until this stack is supported.",
            detail,
            weight=50,
        )
        return {
            "name": "build_test",
            "ran": False,
            "status": "out_of_scope",
            "what_happened": detail,
            "findings": [finding],
        }

    work = os.path.join(work_root, "work")
    shutil.copytree(
        checkout,
        work,
        ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "venv", "__pycache__"),
    )
    findings = []
    summary = []
    status = "ran"
    requirements = inventory.get("python_requirements") or []
    install_target = "requirements.txt" if "requirements.txt" in requirements else (requirements[0] if requirements else "")
    if install_target:
        result = run_limited_command(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--quiet",
                "--disable-pip-version-check",
                "--no-input",
                "-r",
                install_target,
            ],
            work,
            clock.timeout_for(step_seconds),
            _step_env(True),
        )
        if result["timed_out"]:
            findings.append(timeout_finding("build_test", step_seconds))
            status = "timeout"
            summary.append("install timeout")
        elif result["returncode"] != 0:
            error_text = (result.get("stderr") or result.get("stdout") or "unknown error").strip().splitlines()
            findings.append(
                make_finding(
                    "build_test",
                    "third-party",
                    "Dependency install failed for %s" % install_target,
                    install_target + ":1",
                    "A failed install blocks the build and test path.",
                    error_text[0] if error_text else "unknown error",
                    weight=65,
                )
            )
            status = "failed"
            summary.append("install failed")
        else:
            summary.append("install ok")
    else:
        summary.append("no requirements file to install")

    build = run_limited_command(
        [sys.executable, "-m", "compileall", "-q", "."],
        work,
        clock.timeout_for(step_seconds),
        _step_env(False),
    )
    if build["timed_out"]:
        findings.append(timeout_finding("build_test", step_seconds))
        status = "timeout"
        summary.append("build timeout")
    elif build["returncode"] != 0:
        error_text = (build.get("stderr") or build.get("stdout") or "unknown error").strip().splitlines()
        findings.append(
            make_finding(
                "build_test",
                "errors",
                "Python build failed",
                "repo root",
                "A failed build blocks every test after it.",
                error_text[0] if error_text else "unknown error",
                weight=70,
            )
        )
        status = "failed"
        summary.append("build failed")
    else:
        summary.append("build ok")

    test_command = _test_command(work)
    if test_command is None:
        findings.append(
            make_finding(
                "build_test",
                "gaps",
                "No tests were detected",
                "repo root",
                "A build without tests leaves the main path unproven.",
                "Python project detected but no test_*.py file was found in the clean copy.",
                weight=50,
            )
        )
        summary.append("no tests detected")
        if status == "ran":
            status = "no_tests"
    else:
        tests = run_limited_command(
            test_command,
            work,
            clock.timeout_for(step_seconds),
            _step_env(False),
        )
        if tests["timed_out"]:
            findings.append(timeout_finding("build_test", step_seconds))
            status = "timeout"
            summary.append("tests timeout")
        elif tests["returncode"] != 0:
            error_text = (tests.get("stdout") or tests.get("stderr") or "unknown error").strip().splitlines()
            findings.append(
                make_finding(
                    "build_test",
                    "errors",
                    "Python tests failed",
                    "repo root",
                    "A failing test blocks trust in the change.",
                    error_text[-1] if error_text else "unknown error",
                    weight=75,
                )
            )
            status = "failed"
            summary.append("tests failed")
        else:
            summary.append("tests ok")
    return {
        "name": "build_test",
        "ran": True,
        "status": status,
        "what_happened": "Python build and test attempt: %s." % "; ".join(summary),
        "findings": findings,
    }


def _probe(code, cwd, clock, step_seconds, timeout_cap=None, env_extra=None):
    timeout = clock.timeout_for(step_seconds)
    if timeout_cap is not None:
        timeout = min(timeout, float(timeout_cap))
    return run_limited_command(
        [sys.executable, "-c", code],
        cwd,
        timeout,
        _step_env(False, env_extra),
    )


def _scenario_outcome(spec, ran, what_happened):
    return {
        "id": spec["id"],
        "name": spec["name"],
        "ran": bool(ran),
        "what_happened": str(what_happened),
        "class": spec["class"],
    }


def run_scenarios(clock, step_seconds):
    """Run the fixed scenario list and record ran/not-run, what happened and class."""
    records = []
    with tempfile.TemporaryDirectory(prefix="sandbox-scenarios-") as root:
        probes = {
            "missing_config": (
                'from pathlib import Path; import json; json.loads(Path("config.json").read_text())'
            ),
            "corrupt_config": (
                'from pathlib import Path; import json; json.loads(Path("config.json").read_text())'
            ),
            "empty_secrets": (
                'import os; value = os.environ.get("SANDBOX_SECRET", ""); '
                'print("empty" if value == "" else "present")'
            ),
            "network_blocked": """
import urllib.request
try:
    urllib.request.urlopen("http://example.invalid/", timeout=1)
    print("reachable")
except Exception as error:
    print("blocked:", type(error).__name__)
""",
            "registry_unreachable": """
import os, urllib.request
try:
    urllib.request.urlopen(os.environ.get("PIP_INDEX_URL", ""), timeout=1)
    print("reachable")
except Exception as error:
    print("unreachable:", type(error).__name__)
""",
            "step_fails_halfway": (
                'from pathlib import Path; Path("partial.txt").write_text("started", encoding="utf-8"); '
                'raise SystemExit(3)'
            ),
            "cancelled_job": "while True:\n    pass",
            "fork_pull_request": (
                'import os; print(os.environ.get("GITHUB_EVENT_NAME", ""), '
                'os.environ.get("GITHUB_HEAD_REPOSITORY", ""))'
            ),
            "schedule": (
                'import os; print(os.environ.get("GITHUB_EVENT_NAME", ""), '
                'os.environ.get("GITHUB_REF", ""))'
            ),
            "manual_run": (
                'import os; print(os.environ.get("GITHUB_EVENT_NAME", ""), '
                'os.environ.get("GITHUB_REF", ""))'
            ),
        }
        extras = {
            "missing_config": {},
            "corrupt_config": {},
            "empty_secrets": {"SANDBOX_SECRET": ""},
            "network_blocked": {},
            "registry_unreachable": {"PIP_INDEX_URL": "http://127.0.0.1:9/simple"},
            "step_fails_halfway": {},
            "cancelled_job": {},
            "fork_pull_request": {
                "GITHUB_EVENT_NAME": "pull_request",
                "GITHUB_HEAD_REPOSITORY": "fork-owner/demo",
                "GITHUB_BASE_REPOSITORY": "acme/widgets",
            },
            "schedule": {"GITHUB_EVENT_NAME": "schedule", "GITHUB_REF": "refs/heads/main"},
            "manual_run": {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REF": "refs/heads/main",
            },
        }
        descriptions = {
            "missing_config": "missing config: the probe reported FileNotFoundError; no config was invented",
            "corrupt_config": "corrupt config: the probe rejected invalid JSON as a parse error",
            "empty_secrets": "empty secret stayed empty; no real secret was provided",
            "network_blocked": "the sandbox proxy blocked the outbound network request",
            "registry_unreachable": "the package registry endpoint refused the connection",
            "step_fails_halfway": "the step exited 3 after writing its partial marker",
            "cancelled_job": "the job hit its short limit and the process group was terminated",
            "fork_pull_request": "fork pull_request context recorded; fork data is untrusted",
            "schedule": "schedule context recorded on the main ref with empty settings",
            "manual_run": "manual workflow_dispatch context recorded with empty settings",
        }
        for spec in SCENARIOS:
            scenario_id = spec["id"]
            cwd = os.path.join(root, scenario_id)
            os.makedirs(cwd, exist_ok=True)
            try:
                if scenario_id == "corrupt_config":
                    with open(os.path.join(cwd, "config.json"), "w", encoding="utf-8") as handle:
                        handle.write("{not json")
                timeout_cap = 0.5 if scenario_id == "cancelled_job" else None
                result = _probe(
                    probes[scenario_id],
                    cwd,
                    clock,
                    step_seconds,
                    timeout_cap=timeout_cap,
                    env_extra=extras[scenario_id],
                )
                if scenario_id == "missing_config":
                    ran = result["returncode"] != 0 and "FileNotFoundError" in (result["stderr"] or "")
                    what = descriptions[scenario_id] if ran else "missing config probe did not reach FileNotFoundError"
                elif scenario_id == "corrupt_config":
                    ran = result["returncode"] != 0 and "JSONDecodeError" in (result["stderr"] or "")
                    what = descriptions[scenario_id] if ran else "corrupt config probe did not reach JSONDecodeError"
                elif scenario_id == "empty_secrets":
                    ran = result["returncode"] == 0 and "empty" in (result["stdout"] or "")
                    what = descriptions[scenario_id] if ran else "empty secret probe returned unexpected output"
                elif scenario_id in ("network_blocked", "registry_unreachable"):
                    ran = result["returncode"] == 0 and (
                        "blocked:" in (result["stdout"] or "") or "unreachable:" in (result["stdout"] or "")
                    )
                    what = descriptions[scenario_id] if ran else "network probe did not report a blocked connection"
                elif scenario_id == "step_fails_halfway":
                    partial = os.path.isfile(os.path.join(cwd, "partial.txt"))
                    ran = result["returncode"] == 3 and partial
                    what = descriptions[scenario_id] if ran else "halfway step probe did not write its marker and exit 3"
                elif scenario_id == "cancelled_job":
                    ran = bool(result["timed_out"])
                    what = descriptions[scenario_id] if ran else "cancelled job probe did not reach its limit"
                elif scenario_id == "fork_pull_request":
                    ran = result["returncode"] == 0 and "fork-owner/demo" in (result["stdout"] or "")
                    what = descriptions[scenario_id] if ran else "fork pull request probe did not record the fork context"
                else:
                    ran = result["returncode"] == 0 and "refs/heads/main" in (result["stdout"] or "")
                    what = descriptions[scenario_id] if ran else "trigger scenario probe returned unexpected output"
                if result["timed_out"] and scenario_id not in ("cancelled_job",) and not ran:
                    ran = False
                    what = "scenario probe hit the time limit before it finished"
                records.append(_scenario_outcome(spec, ran, what))
            except Exception as error:  # noqa: BLE001 - one scenario must not stop the list
                records.append(_scenario_outcome(spec, False, "scenario could not run: %s" % error))
    return records


def select_front(findings, limit=2):
    """Return at most the two heaviest findings for the customer report."""
    ordered = sorted(
        findings or [],
        key=lambda item: (-int(item.get("weight", 0)), item.get("title", ""), item.get("where", "")),
    )
    return ordered[: max(0, int(limit))]


def render_customer_markdown(result):
    """Render only the front of the report, never a full issue count."""
    front = select_front(result.get("findings") or [])
    lines = [
        "# Sandbox report for %s" % result.get("repository", "unknown"),
        "",
        "Repository: https://github.com/%s" % result.get("repository", "unknown"),
        "Commit: %s" % result.get("commit", "unknown"),
        "Date: %s" % result.get("date", "unknown"),
        "",
        "This report shows only the start of the largest problems. The full map stays private.",
        "",
        "## Where to start",
        "",
    ]
    if not front:
        lines.append("No front item is ready to show yet.")
    else:
        for item in front:
            if item.get("hostile"):
                level = item.get("level", "unknown")
                lines.append("### Hostile problem found at level %s" % level)
                lines.append("- Where it starts: kept in the private map")
                lines.append(
                    "- Why it costs time: The room stopped it and contained it before it could run."
                )
                lines.append(
                    "- What to deal with first: Review the private map with the repository owner before any automation runs."
                )
                lines.append("")
                continue
            lines.append("### %s" % item.get("title", "Problem"))
            lines.append("- Where it starts: %s" % item.get("where", "unknown"))
            lines.append("- Why it costs time: %s" % item.get("why_cost", "unknown"))
            lines.append("- What to deal with first: %s" % item.get("first_step", "Start at this place first."))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def defusion_step(defusion_result):
    """Turn hostile detection records into private findings and a safe public front."""
    findings = []
    for record in defusion_result.get("hostile_findings") or []:
        weight = 900 if record.get("level") == "high" else 800
        findings.append(
            make_finding(
                "defusion",
                "malicious data",
                record.get("title", "Hostile finding"),
                record.get("where", "repo root"),
                record.get("why_cost", "A hostile item can change the result if it runs."),
                record.get("detail", "Full chain and evidence stay in the private map."),
                weight=weight,
                hostile=True,
                hostile_kind=record.get("hostile_kind"),
                hostile_label=record.get("hostile_label"),
                subtype=record.get("subtype"),
                level=record.get("level"),
                detection=record.get("detection"),
                detection_method=record.get("detection_method"),
                containment=record.get("containment"),
                neutralisation=record.get("neutralisation"),
                chain=record.get("chain"),
                evidence=record.get("evidence"),
            )
        )
    count = len(findings)
    what = (
        "Intelligent defusion scanned the checkout; %d hostile finding(s) were stopped "
        "and neutralised in a sandbox copy only." % count
    )
    return {
        "name": "defusion",
        "ran": True,
        "status": "hostile_found" if count else "ran",
        "what_happened": what,
        "findings": findings,
    }


def analyze_checkout(repo, commit, checkout, wall_seconds=DEFAULT_WALL_SECONDS, step_seconds=DEFAULT_STEP_SECONDS, date=None, pip_audit_command=None, clock=None):
    """Run the ordered checks and scenarios against an existing checkout."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    pinned = parse_commit(commit)
    when = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    clock = clock or Clock(wall_seconds)
    inventory = inventory_checkout(checkout)
    steps = [inventory_step(inventory)]
    with tempfile.TemporaryDirectory(prefix="sandbox-work-") as work_root:
        defusion_result = intelligent_defusion.defuse_checkout(checkout, work_root)
        defused_checkout = defusion_result.pop("defused_path")
        steps.append(defusion_step(defusion_result))
        steps.append(audit_workflows(defused_checkout, full_name, clock, step_seconds))
        steps.append(
            audit_dependencies(
                defused_checkout,
                inventory,
                clock,
                step_seconds,
                pip_audit_command=pip_audit_command,
            )
        )
        steps.append(attempt_build_test(defused_checkout, inventory, clock, step_seconds, work_root))
        intelligent_defusion.verify_checkout_unchanged(checkout, defusion_result)
        if not defusion_result.get("original_unchanged_after_all_steps", True):
            steps[-1].setdefault("findings", []).append(
                make_finding(
                    "defusion",
                    "errors",
                    "The customer checkout changed after the run",
                    "repo root",
                    "A changed customer checkout breaks the read-only promise of the room.",
                    "The customer checkout digest changed after all room steps.",
                    weight=1000,
                )
            )
    scenarios = run_scenarios(clock, step_seconds)
    findings = []
    for step in steps:
        findings.extend(step.get("findings") or [])
    hostile_findings = defusion_result.get("hostile_findings") or []
    return {
        "schema_version": 1,
        "mode": "customer-sandbox",
        "repository": full_name,
        "commit": pinned,
        "date": when,
        "limits": {
            "wall_seconds": int(wall_seconds),
            "step_seconds": int(step_seconds),
            "write_token": False,
            "network_allow": NETWORK_ALLOW,
        },
        "inventory": inventory,
        "steps": steps,
        "scenarios": scenarios,
        "findings": findings,
        "front": select_front(findings),
        "defusion": {
            "hostile_kinds": list(intelligent_defusion.HOSTILE_KINDS),
            "hostile_findings": hostile_findings,
            "containment": defusion_result.get("containment"),
            "browser_isolation": defusion_result.get("browser_isolation"),
            "original_unchanged": defusion_result.get("original_unchanged_after_all_steps"),
            "original_digest_before": defusion_result.get("original_digest_before"),
            "original_digest_after": defusion_result.get("original_digest_after_all_steps"),
        },
        "summary": {
            "findings": len(findings),
            "hostile_findings": len(hostile_findings),
            "scenarios": len(scenarios),
            "scenarios_ran": sum(1 for item in scenarios if item.get("ran")),
            "steps_ran": sum(1 for item in steps if item.get("ran")),
        },
    }


def write_reports(result, out_dir, run_id=None, utc_time=None):
    """Write watermarked private.json and customer.md into out_dir."""
    os.makedirs(out_dir, exist_ok=True)
    private_path = os.path.join(out_dir, "private.json")
    customer_path = os.path.join(out_dir, "customer.md")
    slug = product_protections.customer_slug(result.get("repository", "unknown"))
    run_id = str(run_id or os.environ.get("GITHUB_RUN_ID") or "local")
    if utc_time is None:
        date_text = str(result.get("date") or "1970-01-01")
        utc_time = "%sT00:00:00Z" % date_text
    private_report = product_protections.add_private_watermark(result, slug, run_id, utc_time)
    customer_text = product_protections.add_customer_watermark(
        render_customer_markdown(result), slug, run_id, utc_time
    )
    with open(private_path, "w", encoding="utf-8") as handle:
        json.dump(private_report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    with open(customer_path, "w", encoding="utf-8") as handle:
        handle.write(customer_text)
    return customer_path, private_path


def run_sandbox(repo, commit, out_dir, wall_seconds=DEFAULT_WALL_SECONDS, step_seconds=DEFAULT_STEP_SECONDS, date=None, pip_audit_command=None, allowlist_path=None, visibility_lookup=None):
    """Clone at the pinned commit in a temp room, analyze, and write reports."""
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    pinned = parse_commit(commit)
    allowed = load_allowlist(allowlist_path)
    check_repository_allowed(full_name, allowed, visibility_lookup=visibility_lookup)
    print("Sandbox room starting for %s at %s." % (full_name, pinned), flush=True)
    print("Send proof run for %s; limits: %s seconds wall, %s seconds per step." % (full_name, wall_seconds, step_seconds), flush=True)
    clock = Clock(wall_seconds)
    with tempfile.TemporaryDirectory(prefix="customer-sandbox-") as room:
        checkout = clone_pinned(full_name, pinned, room, clock, step_seconds)
        result = analyze_checkout(
            full_name,
            pinned,
            checkout,
            wall_seconds=wall_seconds,
            step_seconds=step_seconds,
            date=date,
            pip_audit_command=pip_audit_command,
            clock=clock,
        )
        status = run_limited_command(
            ["git", "-C", checkout, "status", "--porcelain"],
            room,
            clock.timeout_for(step_seconds),
            _step_env(False),
        )
        if status["timed_out"] or (status["stdout"] or "").strip():
            finding = make_finding(
                "sandbox",
                "errors",
                "The read-only checkout changed",
                "repo root",
                "A changed read-only checkout makes the room result unreliable.",
                "The checkout was not clean after the run.",
                weight=90,
            )
            result["findings"].append(finding)
            result["front"] = select_front(result["findings"])
            result["summary"]["findings"] = len(result["findings"])
        run_id = str(os.environ.get("GITHUB_RUN_ID") or "local")
        actor = str(
            os.environ.get("GITHUB_ACTOR")
            or os.environ.get("USER")
            or os.environ.get("USERNAME")
            or "unknown"
        )
        moment = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        customer_path, private_path = write_reports(result, out_dir, run_id=run_id, utc_time=moment)
        sent = [
            product_protections.sent_record("customer.md", customer_path),
            product_protections.sent_record("private.json", private_path),
        ]
        audit_path = os.path.join(out_dir, product_protections.AUDIT_FILENAME)
        audit_event = {
            "event": "sandbox_run",
            "actor": actor,
            "repository": full_name,
            "commit": pinned,
            "room": {
                "steps": [
                    {
                        "name": step.get("name"),
                        "ran": bool(step.get("ran")),
                        "status": step.get("status", ""),
                    }
                    for step in result.get("steps", [])
                ],
                "scenarios": int(result.get("summary", {}).get("scenarios", 0)),
                "scenarios_ran": int(result.get("summary", {}).get("scenarios_ran", 0)),
            },
            "findings_by_level": product_protections.levels_from_findings(result.get("findings")),
            "sent": sent,
            "audit_file": product_protections.AUDIT_FILENAME,
        }
        product_protections.append_audit_event(audit_path, audit_event, moment=moment)
        return result, customer_path, private_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run a public repository in the customer sandbox room.")
    parser.add_argument("--repository", required=True, help="public repository as owner/repo")
    parser.add_argument("--commit", required=True, help="pinned full 40-character commit SHA")
    parser.add_argument("--out-dir", default=None, help="folder for private.json and customer.md (default: customers/<slug>/reports)")
    parser.add_argument("--customers-dir", default=None, help="customers folder for the default customers/<slug>/reports path")
    parser.add_argument("--allowlist", default=None, help="path to the fixed repository allowlist JSON")
    parser.add_argument("--wall-seconds", type=int, default=DEFAULT_WALL_SECONDS, help="wall-clock limit for the room")
    parser.add_argument("--step-seconds", type=int, default=DEFAULT_STEP_SECONDS, help="limit for each step")
    parser.add_argument("--date", default=None, help="report date as YYYY-MM-DD")
    args = parser.parse_args(argv)
    if args.wall_seconds < 1 or args.step_seconds < 1:
        print("customer sandbox: wall and step limits must be positive", file=sys.stderr)
        return 2
    try:
        owner, name = parse_repository(args.repository)
        commit = parse_commit(args.commit)
        if args.date is not None:
            dt.date.fromisoformat(args.date)
    except ValueError as error:
        print("customer sandbox: %s" % error, file=sys.stderr)
        return 2
    full_name = "%s/%s" % (owner, name)
    out_dir = args.out_dir or default_report_dir(full_name, args.customers_dir or DEFAULT_CUSTOMERS_DIR)
    try:
        result, customer_path, private_path = run_sandbox(
            full_name,
            commit,
            out_dir,
            wall_seconds=args.wall_seconds,
            step_seconds=args.step_seconds,
            date=args.date,
            allowlist_path=args.allowlist,
        )
    except SandboxError as error:
        print("customer sandbox: %s" % error, file=sys.stderr)
        return 2
    print("Sandbox room complete for %s/%s at %s." % (owner, name, commit))
    print("Customer report: %s" % customer_path)
    print("Private map: %s" % private_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
