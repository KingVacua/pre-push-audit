#!/usr/bin/env python3
"""Recycle stale work into useful material, without deleting anything (P98, K-107).

One weekly sweep (Monday 05:00 UTC) reads the repositories in
`config/recycle.json` and finds stale things:

* remote branches that are merged in the default branch, or older than
  `branch_stale_days` (30) with no open pull request;
* open pull requests with no activity for `pr_inactive_days` (14);
* docs with a link or a script/command path that does not exist in the repo;
* files in an old format: a legacy fixture name, a retired naming marker, or
  a JSON object whose numeric `schema_version` is below the current contract;
* closed knowledge entries with no automated prevention rule (no `Guard: Pn`
  or `Guard: manual`).

Each item becomes one of three useful outputs, or a one-line safe-to-delete
mention for branches and pull requests that hold nothing worth keeping:

1. a salvage note in `docs/salvage/<date>.md` with what the thing was and what
   is worth keeping;
2. one triage line for the failure-triage class list (validated against the
   fixed classes in `scripts/failure_triage.py`);
3. a knowledge entry draft for `plans/knowledge/ci-causes.md`.

Nothing is ever deleted. The script never calls a DELETE endpoint. The five
frozen guard-flagged repositories (`vacua-site`, `VacuaInterval`,
`VacuaInterval-RiftWardens`, `VacuaInterval-Canon` and
`VacuaInterval-GraphicNovel`) are read-only: the script never edits their
files, branches or pull requests. It may post a plain comment on an old pull
request there when `--comment` is given and the token allows it.

Modes:
    python3 scripts/stale_recycler.py --config config/recycle.json
    python3 scripts/stale_recycler.py --open-pr --comment
    python3 scripts/stale_recycler.py --local-root .work/p87/mains \
        --open-prs-json open-prs.json --date 2026-12-25 --write-local

Plain Python 3, no third-party packages. A token comes from `GH_TOKEN` or
`GITHUB_TOKEN` and is never printed.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request

try:
    from failure_triage import CLASSES as TRIAGE_CLASSES
except Exception:  # pragma: no cover - direct script import
    TRIAGE_CLASSES = (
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG = os.path.join(ROOT, "config", "recycle.json")
SALVAGE_DIR = "docs/salvage"
DEFAULT_API = "https://api.github.com"
TIMEOUT_SECONDS = 30
MAX_TARBALL_BYTES = 80 * 1024 * 1024
MAX_TEXT_BYTES = 700 * 1024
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
SCRIPT_PATH_RE = re.compile(r"(?<![\w./-])((?:scripts|tools)/[A-Za-z0-9_./-]+\.(?:py|sh))\b")
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
LEGACY_NAME_RE = re.compile(r"(?i)(?:^|[/_.-])(?:legacy|deprecated|old|retired)(?:$|[/_.-])|\.(?:old|bak|orig)$")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache"}
MARKER = "<!-- stale-recycler-preflight -->"
COMMENT_MARKER = "<!-- stale-recycler-comment -->"


class RecycleError(Exception):
    """The recycler itself could not continue on one route."""


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def parse_date(value, fallback=None):
    if not value:
        return fallback
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return fallback
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def short(text, limit=220):
    clean = " ".join(str(text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 3].rstrip() + "..."


def redact(text):
    return re.sub(
        r"(?i)\b(bearer|token|authorization)\s*[:=]?\s*\S+",
        lambda m: m.group(1) + " ***",
        str(text or ""),
    )


def load_config(path=DEFAULT_CONFIG):
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as error:
        raise RecycleError("cannot read config: %s" % error)
    except ValueError as error:
        raise RecycleError("config is not valid JSON: %s" % error)
    entries = raw.get("repositories") if isinstance(raw, dict) else None
    if entries is None and isinstance(raw, dict):
        entries = raw.get("repos")
    if not isinstance(entries, list) or not entries:
        raise RecycleError("config must list repositories")
    repos = []
    for entry in entries:
        if isinstance(entry, str):
            entry = {"repo": entry}
        if not isinstance(entry, dict):
            raise RecycleError("config repository entry must be an object or a name")
        name = str(entry.get("repo") or entry.get("name") or "").strip()
        if not REPO_RE.match(name):
            raise RecycleError("config repo must be owner/name: %r" % name)
        repos.append(
            {
                "repo": name,
                "read_only": bool(entry.get("read_only")) or name in FROZEN_REPOS,
                "write_path": bool(entry.get("write_path")) and not bool(entry.get("read_only")),
                "frozen": bool(entry.get("frozen")) or name in FROZEN_REPOS,
            }
        )
    return {
        "branch_stale_days": int(raw.get("branch_stale_days", 30)),
        "branch_report_days": int(raw.get("branch_report_days", 7)),
        "pr_inactive_days": int(raw.get("pr_inactive_days", 14)),
        "repositories": repos,
    }


# ---------------------------------------------------------------------------
# File scans (shared by the local checkout mode and the API tarball mode)


def _markdown_paths(all_paths):
    out = []
    for path in sorted(all_paths):
        if not path.endswith(".md"):
            continue
        if path.startswith("plans/knowledge/"):
            continue
        if not (path == "README.md" or path == "TODO.md" or path.startswith("docs/") or path.startswith("plans/")):
            continue
        out.append(path)
    return out


def scan_docs(repo, paths, texts):
    """Return one item for each missing script/tool path or broken local link."""
    all_paths = set(paths)
    items = []
    seen = set()
    for doc in _markdown_paths(all_paths):
        text = texts.get(doc)
        if not text:
            continue
        for match in SCRIPT_PATH_RE.finditer(text):
            target = match.group(1)
            if any(ch in target for ch in "<>{}*") or target in seen:
                continue
            if target not in all_paths:
                seen.add(target)
                items.append(
                    {
                        "repo": repo,
                        "kind": "docs",
                        "identifier": "%s -> %s" % (doc, target),
                        "doc": doc,
                        "target": target,
                        "detail": "%s names %s, which does not exist in the repository" % (doc, target),
                    }
                )
        for match in LINK_RE.finditer(text):
            raw = match.group(1).strip().split("#", 1)[0].strip()
            if not raw or "://" in raw or raw.startswith(("mailto:", "#")):
                continue
            if any(ch in raw for ch in "<>{}*"):
                continue
            candidates = [
                os.path.normpath(os.path.join(os.path.dirname(doc), raw)).replace(os.sep, "/"),
                os.path.normpath(raw).replace(os.sep, "/"),
            ]
            target = next((p for p in candidates if p in all_paths), None)
            if target is not None:
                continue
            bad = candidates[0]
            key = "%s -> %s" % (doc, raw)
            if key in seen:
                continue
            seen.add(key)
            items.append(
                {
                    "repo": repo,
                    "kind": "docs",
                    "identifier": "%s -> %s" % (doc, raw),
                    "doc": doc,
                    "target": raw,
                    "detail": "%s links to %s, which does not exist in the repository" % (doc, raw),
                }
            )
    return items


def _schema_version_from_texts(texts):
    for name in ("contract/contract.json", "config/organizer.json"):
        text = texts.get(name)
        if not text:
            continue
        try:
            obj = json.loads(text)
        except ValueError:
            continue
        value = obj.get("schema_version") if isinstance(obj, dict) else None
        if isinstance(value, int):
            return value
    return 1


def scan_old_formats(repo, paths, texts):
    """Return old-format files: legacy names, retired naming and old JSON shape."""
    items = []
    current_version = _schema_version_from_texts(texts)
    for path in sorted(paths):
        reason = ""
        if LEGACY_NAME_RE.search(path):
            reason = "legacy or retired file name"
        elif path.endswith(".json") and path in texts:
            try:
                obj = json.loads(texts[path])
            except ValueError:
                obj = None
            if isinstance(obj, dict):
                version = obj.get("schema_version")
                if isinstance(version, int) and version < current_version:
                    reason = "schema_version %s is older than current contract %s" % (version, current_version)
                elif isinstance(version, str) and re.search(r"(?i)(v0|legacy|deprecated)", version):
                    reason = "retired schema_version %s" % version
        if not reason:
            continue
        detail = "%s: %s" % (path, reason)
        worth = ""
        if path.endswith(".json") and path in texts:
            try:
                obj = json.loads(texts[path])
                if isinstance(obj, dict):
                    keys = sorted(str(k) for k in obj.keys())[:8]
                    worth = "Keep the data; keys: %s." % ", ".join(keys)
            except ValueError:
                worth = ""
        items.append(
            {
                "repo": repo,
                "kind": "old-format",
                "identifier": path,
                "path": path,
                "detail": detail,
                "worth": worth or "Keep the file as a fixture until an owner reviews its format.",
            }
        )
    return items


def scan_knowledge(repo, text):
    """Return closed knowledge entries with no automated prevention rule."""
    items = []
    if not text:
        return items
    parts = re.split(r"(?m)^##\s+", text)[1:]
    for part in parts:
        lines = part.splitlines()
        if not lines:
            continue
        heading = lines[0].strip()
        match = re.search(r"\(K-(\d+)\)", heading)
        if not match:
            continue
        k = match.group(1)
        body = "\n".join(lines[1:])
        status_match = re.search(r"(?mi)^Status:\s*(\w+)", body)
        if not status_match or status_match.group(1).lower() != "closed":
            continue
        guard_match = re.search(r"(?mi)^Guard:\s*(.+)$", body)
        guard = guard_match.group(1).strip() if guard_match else ""
        prevention_match = re.search(r"(?mi)^Prevention\s*\(K-" + re.escape(k) + r"\)\s*:\s*(.+)$", body)
        prevention = prevention_match.group(1).strip() if prevention_match else ""
        automated = bool(guard and re.match(r"P\d+", guard) and "manual" not in guard.lower())
        if automated and prevention:
            continue
        title = re.sub(r"\s*\(K-\d+\).*$", "", heading).strip()
        title = re.sub(r"^\d{4}-\d{2}-\d{2}\s*-\s*", "", title).strip() or ("K-%s" % k)
        items.append(
            {
                "repo": repo,
                "kind": "knowledge",
                "identifier": "K-%s" % k,
                "k": k,
                "title": title,
                "guard": guard or "(no Guard field)",
                "prevention": prevention,
                "detail": "closed entry K-%s has no automated prevention rule (Guard: %s)" % (k, guard or "missing"),
            }
        )
    return items


def build_repo_data(repo, branches, open_prs, paths, texts):
    return {
        "repo": repo,
        "branches": branches,
        "open_prs": open_prs,
        "paths": set(paths),
        "texts": texts,
        "docs_drift": scan_docs(repo, paths, texts),
        "old_formats": scan_old_formats(repo, paths, texts),
        "knowledge": scan_knowledge(repo, texts.get("plans/knowledge/ci-causes.md", "")),
    }


# ---------------------------------------------------------------------------
# Local checkout backend (used for the first real run and for offline tests)


def git(root, args, timeout=25):
    try:
        proc = subprocess.run(
            ["git", "-C", root] + list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as error:
        return 1, "", str(error)


def read_local_files(root):
    paths = set()
    texts = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            full = os.path.join(base, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            paths.add(rel)
            if name.endswith((".md", ".json")):
                try:
                    if os.path.getsize(full) <= MAX_TEXT_BYTES:
                        with open(full, encoding="utf-8", errors="replace") as handle:
                            texts[rel] = handle.read()
                except OSError:
                    continue
    return paths, texts


def collect_local_repo(local_root, repo_name, open_prs=None, stale_days=30):
    short_name = repo_name.split("/", 1)[-1]
    root = os.path.join(local_root, short_name)
    if not os.path.isdir(root):
        raise RecycleError("local checkout not found for %s: %s" % (repo_name, root))
    code, out, err = git(
        root,
        ["for-each-ref", "--format=%(refname:short)|%(committerdate:iso-strict)|%(objectname)", "refs/remotes/origin/"],
    )
    if code != 0:
        raise RecycleError("git for-each-ref failed for %s: %s" % (repo_name, short(err)))
    merged = set()
    code, out_m, _ = git(
        root,
        ["branch", "-r", "--merged", "origin/main", "--format=%(refname:short)"],
    )
    if code == 0:
        for line in out_m.splitlines():
            line = line.strip()
            if line:
                merged.add(line.replace("origin/", "", 1))
    branches = []
    for line in out.splitlines():
        parts = line.split("|")
        if len(parts) != 3:
            continue
        ref, date_text, sha = parts
        if ref in ("origin", "origin/HEAD", "origin/main"):
            continue
        name = ref.replace("origin/", "", 1)
        is_merged = name in merged
        ahead = 0
        if not is_merged:
            code, count, _ = git(root, ["rev-list", "--count", "origin/main..origin/" + name])
            if code == 0 and count.strip().isdigit():
                ahead = int(count.strip())
        subjects = []
        code, log_out, _ = git(root, ["log", "--format=%s", "-n", "5", "origin/main..origin/" + name])
        if code == 0:
            subjects = [x.strip() for x in log_out.splitlines() if x.strip()]
        if not subjects:
            code, log_out, _ = git(root, ["log", "--format=%s", "-n", "3", "origin/" + name])
            if code == 0:
                subjects = [x.strip() for x in log_out.splitlines() if x.strip()]
        files = []
        code, diff_out, _ = git(root, ["diff", "--name-only", "origin/main", "origin/" + name])
        if code == 0:
            files = [x.strip() for x in diff_out.splitlines() if x.strip()][:12]
        branches.append(
            {
                "name": name,
                "date": date_text,
                "sha": sha,
                "merged": is_merged,
                "ahead_commits": ahead,
                "files": files,
                "subjects": subjects,
            }
        )
    paths, texts = read_local_files(root)
    return build_repo_data(repo_name, branches, list(open_prs or []), paths, texts)


def load_open_prs_json(path):
    """Map short repo name -> open PR list from a GitHub search/list JSON."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        raise RecycleError("cannot read open PR data: %s" % error)
    mapping = {}
    if isinstance(raw, dict) and isinstance(raw.get("repos"), dict):
        for key, value in raw["repos"].items():
            mapping[key.split("/", 1)[-1]] = list(value or [])
        return mapping
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise RecycleError("open PR data must be a list or a search response with items")
    for item in items:
        if not isinstance(item, dict):
            continue
        repo_url = item.get("repository_url", "")
        short_name = repo_url.rsplit("/", 1)[-1] if repo_url else item.get("repo", "").split("/", 1)[-1]
        if not short_name:
            continue
        user = item.get("user") or item.get("author") or {}
        author = user.get("login", "") if isinstance(user, dict) else str(user or "")
        pull = item.get("pull_request") or {}
        head = item.get("head") if isinstance(item.get("head"), dict) else {}
        mapping.setdefault(short_name, []).append(
            {
                "number": item.get("number"),
                "title": item.get("title", ""),
                "body": item.get("body") or "",
                "created_at": item.get("created_at", ""),
                "updated_at": item.get("updated_at", item.get("created_at", "")),
                "author": author,
                "draft": bool(item.get("draft", False)),
                "head_ref": head.get("ref") or item.get("head_ref") or "",
                "url": item.get("html_url") or pull.get("html_url") or "",
            }
        )
    return mapping


# ---------------------------------------------------------------------------
# GitHub API backend


class GitHubClient:
    def __init__(self, token=None, base=DEFAULT_API, transport=None):
        if token is None:
            token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
        self._credential = token or ""
        self.base = (base or DEFAULT_API).rstrip("/")
        self.transport = transport or self._urllib_transport
        if not self._credential:
            raise RecycleError("no token in GH_TOKEN or GITHUB_TOKEN")

    def _urllib_transport(self, method, url, body, headers):
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            payload = error.read() if hasattr(error, "read") else b""
            return error.code, dict(error.headers or {}), payload
        except Exception as error:  # noqa: BLE001 - one route error is a plain line
            raise RecycleError("request failed: %s" % redact(str(error)[:160]))

    def request(self, method, path_or_url, payload=None, raw=False):
        url = path_or_url if path_or_url.startswith("http") else self.base + path_or_url
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-stale-recycler",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._credential and url.startswith(self.base):
            headers["Authorization"] = "Bearer " + self._credential
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, _headers, body = self.transport(method, url, data, headers)
        if status >= 400:
            raise RecycleError("GitHub API %s %s returned HTTP %s" % (method, path_or_url.split("?")[0], status))
        if raw:
            return body
        if not body:
            return {}
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            raise RecycleError("GitHub API returned invalid JSON for %s" % path_or_url.split("?")[0])

    def get_json(self, path):
        return self.request("GET", path)

    def post(self, path, payload):
        return self.request("POST", path, payload)

    def put(self, path, payload):
        return self.request("PUT", path, payload)

    def get_tarball(self, repo):
        body = self.request("GET", "/repos/%s/tarball" % repo, raw=True)
        if len(body) > MAX_TARBALL_BYTES:
            raise RecycleError("tarball for %s is larger than the size limit" % repo)
        return body

    def graphql(self, query, variables):
        url = self.base + "/graphql" if self.base.endswith("api.github.com") else self.base + "/graphql"
        result = self.request("POST", url, {"query": query, "variables": variables})
        if isinstance(result, dict) and result.get("errors"):
            raise RecycleError("GraphQL error: %s" % redact(str(result["errors"])[:160]))
        return result


def tar_texts(payload):
    paths = set()
    texts = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                parts = member.name.split("/", 1)
                rel = parts[1] if len(parts) == 2 else parts[0]
                if not rel or rel.startswith("/") or ".." in rel.split("/"):
                    continue
                if any(part in SKIP_DIRS for part in rel.split("/")):
                    continue
                paths.add(rel)
                if rel.endswith((".md", ".json")) and member.size <= MAX_TEXT_BYTES:
                    handle = archive.extractfile(member)
                    if handle is not None:
                        texts[rel] = handle.read().decode("utf-8", "replace")
    except (tarfile.TarError, OSError, EOFError) as error:
        raise RecycleError("cannot read repository tarball: %s" % short(str(error)))
    return paths, texts


BRANCH_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    refs(refPrefix: "refs/heads/", first: 100, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        target {
          ... on Commit { oid committedDate messageHeadline }
        }
      }
    }
  }
}
"""


def list_branches_api(client, repo):
    owner, name = repo.split("/", 1)
    branches = []
    cursor = None
    try:
        while True:
            result = client.graphql(BRANCH_QUERY, {"owner": owner, "name": name, "cursor": cursor})
            refs = ((result.get("data") or {}).get("repository") or {}).get("refs") or {}
            for node in refs.get("nodes") or []:
                target = node.get("target") or {}
                if not node.get("name"):
                    continue
                branches.append(
                    {
                        "name": node["name"],
                        "date": target.get("committedDate") or "",
                        "sha": target.get("oid") or "",
                        "merged": False,
                        "ahead_commits": 0,
                        "files": [],
                        "subjects": [target.get("messageHeadline") or ""] if target.get("messageHeadline") else [],
                    }
                )
            info = refs.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                break
            cursor = info.get("endCursor")
        return branches
    except RecycleError:
        pass
    # REST fallback: branches list then one commit lookup per branch tip.
    page = 1
    while True:
        raw = client.get_json("/repos/%s/branches?per_page=100&page=%d" % (repo, page))
        if not isinstance(raw, list) or not raw:
            break
        for entry in raw:
            sha = (entry.get("commit") or {}).get("sha") or ""
            date_text = ""
            subject = ""
            if sha:
                try:
                    commit = client.get_json("/repos/%s/commits/%s" % (repo, sha))
                    cinfo = (commit.get("commit") or {})
                    date_text = ((cinfo.get("committer") or {}).get("date") or (cinfo.get("author") or {}).get("date") or "")
                    subject = short(cinfo.get("message", "").splitlines()[0] if cinfo.get("message") else "", 120)
                except RecycleError:
                    date_text = ""
            branches.append(
                {
                    "name": entry.get("name") or "",
                    "date": date_text,
                    "sha": sha,
                    "merged": False,
                    "ahead_commits": 0,
                    "files": [],
                    "subjects": [subject] if subject else [],
                }
            )
        if len(raw) < 100:
            break
        page += 1
    return [b for b in branches if b["name"]]


def list_open_prs_api(client, repo):
    out = []
    page = 1
    while True:
        raw = client.get_json("/repos/%s/pulls?state=open&per_page=100&page=%d" % (repo, page))
        if not isinstance(raw, list) or not raw:
            break
        for pr in raw:
            out.append(
                {
                    "number": pr.get("number"),
                    "title": pr.get("title", ""),
                    "body": pr.get("body") or "",
                    "created_at": pr.get("created_at", ""),
                    "updated_at": pr.get("updated_at", pr.get("created_at", "")),
                    "author": (pr.get("user") or {}).get("login", ""),
                    "draft": bool(pr.get("draft", False)),
                    "head_ref": (pr.get("head") or {}).get("ref", ""),
                    "url": pr.get("html_url", ""),
                }
            )
        if len(raw) < 100:
            break
        page += 1
    return out


def collect_api_repo(client, repo_name, stale_days):
    info = client.get_json("/repos/%s" % repo_name)
    default_branch = str(info.get("default_branch") or "main")
    open_prs = list_open_prs_api(client, repo_name)
    open_heads = {pr.get("head_ref") for pr in open_prs if pr.get("head_ref")}
    branches = []
    for branch in list_branches_api(client, repo_name):
        name = branch["name"]
        if name == default_branch:
            continue
        if name in open_heads:
            branches.append(branch)
            continue
        try:
            cmp_data = client.get_json(
                "/repos/%s/compare/%s...%s"
                % (repo_name, urllib.parse.quote(default_branch, safe=""), urllib.parse.quote(name, safe=""))
            )
            ahead = int(cmp_data.get("ahead_by") or 0)
            status = str(cmp_data.get("status") or "")
            branch["merged"] = status in ("behind", "identical") or ahead == 0
            branch["ahead_commits"] = 0 if branch["merged"] else ahead
            branch["files"] = [str((f or {}).get("filename", "")) for f in (cmp_data.get("files") or [])][:12]
        except RecycleError:
            branch["merged"] = False
        branches.append(branch)
    payload = client.get_tarball(repo_name)
    paths, texts = tar_texts(payload)
    return build_repo_data(repo_name, branches, open_prs, paths, texts)


# ---------------------------------------------------------------------------
# Classification: every stale item gets one disposition


def triage_line(repo, kind, cls, evidence, plan):
    if cls not in TRIAGE_CLASSES:
        cls = "unknown"
    return "%s | %s | class=%s | evidence: %s | plan: %s" % (
        repo,
        kind,
        cls,
        short(evidence, 200),
        short(plan, 180),
    )


def analyze_repo(repo_cfg, data, config, now):
    repo = repo_cfg["repo"]
    items = []
    branch_stale_days = config["branch_stale_days"]
    report_days = config["branch_report_days"]
    pr_days = config["pr_inactive_days"]
    open_prs = data.get("open_prs") or []
    open_heads = {str(pr.get("head_ref") or "") for pr in open_prs if pr.get("head_ref")}
    branch_preview = 0
    for branch in data.get("branches") or []:
        name = branch.get("name") or ""
        if not name:
            continue
        when = parse_date(branch.get("date"), fallback=now)
        age = max(0, (now - when).days) if when else 0
        if age > report_days:
            branch_preview += 1
        merged = bool(branch.get("merged"))
        if not merged and not (age > branch_stale_days and name not in open_heads):
            continue
        ahead = int(branch.get("ahead_commits") or 0)
        subjects = [s for s in (branch.get("subjects") or []) if s][:4]
        files = [f for f in (branch.get("files") or []) if f][:8]
        if merged:
            items.append(
                {
                    "repo": repo,
                    "kind": "branch",
                    "identifier": name,
                    "disposition": "safe-to-delete",
                    "age_days": age,
                    "evidence": "branch %s is merged in the default branch (%d days old)" % (name, age),
                    "reason": "merged in main",
                }
            )
            continue
        if ahead > 0:
            worth = "%d commits not in main" % ahead
            if subjects:
                worth += "; latest: %s" % "; ".join(short(s, 80) for s in subjects[:3])
            if files:
                worth += "; files: %s" % ", ".join(files)
            items.append(
                {
                    "repo": repo,
                    "kind": "branch",
                    "identifier": name,
                    "disposition": "salvage",
                    "age_days": age,
                    "what": "remote branch %s, last commit %s (%d days old, %d commits ahead of main)"
                    % (name, branch.get("sha", "")[:12], age, ahead),
                    "worth": worth,
                    "evidence": "branch %s older than %d days with no open PR and %d unique commits"
                    % (name, branch_stale_days, ahead),
                }
            )
        else:
            items.append(
                {
                    "repo": repo,
                    "kind": "branch",
                    "identifier": name,
                    "disposition": "safe-to-delete",
                    "age_days": age,
                    "evidence": "branch %s is older than %d days with no open PR and no commits ahead of main"
                    % (name, branch_stale_days),
                    "reason": "no commits ahead of main",
                }
            )
    for pr in open_prs:
        number = pr.get("number")
        if number is None:
            continue
        updated = parse_date(pr.get("updated_at"), fallback=parse_date(pr.get("created_at"), fallback=now))
        inactive = max(0, (now - updated).days) if updated else 0
        if not (inactive > pr_days):
            continue
        title = short(pr.get("title", ""), 100)
        author = str(pr.get("author") or "")
        url = pr.get("url") or ""
        body = short(pr.get("body", ""), 180)
        evidence = "open PR #%s %r has no activity for %d days (updated %s)" % (
            number,
            title,
            inactive,
            updated.strftime("%Y-%m-%d") if updated else "unknown",
        )
        dependency_bot = "dependabot" in author.lower() or title.lower().startswith("bump ")
        if dependency_bot:
            items.append(
                {
                    "repo": repo,
                    "kind": "pull_request",
                    "identifier": "#%s" % number,
                    "number": number,
                    "disposition": "triage",
                    "age_days": inactive,
                    "triage_class": "dependency-drift",
                    "evidence": evidence,
                    "plan": "review the old dependency update or close it with owner approval; never auto-delete.",
                    "url": url,
                }
            )
        elif body or title:
            items.append(
                {
                    "repo": repo,
                    "kind": "pull_request",
                    "identifier": "#%s" % number,
                    "number": number,
                    "disposition": "salvage",
                    "age_days": inactive,
                    "what": "open PR #%s %r by %s, opened %s, last activity %s%s"
                    % (
                        number,
                        title,
                        author or "unknown",
                        short(pr.get("created_at", ""), 10),
                        updated.strftime("%Y-%m-%d") if updated else "unknown",
                        " (draft)" if pr.get("draft") else "",
                    ),
                    "worth": body or "The pull request title is the only surviving description.",
                    "evidence": evidence + ((" " + url) if url else ""),
                    "url": url,
                }
            )
        else:
            items.append(
                {
                    "repo": repo,
                    "kind": "pull_request",
                    "identifier": "#%s" % number,
                    "number": number,
                    "disposition": "safe-to-delete",
                    "age_days": inactive,
                    "evidence": "open PR #%s has no activity for %d days and no description" % (number, inactive),
                    "reason": "empty stale PR",
                }
            )
    for drift in data.get("docs_drift") or []:
        items.append(
            {
                "repo": repo,
                "kind": "docs",
                "identifier": drift["identifier"],
                "doc": drift.get("doc", ""),
                "target": drift.get("target", ""),
                "disposition": "triage",
                "triage_class": "real-code",
                "evidence": drift["detail"],
                "plan": "fix the stale doc link or command in a pull request; keep the document.",
            }
        )
    for old in data.get("old_formats") or []:
        items.append(
            {
                "repo": repo,
                "kind": "old-format",
                "identifier": old["identifier"],
                "disposition": "salvage",
                "what": "old-format file %s (%s)" % (old["identifier"], old["detail"]),
                "worth": old.get("worth") or "Keep the file as a fixture until an owner reviews it.",
                "evidence": old["detail"],
            }
        )
    for entry in data.get("knowledge") or []:
        items.append(
            {
                "repo": repo,
                "kind": "knowledge",
                "identifier": entry["identifier"],
                "k": entry.get("k", ""),
                "title": entry.get("title", ""),
                "guard": entry.get("guard", ""),
                "prevention": entry.get("prevention", ""),
                "disposition": "knowledge",
                "evidence": entry["detail"],
            }
        )
    return items, branch_preview


def analyze(config, repo_data, now):
    all_items = []
    previews = {}
    errors = []
    for repo_cfg in config["repositories"]:
        repo = repo_cfg["repo"]
        data = repo_data.get(repo)
        if data is None:
            errors.append("%s: no data read" % repo)
            continue
        if isinstance(data, dict) and data.get("error"):
            errors.append("%s: %s" % (repo, data["error"]))
            continue
        items, preview = analyze_repo(repo_cfg, data, config, now)
        all_items.extend(items)
        previews[repo] = {
            "branch_preview": preview,
            "open_prs": len(data.get("open_prs") or []),
            "items": len(items),
        }
    return all_items, previews, errors


def counts(items):
    result = {"salvage": 0, "triage": 0, "knowledge": 0, "safe-to-delete": 0, "total": len(items)}
    for item in items:
        key = item["disposition"]
        if key in result:
            result[key] += 1
    return result


def _item_for_note(item):
    return dict(item)


def render_note(date, items, previews, config, now, source=""):
    total = counts(items)
    preview_total = sum(p.get("branch_preview", 0) for p in previews.values())
    open_pr_total = sum(p.get("open_prs", 0) for p in previews.values())
    lines = [
        "# Stale work recycled %s" % date,
        "",
        "Generated by `scripts/stale_recycler.py` (rule P98, K-107). Nothing was deleted: no branch, pull request, file or issue.",
        "",
        "Source: %s" % (source or "live GitHub API snapshot"),
        "",
        "Real-state view (%s): %d remote branches older than %d days were seen across %d configured repositories; %d open pull requests were seen. The stale rule in this report is a branch merged in the default branch or older than %d days with no open PR, and an open PR with no activity for %d days."
        % (
            date,
            preview_total,
            config["branch_report_days"],
            len(previews),
            open_pr_total,
            config["branch_stale_days"],
            config["pr_inactive_days"],
        ),
        "",
        "The baseline audit named 267 stale branches older than 7 days and 12 old open PRs across 18 repos."
        if date == "2026-12-25"
        else "No older baseline is used; the counts above come from this run.",
        "This fresh run records the live count above and recycles every item that meets the stale rule.",
        "",
        "## Counts per output kind",
        "",
        "| Output kind | Count |",
        "| --- | ---: |",
        "| Salvage notes | %d |" % total["salvage"],
        "| Triage lines for the failure-triage class list | %d |" % total["triage"],
        "| Knowledge entry drafts for `plans/knowledge/ci-causes.md` | %d |" % total["knowledge"],
        "| Safe-to-delete mentions for Jermont to approve (nothing deleted) | %d |" % total["safe-to-delete"],
        "| **Total items** | **%d** |" % total["total"],
        "",
        "Configured repositories: %d. Read-only frozen repositories: %s."
        % (
            len(config["repositories"]),
            ", ".join(r["repo"] for r in config["repositories"] if r["read_only"]) or "none",
        ),
        "",
    ]
    salvage = [i for i in items if i["disposition"] == "salvage"]
    triage = [i for i in items if i["disposition"] == "triage"]
    knowledge = [i for i in items if i["disposition"] == "knowledge"]
    safe = [i for i in items if i["disposition"] == "safe-to-delete"]
    lines.append("## Salvage notes (%d)" % len(salvage))
    lines.append("")
    if not salvage:
        lines.append("None.")
        lines.append("")
    for item in salvage:
        if item["kind"] == "branch":
            lines.append("### %s - branch `%s`" % (item["repo"], item["identifier"]))
            lines.append("- What it was: %s." % item["what"])
            lines.append("- Worth keeping: %s." % item["worth"].rstrip("."))
            lines.append("- Evidence: %s." % item["evidence"])
            lines.append("- Output: salvage note in `docs/salvage/%s.md`; nothing deleted." % date)
            lines.append("")
        elif item["kind"] == "pull_request":
            lines.append("### %s - pull request %s" % (item["repo"], item["identifier"]))
            lines.append("- What it was: %s." % item["what"])
            lines.append("- Worth keeping: %s." % item["worth"].rstrip("."))
            lines.append("- Evidence: %s" % item["evidence"])
            lines.append("- Output: salvage note in `docs/salvage/%s.md`; nothing closed or deleted." % date)
            lines.append("")
        else:
            lines.append("### %s - %s" % (item["repo"], item["identifier"]))
            lines.append("- What it was: %s." % item["what"])
            lines.append("- Worth keeping: %s." % item["worth"].rstrip("."))
            lines.append("- Evidence: %s." % item["evidence"])
            lines.append("- Output: salvage note in `docs/salvage/%s.md`; nothing deleted." % date)
            lines.append("")
    lines.append("## Triage lines for the failure-triage class list (%d)" % len(triage))
    lines.append("")
    if not triage:
        lines.append("None.")
        lines.append("")
    for item in triage:
        line = triage_line(
            item["repo"],
            "%s %s" % (item["kind"], item["identifier"]),
            item.get("triage_class", "unknown"),
            item.get("evidence", ""),
            item.get("plan", ""),
        )
        lines.append("- `%s`" % line.replace("`", "'"))
    if triage:
        lines.append("")
    lines.append("## Knowledge entry drafts for `plans/knowledge/ci-causes.md` (%d)" % len(knowledge))
    lines.append("")
    if not knowledge:
        lines.append("None.")
        lines.append("")
    for item in knowledge:
        title = short(item.get("title", "untitled"), 110)
        lines.append("### Draft entry: K-%s - %s (%s)" % (item.get("k", "?"), title, item["repo"]))
        lines.append("- Seen: %s; Status: open" % date)
        lines.append("- Symptom: K-%s is closed with %s and has no automated prevention rule." % (item.get("k", "?"), item.get("guard", "no Guard")))
        lines.append("- Evidence: `%s`." % item.get("evidence", ""))
        if item.get("prevention"):
            lines.append("- Prevention draft: %s" % short(item["prevention"], 300))
        else:
            lines.append("- Prevention draft: add one exact check and a named rule so this cause fails red when it returns.")
        lines.append("- Guard draft: add the new rule P number to `README.md` and this K entry; keep the old entry and history.")
        lines.append("")
    lines.append("## Safe to delete mentions for Jermont to approve (nothing deleted) (%d)" % len(safe))
    lines.append("")
    if not safe:
        lines.append("None.")
        lines.append("")
    for item in safe:
        lines.append(
            "- safe to delete: `%s` %s `%s` - %s; owner approval required before any deletion."
            % (item["repo"], item["kind"], item["identifier"], item.get("evidence", item.get("reason", "")))
        )
    if safe:
        lines.append("")
    lines.append("## Read-only check")
    lines.append("")
    lines.append(
        "No DELETE request was sent. The five frozen repositories were read-only for this run: %s. Comments on old pull requests there are allowed only as plain comments and never change code."
        % ", ".join(sorted(FROZEN_REPOS))
    )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Publishing (PRs on writable repos, one combined PR on pre-push-audit,
# optional plain comments on old PRs in repos with no write path)


def _owner(repo):
    return repo.split("/", 1)[0]


def open_note_pr(client, repo, date, content):
    info = client.get_json("/repos/%s" % repo)
    base = str(info.get("default_branch") or "main")
    ref = client.get_json("/repos/%s/git/ref/heads/%s" % (repo, urllib.parse.quote(base, safe="")))
    base_sha = ((ref or {}).get("object") or {}).get("sha") if isinstance(ref, dict) else ""
    if not base_sha:
        raise RecycleError("cannot read %s head for %s" % (base, repo))
    branch = "stale-recycler/%s" % date
    existing = client.get_json(
        "/repos/%s/pulls?state=open&head=%s:%s" % (repo, _owner(repo), urllib.parse.quote(branch, safe=""))
    )
    if isinstance(existing, list) and existing:
        url = existing[0].get("html_url") or ""
        print("PR already open for %s: %s" % (repo, url))
        return url
    try:
        client.post("/repos/%s/git/refs" % repo, {"ref": "refs/heads/" + branch, "sha": base_sha})
    except RecycleError:
        # A rerun on the same day may already have the branch; reuse it.
        pass
    path = "%s/%s.md" % (SALVAGE_DIR, date)
    quoted_path = urllib.parse.quote(path, safe="/")
    payload = {
        "message": "Recycle stale work for %s (P98, K-107)" % date,
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": branch,
    }
    try:
        old = client.get_json("/repos/%s/contents/%s?ref=%s" % (repo, quoted_path, urllib.parse.quote(branch, safe="")))
        if isinstance(old, dict) and old.get("sha"):
            payload["sha"] = old["sha"]
    except RecycleError:
        pass
    client.put("/repos/%s/contents/%s" % (repo, quoted_path), payload)
    pr = client.post(
        "/repos/%s/pulls" % repo,
        {
            "title": "P98: salvage stale work for %s" % date,
            "head": branch,
            "base": base,
            "body": "Recycles stale branches, old pull requests, doc drift, old formats and closed knowledge entries into `%s` (P98, K-107). Nothing is deleted." % path,
        },
    )
    url = pr.get("html_url") if isinstance(pr, dict) else ""
    print("PR opened for %s: %s" % (repo, url))
    return url


def comment_on_old_prs(client, items, date):
    posted = 0
    for item in items:
        if item["kind"] != "pull_request" or item.get("number") is None:
            continue
        repo = item["repo"]
        number = item["number"]
        body = (
            "%s\nStale recycle %s: this pull request has no activity for %s days. "
            "It is listed in the salvage note in `KingVacua/pre-push-audit` (`docs/salvage/%s.md`). "
            "Nothing was closed or deleted; review or close it when you can."
            % (COMMENT_MARKER, date, item.get("age_days", "?"), date)
        )
        try:
            comments = client.get_json("/repos/%s/issues/%s/comments?per_page=100" % (repo, number))
            if isinstance(comments, list) and any(COMMENT_MARKER in str((c or {}).get("body", "")) for c in comments):
                print("comment already posted on %s #%s; not duplicated" % (repo, number))
                continue
            result = client.post("/repos/%s/issues/%s/comments" % (repo, number), {"body": body})
            posted += 1
            url = result.get("html_url") if isinstance(result, dict) else ""
            print("comment posted on %s #%s: %s" % (repo, number, url))
        except RecycleError as error:
            print("comment skipped on %s #%s: %s" % (repo, number, redact(str(error))))
    return posted


def publish(items, config, date, client, source="", open_pr=False, comment=False):
    if not open_pr and not comment:
        return 0
    repo_cfgs = {entry["repo"]: entry for entry in config["repositories"]}
    repos_with_items = []
    for entry in config["repositories"]:
        repo_items = [i for i in items if i["repo"] == entry["repo"]]
        if repo_items:
            repos_with_items.append(entry["repo"])
    combined_items = []
    errors = 0
    for repo in repos_with_items:
        entry = repo_cfgs[repo]
        repo_items = [i for i in items if i["repo"] == repo]
        if open_pr and repo != "KingVacua/pre-push-audit" and entry["write_path"] and not entry["read_only"]:
            try:
                note = render_note(date, repo_items, {repo: {"branch_preview": 0, "open_prs": 0, "items": len(repo_items)}}, config, utcnow(), source=source)
                open_note_pr(client, repo, date, note)
                continue
            except RecycleError as error:
                print("PR route failed for %s (%s); folding into the single pre-push-audit note" % (repo, redact(str(error))))
                errors += 1
        combined_items.extend(repo_items)
        if comment:
            comment_on_old_prs(client, repo_items, date)
    if open_pr and combined_items:
        try:
            combined_note = render_note(date, combined_items, {r: {"branch_preview": 0, "open_prs": 0, "items": 0} for r in repos_with_items}, config, utcnow(), source=source)
            open_note_pr(client, "KingVacua/pre-push-audit", date, combined_note)
        except RecycleError as error:
            print("single pre-push-audit PR failed: %s" % redact(str(error)))
            errors += 1
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# CLI


def build_parser():
    parser = argparse.ArgumentParser(description="Recycle stale work into salvage notes, triage lines and knowledge drafts (P98, K-107).")
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--date", default="", help="run date in YYYY-MM-DD (default: UTC today)")
    parser.add_argument("--local-root", default="", help="read local checkouts from this folder instead of the API")
    parser.add_argument("--open-prs-json", default="", help="open PR JSON for --local-root")
    parser.add_argument("--write-local", action="store_true", help="write the salvage note into docs/salvage/<date>.md")
    parser.add_argument("--open-pr", action="store_true", help="open PR(s) for repositories with new notes")
    parser.add_argument("--comment", action="store_true", help="post plain comments on old PRs in repos without a write path")
    parser.add_argument("--dry-run", action="store_true", help="report only, never write or post")
    parser.add_argument("--json", action="store_true", help="print the summary and item counts as JSON")
    parser.add_argument("--api-base", default=os.environ.get("RECYCLE_API_BASE", DEFAULT_API))
    return parser


def run(args):
    config = load_config(args.config)
    now = utcnow()
    if args.date:
        parsed = parse_date(args.date)
        if parsed is None:
            raise RecycleError("--date must be YYYY-MM-DD")
        now = parsed.replace(hour=12, minute=0, second=0, microsecond=0)
    date = now.strftime("%Y-%m-%d")
    source = ""
    repo_data = {}
    errors = []
    if args.local_root:
        pr_map = load_open_prs_json(args.open_prs_json) if args.open_prs_json else {}
        source = "real local checkouts of the 18 configured repositories plus the live open PR search JSON captured on %s (offline proof; the weekly workflow reads the live GitHub API)" % date
        for entry in config["repositories"]:
            repo = entry["repo"]
            try:
                repo_data[repo] = collect_local_repo(
                    args.local_root,
                    repo,
                    pr_map.get(repo.split("/", 1)[-1], []),
                    stale_days=config["branch_stale_days"],
                )
            except RecycleError as error:
                repo_data[repo] = {"error": str(error)}
                errors.append("%s: %s" % (repo, error))
    else:
        client = GitHubClient(base=args.api_base)
        source = "live GitHub API"
        for entry in config["repositories"]:
            repo = entry["repo"]
            try:
                repo_data[repo] = collect_api_repo(client, repo, config["branch_stale_days"])
            except RecycleError as error:
                repo_data[repo] = {"error": str(error)}
                errors.append("%s: %s" % (repo, error))
    items, previews, analyze_errors = analyze(config, repo_data, now)
    errors.extend(analyze_errors)
    note = render_note(date, items, previews, config, now, source=source)
    summary = counts(items)
    if args.write_local and not args.dry_run:
        path = os.path.join(ROOT, SALVAGE_DIR, date + ".md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(note)
        print("wrote %s" % os.path.relpath(path, ROOT))
    if args.json:
        print(json.dumps({"date": date, "counts": summary, "errors": errors, "previews": previews}, sort_keys=True))
    else:
        print("stale recycler %s: salvage=%d triage=%d knowledge=%d safe_to_delete=%d total=%d"
              % (date, summary["salvage"], summary["triage"], summary["knowledge"], summary["safe-to-delete"], summary["total"]))
        for repo in sorted(previews):
            info = previews[repo]
            print("%s: branches_older_than_%dd=%d open_prs=%d items=%d"
                  % (repo, config["branch_report_days"], info["branch_preview"], info["open_prs"], info["items"]))
        for error in errors:
            print("error: %s" % redact(error))
    publish_code = 0
    if not args.dry_run:
        if args.local_root:
            if args.open_pr or args.comment:
                print("publish skipped in --local-root mode; use --write-local or run against the API")
        elif args.open_pr or args.comment:
            client = GitHubClient(base=args.api_base)
            publish_code = publish(items, config, date, client, source=source, open_pr=args.open_pr, comment=args.comment)
    return 1 if errors or publish_code else 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except RecycleError as error:
        print("error: %s" % redact(str(error)), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 2


if __name__ == "__main__":
    sys.exit(main())
