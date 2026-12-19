#!/usr/bin/env python3
"""Compare every repository with the shared-files table (rule P57).

Usage:
    python3 scripts/check_shared_drift.py <repo-root> [--repo-name owner/name]
        [--table PATH] [--canonical-dir DIR] [--contract PATH]
    python3 scripts/check_shared_drift.py <canonical-root> --clones clones
        [--table PATH] [--canonical-dir DIR] [--contract PATH]

The rule is P57. The table `config/shared-files.json` lists every file that is
shared between repositories, its canonical path in KingVacua/pre-push-audit,
the path the copy must have in each repository, how it is compared (`exact` for
byte for byte, `render` for a workflow rendered by the canonical template) and
the repositories that must carry it.

For every repository in the table the rule reports one plain line per
difference:

- the file is missing from a repository that must carry it;
- the file is present but differs from the canonical copy, or does not match
  what the canonical template renders, and gives the first line that differs;
- the repository carries a shared-file copy that the table does not list for
  that repository.

A repository in the contract that carries a byte-identical copy of a canonical
shared file, or a copy under `hooks/` or `.github/self-check/`, must be listed
in the table; an unlisted copy is a finding. A table entry that is malformed,
names an unknown repository, names an unsafe path or repeats a file and repo
is also a finding, so the table cannot silently lose a file or a repository.

When the table, the contract, a canonical file or a template cannot be read,
the rule reports a P57 finding for that path. When the check itself fails, it
prints a P57 finding too and the traceback to stderr, because a run that fails
must never look clean.

Exit 1 when there are findings or the check itself fails, 0 when clean.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import traceback

import check_workflows

RULE = "P57"
CAUSE = "K-73"
TABLE = os.path.join("config", "shared-files.json")
CONTRACT = os.path.join("contract", "contract.json")
MAX_TABLE_BYTES = 256 * 1024
MAX_FILE_BYTES = 4 * 1024 * 1024
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
CRON_RE = re.compile(r"^\s+- cron: '([^']+)'$", re.MULTILINE)
SHARED_SCRIPT_RE = re.compile(
    r"^scripts/(?:check_[A-Za-z0-9_]+|self_check|heal_missed_schedules)\.py$"
)
SHARED_WORKFLOW_RE = re.compile(r"^\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml$")
PATH_SHARED_RE = re.compile(
    r"^(?:hooks/|\.github/self-check/|install\.sh$|"
    r"\.pre-push-audit\.conf\.example$|"
    r"\.github/workflows/self-check(?:-template)?\.ya?ml$)"
)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}


class SharedTableError(Exception):
    """The shared-files table cannot be used."""


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name):
    text = " ".join(str(message).split())
    return (label_of(rel, repo_name), int(line), RULE, "%s (%s)." % (text.rstrip("."), CAUSE))


def finding(rel, line, message, repo_name):
    label, number, rule, text = finding_tuple(rel, line, message, repo_name)
    return "%s:%d: %s %s" % (label, number, rule, text)


def failed(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_shared_drift.py (%s)."
        % (RULE, type(error).__name__, check_workflows.clean_text(error, 200), CAUSE)
    )


def _inside(root, path):
    try:
        root_real = os.path.realpath(root)
        return os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        return False


def _read_bytes(path, root=None, limit=MAX_FILE_BYTES):
    if root is not None and not _inside(root, path):
        raise ValueError("resolves outside the repository")
    if os.path.islink(path):
        raise ValueError("is a symbolic link")
    if not os.path.lexists(path):
        raise FileNotFoundError(path)
    if not os.path.isfile(path):
        raise ValueError("cannot be read (not a regular file)")
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError as error:
        raise ValueError("cannot be read (%s)" % (error.strerror or error))
    if len(data) > limit:
        raise ValueError("is larger than the %d-byte limit" % limit)
    return data


def _read_text(path, root=None, limit=MAX_FILE_BYTES):
    raw = _read_bytes(path, root=root, limit=limit)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("is not valid UTF-8 text")


def first_different_line(mine, theirs):
    """Return the 1-based number of the first line that differs."""
    mine_lines = mine.split(b"\n") if isinstance(mine, bytes) else mine.split("\n")
    theirs_lines = theirs.split(b"\n") if isinstance(theirs, bytes) else theirs.split("\n")
    line = 1
    for left, right in zip(mine_lines, theirs_lines):
        if left != right:
            break
        line += 1
    return min(line, len(mine_lines), len(theirs_lines))


def _safe_rel(value):
    """Return a safe repository-relative POSIX path, or None."""
    if not isinstance(value, str):
        return None
    rel = value.strip().replace("\\", "/")
    if not rel or rel.startswith("/") or any(ord(ch) < 32 for ch in rel):
        return None
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return rel


def _resolve_table(table_path, canonical_dir):
    """Return absolute (table, canonical_dir) paths with defaults filled in."""
    if table_path is None:
        if canonical_dir is not None:
            table_path = os.path.join(os.path.abspath(canonical_dir), TABLE)
        else:
            table_path = os.path.join(os.getcwd(), TABLE)
    table_abs = os.path.abspath(table_path)
    if canonical_dir is None:
        parent = os.path.dirname(table_abs)
        if os.path.basename(parent) == "config":
            canonical_dir = os.path.dirname(parent)
        else:
            canonical_dir = parent
    return table_abs, os.path.abspath(canonical_dir)


def load_contract(contract_path):
    """Return (set of repo names or None, findings)."""
    if contract_path is None:
        return None, []
    path = os.path.abspath(contract_path)
    rel = os.path.basename(path)
    try:
        text = _read_text(path, limit=MAX_TABLE_BYTES)
    except FileNotFoundError:
        return None, [finding_tuple(rel, 1, "contract %s does not exist; the table cannot be checked against the repo list" % path, "")]
    except ValueError as error:
        return None, [finding_tuple(rel, 1, "contract %s %s" % (path, error), "")]
    try:
        data = json.loads(text)
    except ValueError as error:
        return None, [finding_tuple(rel, 1, "contract %s is not JSON (%s)" % (path, error), "")]
    repos = data.get("repos") if isinstance(data, dict) else None
    if not isinstance(repos, dict) or not repos:
        return None, [finding_tuple(rel, 1, "contract %s has no repos object with at least one repository" % path, "")]
    names = set()
    for name in repos:
        if not isinstance(name, str) or not REPO_RE.match(name):
            return None, [finding_tuple(rel, 1, "contract %s has an invalid repository name" % path, "")]
        names.add(name)
    return names, []


def load_table(table_path, contract_repos=None):
    """Read and validate the shared-files table. Return (entries, canonical_repo, findings)."""
    path = os.path.abspath(table_path)
    label = os.path.basename(path)
    try:
        text = _read_text(path, limit=MAX_TABLE_BYTES)
    except FileNotFoundError:
        return None, "", [finding_tuple(label, 1, "shared-files table %s does not exist; P57 cannot compare any file" % path, "")]
    except ValueError as error:
        return None, "", [finding_tuple(label, 1, "shared-files table %s %s; P57 cannot compare any file" % (path, error), "")]
    try:
        data = json.loads(text)
    except ValueError as error:
        return None, "", [finding_tuple(label, 1, "shared-files table %s is not JSON (%s)" % (path, error), "")]
    if not isinstance(data, dict):
        return None, "", [finding_tuple(label, 1, "shared-files table %s must be a JSON object" % path, "")]
    findings = []
    if data.get("schema_version") != 1:
        findings.append(finding_tuple(label, 1, "shared-files table %s must have schema_version 1" % path, ""))
    canonical_repo = data.get("canonical_repo")
    if not isinstance(canonical_repo, str) or not REPO_RE.match(canonical_repo):
        findings.append(finding_tuple(label, 1, "shared-files table %s must name canonical_repo as owner/name" % path, ""))
        canonical_repo = ""
    files = data.get("files")
    if not isinstance(files, list) or not files:
        findings.append(finding_tuple(label, 1, "shared-files table %s has no files list with at least one entry" % path, ""))
        return None, canonical_repo, findings
    entries = []
    names = set()
    listed_pairs = set()
    for index, raw in enumerate(files, 1):
        where = "entry %d" % index
        if not isinstance(raw, dict):
            findings.append(finding_tuple(label, 1, "shared-files table %s %s must be a JSON object" % (path, where), ""))
            continue
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            findings.append(finding_tuple(label, 1, "shared-files table %s %s must have a name" % (path, where), ""))
            continue
        name = name.strip()
        where = "entry %s" % name
        if name in names:
            findings.append(finding_tuple(label, 1, "shared-files table %s repeats entry name %s" % (path, name), ""))
            continue
        names.add(name)
        canonical = _safe_rel(raw.get("canonical"))
        copy = _safe_rel(raw.get("copy"))
        compare = raw.get("compare")
        template = raw.get("template")
        repos = raw.get("repos")
        if canonical is None:
            findings.append(finding_tuple(label, 1, "shared-files table %s %s has an unsafe or empty canonical path" % (path, where), ""))
            continue
        if copy is None:
            findings.append(finding_tuple(label, 1, "shared-files table %s %s has an unsafe or empty copy path" % (path, where), ""))
            continue
        if compare not in ("exact", "render"):
            findings.append(finding_tuple(label, 1, "shared-files table %s %s compare must be exact or render" % (path, where), ""))
            continue
        if compare == "render":
            template = _safe_rel(template)
            if template is None:
                findings.append(finding_tuple(label, 1, "shared-files table %s %s must name a safe template path for render" % (path, where), ""))
                continue
        elif template is not None and _safe_rel(template) is None:
            findings.append(finding_tuple(label, 1, "shared-files table %s %s has an unsafe template path" % (path, where), ""))
            continue
        if not isinstance(repos, list) or not repos:
            findings.append(finding_tuple(label, 1, "shared-files table %s %s must list the repos that must carry the file" % (path, where), ""))
            continue
        clean_repos = []
        seen_repos = set()
        bad_repo = None
        for repo in repos:
            if not isinstance(repo, str) or not REPO_RE.match(repo):
                bad_repo = repo
                break
            if repo in seen_repos:
                findings.append(finding_tuple(label, 1, "shared-files table %s %s lists repo %s twice" % (path, where, repo), ""))
                continue
            if contract_repos is not None and repo not in contract_repos:
                findings.append(finding_tuple(label, 1, "shared-files table %s %s lists unknown repo %s" % (path, where, repo), ""))
                continue
            seen_repos.add(repo)
            clean_repos.append(repo)
        if bad_repo is not None:
            findings.append(finding_tuple(label, 1, "shared-files table %s %s lists an invalid repo name" % (path, where), ""))
            continue
        if not clean_repos:
            continue
        for repo in clean_repos:
            pair = (copy, repo)
            if pair in listed_pairs:
                findings.append(finding_tuple(label, 1, "shared-files table %s lists %s for %s twice" % (path, copy, repo), ""))
                continue
            listed_pairs.add(pair)
        entry = {
            "name": name,
            "rule": raw.get("rule") if isinstance(raw.get("rule"), str) else RULE,
            "canonical": canonical,
            "copy": copy,
            "compare": compare,
            "repos": clean_repos,
        }
        if compare == "render":
            entry["template"] = template
        entries.append(entry)
    if not entries:
        findings.append(finding_tuple(label, 1, "shared-files table %s has no usable entries" % path, ""))
        return None, canonical_repo, findings
    return entries, canonical_repo, findings


def is_shared_scope(rel):
    rel = rel.replace(os.sep, "/")
    if rel.startswith("hooks/") or rel.startswith(".github/self-check/"):
        return True
    if rel in ("install.sh", ".pre-push-audit.conf.example"):
        return True
    return bool(SHARED_SCRIPT_RE.match(rel) or SHARED_WORKFLOW_RE.match(rel))


def _walk_shared(root):
    """Yield (rel, sha256 hex) for regular files in the shared scope."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for filename in sorted(filenames):
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if not is_shared_scope(rel):
                continue
            try:
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                data = _read_bytes(path, root=root)
            except (OSError, ValueError):
                continue
            yield rel, hashlib.sha256(data).hexdigest()


def canonical_index(canonical_dir):
    """Return (hashes, paths) for the canonical shared files."""
    hashes = {}
    paths = set()
    for rel, digest in _walk_shared(canonical_dir):
        paths.add(rel)
        hashes.setdefault(digest, set()).add(rel)
    return hashes, paths


def _candidate_shared(rel, digest, canonical_hashes, canonical_paths):
    if digest in canonical_hashes:
        return True
    return bool(PATH_SHARED_RE.match(rel) and rel in canonical_paths)


def _listed_for(entries, copy, repo_name):
    return any(entry["copy"] == copy and repo_name in entry["repos"] for entry in entries)


def _check_canonical(entry, canonical_dir, cache):
    key = entry["canonical"]
    if key in cache:
        return cache[key]
    path = os.path.join(canonical_dir, *key.split("/"))
    try:
        data = _read_bytes(path, root=canonical_dir)
    except FileNotFoundError:
        cache[key] = (None, "canonical file %s does not exist" % path)
        return cache[key]
    except ValueError as error:
        cache[key] = (None, "canonical file %s %s" % (path, error))
        return cache[key]
    cache[key] = (data, None)
    return cache[key]


def _render_template(template_path, canonical_dir):
    path = os.path.join(canonical_dir, *template_path.split("/"))
    try:
        _read_bytes(path, root=canonical_dir)
    except FileNotFoundError:
        raise ValueError("template %s does not exist" % path)
    except ValueError as error:
        raise ValueError("template %s %s" % (path, error))
    name = "shared_drift_template_" + re.sub(r"\W", "_", template_path)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError("template %s cannot be loaded" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    render = getattr(module, "workflow_text", None)
    if not callable(render):
        raise ValueError("template %s has no workflow_text function" % path)
    return render


def _check_entry_for_repo(entry, root, repo_name, canonical_dir, canonical_cache, render_cache):
    """Return findings for one listed file in one repository."""
    rel = entry["copy"]
    path = os.path.join(root, *rel.split("/"))
    if not os.path.lexists(path):
        if entry["compare"] == "render":
            message = (
                "%s is missing from %s. The shared-files table lists this repo. "
                "Render %s from %s and commit it"
                % (rel, repo_name or "this repo", rel, entry.get("template", "the template"))
            )
        else:
            message = (
                "%s is missing from %s. The shared-files table lists this repo. "
                "Copy %s from %s into it" % (rel, repo_name or "this repo", entry["canonical"], "KingVacua/pre-push-audit")
            )
        return [finding_tuple(rel, 1, message, repo_name)]
    try:
        mine = _read_bytes(path, root=root)
    except FileNotFoundError:
        return [finding_tuple(rel, 1, "%s is missing from %s. The shared-files table lists this repo" % (rel, repo_name or "this repo"), repo_name)]
    except ValueError as error:
        return [finding_tuple(rel, 1, "%s cannot be read (%s); drift cannot be checked" % (rel, error), repo_name)]

    if entry["compare"] == "exact":
        theirs, problem = _check_canonical(entry, canonical_dir, canonical_cache)
        if problem:
            return [finding_tuple(entry["canonical"], 1, "%s; %s cannot be compared with the canonical file" % (problem, rel), "")]
        if mine == theirs:
            return []
        message = (
            "%s differs from the canonical copy %s (%d bytes here, %d bytes there). "
            "Copy %s from KingVacua/pre-push-audit over it"
            % (rel, entry["canonical"], len(mine), len(theirs), entry["canonical"])
        )
        return [finding_tuple(rel, first_different_line(mine, theirs), message, repo_name)]

    template = entry.get("template", "scripts/self_check.py")
    template_key = template
    if template_key not in render_cache:
        try:
            render_cache[template_key] = (None, _render_template(template, canonical_dir))
        except Exception as error:  # noqa: BLE001 - a bad template is a finding
            render_cache[template_key] = (error, None)
    problem, render = render_cache[template_key]
    if problem is not None:
        return [finding_tuple(template, 1, "%s; %s cannot be rendered" % (problem, rel), "")]
    try:
        committed = mine.decode("utf-8")
    except UnicodeDecodeError:
        return [finding_tuple(rel, 1, "%s is not valid UTF-8 text; the template render cannot be checked" % rel, repo_name)]
    crons = CRON_RE.findall(committed)
    if len(crons) != 2:
        return [
            finding_tuple(
                rel,
                1,
                "%s must hold two cron lines, one for the self-check and one for the keepalive, and it holds %d. Render the workflow from %s"
                % (rel, len(crons), template),
                repo_name,
            )
        ]
    try:
        rendered = render(crons[0], crons[1])
    except Exception as error:  # noqa: BLE001 - a template crash is a finding
        return [finding_tuple(template, 1, "%s cannot render %s (%s: %s)" % (template, rel, type(error).__name__, error), "")]
    if not isinstance(rendered, str):
        return [finding_tuple(template, 1, "%s workflow_text returned %s, not text" % (template, type(rendered).__name__), "")]
    if rendered == committed:
        return []
    line = first_different_line(committed, rendered)
    message = (
        "%s does not match the render from %s (first difference at line %d, %d bytes here, "
        "%d bytes rendered). Render %s from %s and commit it"
        % (rel, template, line, len(committed.encode("utf-8")), len(rendered.encode("utf-8")), rel, template)
    )
    return [finding_tuple(rel, line, message, repo_name)]


def _check_unlisted(root, repo_name, entries, canonical_repo, canonical_hashes, canonical_paths):
    findings = []
    for rel, digest in _walk_shared(root):
        if repo_name == canonical_repo and rel in canonical_paths:
            continue
        if not _candidate_shared(rel, digest, canonical_hashes, canonical_paths):
            continue
        if _listed_for(entries, rel, repo_name):
            continue
        message = (
            "%s is a shared-file copy carried by %s, but the shared-files table does not list it "
            "for this repo. Add %s to the table for %s or report the copy"
            % (rel, repo_name or "this repo", rel, repo_name or "this repo")
        )
        findings.append(finding_tuple(rel, 1, message, repo_name))
    return findings


def _dedupe(findings):
    unique, seen = [], set()
    for item in findings:
        key = (item[0], item[1], item[2], item[3])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return unique


def _check_one(entries, canonical_repo, table_path, root, repo_name, canonical_dir, contract_repos, canonical_hashes, canonical_paths):
    findings = []
    canonical_cache = {}
    render_cache = {}
    for entry in entries:
        if repo_name not in entry["repos"]:
            continue
        findings.extend(_check_entry_for_repo(entry, root, repo_name, canonical_dir, canonical_cache, render_cache))
    findings.extend(_check_unlisted(root, repo_name, entries, canonical_repo, canonical_hashes, canonical_paths))
    return findings


def _load_context(table_path, canonical_dir, contract_path):
    table_abs, canonical_abs = _resolve_table(table_path, canonical_dir)
    if contract_path is None:
        candidate = os.path.join(canonical_abs, CONTRACT)
        if os.path.isfile(candidate):
            contract_path = candidate
    contract_repos, contract_findings = load_contract(contract_path)
    entries, canonical_repo, table_findings = load_table(table_abs, contract_repos)
    findings = contract_findings + table_findings
    if entries is None:
        return None, findings
    if not os.path.isdir(canonical_abs):
        findings.append(finding_tuple(os.path.basename(canonical_abs) or "canonical", 1, "canonical directory %s does not exist; the table cannot be compared" % canonical_abs, ""))
        return None, findings
    canonical_hashes, canonical_paths = canonical_index(canonical_abs)
    return (entries, canonical_repo, table_abs, canonical_abs, contract_repos, canonical_hashes, canonical_paths), findings


def check_findings(root, repo_name="", table_path=None, canonical_dir=None, contract_path=None):
    """Return every P57 finding for one repository checkout as tuples."""
    root = os.path.abspath(root)
    context, findings = _load_context(table_path, canonical_dir, contract_path)
    if context is None:
        return _dedupe(findings)
    entries, canonical_repo, table_abs, canonical_abs, contract_repos, canonical_hashes, canonical_paths = context
    findings.extend(
        _check_one(entries, canonical_repo, table_abs, root, repo_name, canonical_abs, contract_repos, canonical_hashes, canonical_paths)
    )
    return _dedupe(findings)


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


def check_clones(root, replicas, repo_name="", table_path=None, canonical_dir=None, contract_path=None):
    """Return P57 findings for every contract checkout in a clones folder."""
    root = os.path.abspath(root)
    clones = os.path.abspath(replicas)
    context, findings = _load_context(table_path, canonical_dir, contract_path)
    if context is None:
        return _dedupe(findings)
    entries, canonical_repo, table_abs, canonical_abs, contract_repos, canonical_hashes, canonical_paths = context
    if contract_repos is None:
        explicit = contract_path or os.path.join(canonical_abs, CONTRACT)
        try:
            contract_repos = set(contract_repos_from_file(explicit))
        except SharedTableError as error:
            return _dedupe(findings + [finding_tuple(os.path.basename(explicit), 1, str(error), "")])
    if not os.path.isdir(clones):
        return _dedupe(findings + [finding_tuple(os.path.basename(clones) or "clones", 1, "clones folder %s does not exist" % clones, "")])
    checked = set()
    targets = []
    if repo_name:
        targets.append((root, repo_name))
    for listed in sorted(contract_repos):
        clone = find_clone(clones, listed)
        if clone is None:
            continue
        real = os.path.realpath(clone)
        if real in checked:
            continue
        checked.add(real)
        targets.append((clone, listed))
    for target_root, target_name in targets:
        if not os.path.isdir(target_root):
            continue
        findings.extend(
            _check_one(entries, canonical_repo, table_abs, target_root, target_name, canonical_abs, contract_repos, canonical_hashes, canonical_paths)
        )
    return _dedupe(findings)


def contract_repos_from_file(path):
    repos, findings = load_contract(path)
    if findings:
        raise SharedTableError(findings[0][3])
    return repos


def _format(item):
    rel, line, rule, message = item
    return "%s:%d: %s %s" % (rel, line, rule, message)


def check(root, repo_name="", table_path=None, canonical_dir=None, contract_path=None):
    """Return a list of finding lines in the format the checker uses."""
    return [_format(item) for item in check_findings(root, repo_name, table_path, canonical_dir, contract_path)]

def main(argv=None):
    parser = check_workflows.PlainArgumentParser(
        description="Compare every repository with the shared-files table (%s)." % RULE
    )
    parser.add_argument("root", nargs="?", default=".", help="root of the repository or canonical repo to check")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument("--table", default=None, help="path to shared-files.json (default <root>/config/shared-files.json)")
    parser.add_argument("--canonical-dir", default=None, help="path to the canonical repository root")
    parser.add_argument("--contract", default=None, help="path to contract.json (default <canonical-dir>/contract/contract.json)")
    parser.add_argument("--clones", default=None, help="also check every contract repo that has a checkout in this folder")
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % check_workflows.clean_text(error, 240), file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print("Error: %s: is not a directory" % args.root, file=sys.stderr)
        return 1
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    try:
        if args.clones:
            findings = check_clones(
                root, args.clones, repo_name=args.repo_name, table_path=args.table,
                canonical_dir=args.canonical_dir, contract_path=args.contract,
            )
        else:
            findings = check_findings(
                root, repo_name, table_path=args.table, canonical_dir=args.canonical_dir,
                contract_path=args.contract,
            )
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        print(failed(error))
        print("1 findings")
        return 1
    for item in findings:
        print(_format(item))
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
