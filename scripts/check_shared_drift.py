#!/usr/bin/env python3
"""Compare every repository with the shared-files table (rules P57 and P65).

Usage:
    python3 scripts/check_shared_drift.py <repo-root> [--repo-name owner/name]
        [--table PATH] [--canonical-dir DIR] [--contract PATH]
    python3 scripts/check_shared_drift.py <canonical-root> --clones clones
        [--table PATH] [--canonical-dir DIR] [--contract PATH]
    python3 scripts/check_shared_drift.py <canonical-root> --clones clones --p65
        [--repo-name owner/name] [--table PATH] [--canonical-dir DIR] [--contract PATH]

Rule P65 checks every contract repository that has a file at every path in
`config/shared-files.json`, not only the repositories listed under that entry.
It compares bytes exactly with canonical `KingVacua/pre-push-audit` main, or
renders the templated `.github/workflows/self-check.yml`, fails with repository,
path and byte difference when a copy differs, and fails when a repository has an
existing copy at a shared path but is not listed under that entry. It reports
only, never edits another repository, and prints one summary line, for example
`ok (18 repos, 132 copies, 0 drift)`.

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
RULE_P65 = "P65"
CAUSE_P65 = "K-84"
TABLE = os.path.join("config", "shared-files.json")
CONTRACT = os.path.join("contract", "contract.json")
MAX_TABLE_BYTES = 256 * 1024
MAX_FILE_BYTES = 4 * 1024 * 1024
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
CRON_RE = re.compile(r"^\s+- cron: '([^']+)'$", re.MULTILINE)
CRON_LINE_RE = re.compile(r"(?m)^(?P<prefix>\s*-\s*cron:\s*')(?P<cron>[^']*)(?P<suffix>'\s*)$")
SHARED_SCRIPT_RE = re.compile(
    r"^scripts/(?:alert_guard|check_[A-Za-z0-9_]+|self_check|heal_missed_schedules)\.py$"
)
SHARED_WORKFLOW_RE = re.compile(r"^\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml$")
PATH_SHARED_RE = re.compile(
    r"^(?:hooks/|\.github/self-check/|install\.sh$|"
    r"\.pre-push-audit\.conf\.example$|"
    r"\.github/workflows/(?:self-check(?:-template)?|alert-guard)\.ya?ml$)"
)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}


class SharedTableError(Exception):
    """The shared-files table cannot be used."""


def label_of(rel, repo_name):
    clean = rel.replace(os.sep, "/")
    return "%s/%s" % (repo_name, clean) if repo_name else clean


def finding_tuple(rel, line, message, repo_name, rule=None, cause=None):
    text = " ".join(str(message).split())
    rule = RULE if rule is None else rule
    cause = CAUSE if cause is None else cause
    return (label_of(rel, repo_name), int(line), rule, "%s (%s)." % (text.rstrip("."), cause))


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
        if compare not in ("exact", "render", "schedule"):
            findings.append(finding_tuple(label, 1, "shared-files table %s %s compare must be exact, render or schedule" % (path, where), ""))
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


def _check_entry_for_repo(entry, root, repo_name, canonical_dir, canonical_cache, render_cache, canonical_repo=""):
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

    if entry["compare"] == "schedule":
        theirs, problem = _check_canonical(entry, canonical_dir, canonical_cache)
        if problem:
            return [finding_tuple(entry["canonical"], 1, "%s; %s cannot be compared with the canonical file" % (problem, rel), "")]
        try:
            canonical_text = theirs.decode("utf-8")
        except UnicodeDecodeError:
            return [finding_tuple(entry["canonical"], 1, "%s is not valid UTF-8 text; %s cannot be compared" % (entry["canonical"], rel), "")]
        try:
            target_text = mine.decode("utf-8")
        except UnicodeDecodeError:
            return [finding_tuple(rel, 1, "%s is not valid UTF-8 text; the schedule comparison cannot run" % rel, repo_name)]
        line, text = _schedule_problem(rel, canonical_text, target_text, repo_name, canonical_repo)
        if text:
            return [finding_tuple(rel, line, text, repo_name)]
        return []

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


def _cron_line_info(text):
    """Return (cron text, 1-based line, match count) for the single cron line."""
    matches = list(CRON_LINE_RE.finditer(text))
    if len(matches) != 1:
        return None, 1, len(matches)
    match = matches[0]
    line = text.count("\n", 0, match.start("cron")) + 1
    return " ".join(match.group("cron").split()), line, 1


def _minute_set(field):
    """Expand one cron minute field to the set of minutes it fires."""
    text = str(field).strip()
    if not text:
        raise ValueError("empty minute field")
    values = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError("empty minute item")
        step = 1
        base = part
        if "/" in part:
            base, step_text = part.split("/", 1)
            if not step_text.isdigit() or int(step_text) <= 0:
                raise ValueError("bad minute step %r" % step_text)
            step = int(step_text)
        if base == "*":
            first, last = 0, 59
        elif "-" in base:
            bits = base.split("-", 1)
            if not all(bit.isdigit() for bit in bits):
                raise ValueError("bad minute range %r" % base)
            first, last = int(bits[0]), int(bits[1])
        elif base.isdigit():
            first = int(base)
            last = 59 if "/" in part else first
        else:
            raise ValueError("bad minute value %r" % base)
        if first < 0 or last > 59 or first > last:
            raise ValueError("minute out of range %r" % part)
        values.update(range(first, last + 1, step))
    if not values:
        raise ValueError("minute field is empty")
    return values


def _normalized_schedule(text):
    matches = list(CRON_LINE_RE.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    return text[: match.start("cron")] + "<CRON>" + text[match.end("cron") :]


def _schedule_problem(rel, canonical_text, target_text, repo_name, canonical_repo):
    """Return (line, message) when a schedule copy is wrong, or (1, None)."""
    canonical_cron, canonical_line, canonical_count = _cron_line_info(canonical_text)
    if canonical_count != 1:
        return 1, "canonical schedule workflow %s must hold one cron line, and it holds %d" % (
            rel,
            canonical_count,
        )
    target_cron, target_line, target_count = _cron_line_info(target_text)
    if target_count != 1:
        return 1, (
            "%s must hold one cron line, one for the weekly guard, and it holds %d; "
            "keep the canonical workflow and change only its cron minute" % (rel, target_count)
        )
    canonical_fields = canonical_cron.split()
    target_fields = target_cron.split()
    if len(canonical_fields) != 5 or len(target_fields) != 5:
        return target_line, (
            "%s uses cron '%s' but the canonical cron is '%s'; both must have five fields"
            % (rel, target_cron, canonical_cron)
        )
    try:
        canonical_minutes = _minute_set(canonical_fields[0])
    except ValueError as error:
        return canonical_line, (
            "canonical cron '%s' has an unreadable minute field (%s)"
            % (canonical_cron, error)
        )
    try:
        target_minutes = _minute_set(target_fields[0])
    except ValueError as error:
        return target_line, (
            "%s uses cron '%s' but the minute field cannot be read (%s); canonical cron is '%s'"
            % (rel, target_cron, error, canonical_cron)
        )
    if target_fields[1:] != canonical_fields[1:]:
        return target_line, (
            "%s uses cron '%s' which changes more than the minute; keep canonical cron '%s' "
            "and change only the minute" % (rel, target_cron, canonical_cron)
        )
    if repo_name == canonical_repo and target_cron != canonical_cron:
        return target_line, (
            "canonical repository %s must keep canonical cron '%s', not '%s'"
            % (repo_name, canonical_cron, target_cron)
        )
    if repo_name != canonical_repo and (target_minutes & canonical_minutes):
        shared = ", ".join(str(value) for value in sorted(target_minutes & canonical_minutes))
        return target_line, (
            "%s uses cron '%s' which overlaps canonical cron '%s' at minute(s) %s; "
            "each repository must use a different minute so the 18 carriers do not "
            "fire in the same minute"
            % (rel, target_cron, canonical_cron, shared)
        )
    canonical_norm = _normalized_schedule(canonical_text)
    target_norm = _normalized_schedule(target_text)
    if canonical_norm != target_norm:
        line = first_different_line(canonical_norm, target_norm)
        return line, (
            "%s differs from the canonical workflow besides the one cron minute "
            "(first difference at line %d, %d bytes here, %d bytes expected). "
            "Copy %s from KingVacua/pre-push-audit and change only the cron minute"
            % (
                rel,
                line,
                len(target_text.encode("utf-8")),
                len(canonical_text.encode("utf-8")),
                rel,
            )
        )
    return 1, None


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


def _p65_finding_tuple(rel, line, message, repo_name):
    return finding_tuple(rel, line, message, repo_name, rule=RULE_P65, cause=CAUSE_P65)


def failed_p65(error):
    return (
        "checker:1: %s the check itself failed (%s: %s). A run that fails is not a "
        "clean run. Read the log and fix scripts/check_shared_drift.py (%s)."
        % (RULE_P65, type(error).__name__, check_workflows.clean_text(error, 200), CAUSE_P65)
    )


def _as_p65_finding(item):
    rel, line, _rule, message = item
    return (rel, line, RULE_P65, message.replace("(%s)" % CAUSE, "(%s)" % CAUSE_P65))


def _p65_compare_entry_repo(entry, root, repo_name, canonical_dir, canonical_cache, render_cache, canonical_repo=""):
    """Check one existing file at a table path in one repository (rule P65).

    Returns (finding tuple or None, exists). A missing file is left to P57 and is
    not a P65 failure: P65 checks every repository that has a file at the path.
    """
    rel = entry["copy"]
    path = os.path.join(root, *rel.split("/"))
    if not os.path.lexists(path):
        return None, False
    try:
        mine = _read_bytes(path, root=root)
    except FileNotFoundError:
        return None, False
    except ValueError as error:
        message = "%s %s cannot be read (%s); P65 cannot compare the copy" % (
            repo_name or "this repo", rel, error
        )
        return _p65_finding_tuple(rel, 1, message, repo_name), True
    parts = []
    line = 1
    if entry["compare"] == "exact":
        theirs, problem = _check_canonical(entry, canonical_dir, canonical_cache)
        if problem:
            parts.append(
                "cannot be compared with canonical %s (%s)" % (entry["canonical"], problem)
            )
        elif mine != theirs:
            line = first_different_line(mine, theirs)
            difference = abs(len(mine) - len(theirs))
            parts.append(
                "differs from canonical KingVacua/pre-push-audit main %s by %d bytes "
                "(%d bytes here, %d bytes there)"
                % (entry["canonical"], difference, len(mine), len(theirs))
            )
    elif entry["compare"] == "schedule":
        theirs, problem = _check_canonical(entry, canonical_dir, canonical_cache)
        if problem:
            parts.append(
                "cannot be compared with canonical %s (%s)" % (entry["canonical"], problem)
            )
        else:
            try:
                canonical_text = theirs.decode("utf-8")
                committed = mine.decode("utf-8")
            except UnicodeDecodeError:
                parts.append("is not valid UTF-8 text; the schedule comparison cannot run")
            else:
                line, problem_text = _schedule_problem(
                    rel, canonical_text, committed, repo_name, canonical_repo
                )
                if problem_text:
                    parts.append(problem_text)
    else:
        template = entry.get("template", "scripts/self_check.py")
        if template not in render_cache:
            try:
                render_cache[template] = (None, _render_template(template, canonical_dir))
            except Exception as error:  # noqa: BLE001 - a bad template is a finding
                render_cache[template] = (error, None)
        problem, render = render_cache[template]
        if problem is not None:
            parts.append("cannot be rendered from %s (%s)" % (template, problem))
        else:
            try:
                committed = mine.decode("utf-8")
            except UnicodeDecodeError:
                parts.append(
                    "is not valid UTF-8 text; the render from %s cannot be checked" % template
                )
            else:
                crons = CRON_RE.findall(committed)
                if len(crons) != 2:
                    parts.append(
                        "must hold two cron lines, one for the self-check and one for the keepalive, "
                        "and it holds %d; it must render from %s" % (len(crons), template)
                    )
                else:
                    try:
                        rendered = render(crons[0], crons[1])
                    except Exception as error:  # noqa: BLE001 - a template crash is a finding
                        parts.append(
                            "cannot be rendered from %s (%s: %s)"
                            % (template, type(error).__name__, error)
                        )
                    else:
                        if not isinstance(rendered, str):
                            parts.append(
                                "render from %s returned %s, not text"
                                % (template, type(rendered).__name__)
                            )
                        elif rendered != committed:
                            rendered_bytes = rendered.encode("utf-8")
                            line = first_different_line(committed, rendered)
                            difference = abs(len(mine) - len(rendered_bytes))
                            parts.append(
                                "does not match the render from %s by %d bytes "
                                "(%d bytes here, %d bytes rendered)"
                                % (template, difference, len(mine), len(rendered_bytes))
                            )
    if repo_name not in entry["repos"]:
        parts.append(
            "exists in %s at shared-file path %s, but config/shared-files.json does not list %s under that entry"
            % (repo_name or "this repo", rel, repo_name or "this repo")
        )
    if not parts:
        return None, True
    message = (
        "%s %s %s. Sync through a PR after scripts/check_all.py <repo> "
        "--repo-name KingVacua/<name> --skip-p26 passes"
        % (repo_name or "this repo", rel, " and ".join(parts))
    )
    return _p65_finding_tuple(rel, line, message, repo_name), True


def _schedule_duplicate_findings(entries, targets):
    """Return P65 findings when two carriers use the same cron expression."""
    uses = {}
    for target_root, target_name in targets:
        for entry in entries:
            if entry.get("compare") != "schedule":
                continue
            path = os.path.join(target_root, *entry["copy"].split("/"))
            if not os.path.isfile(path) or os.path.islink(path):
                continue
            try:
                text = _read_text(path, root=target_root)
            except (OSError, ValueError):
                continue
            cron, line, count = _cron_line_info(text)
            if count != 1:
                continue
            uses.setdefault(cron, []).append((target_name, entry["copy"], line))
    findings = []
    for cron, rows in sorted(uses.items()):
        if len(rows) <= 1:
            continue
        rows.sort()
        first_repo = rows[0][0]
        for repo_name, rel, line in rows[1:]:
            message = (
                "uses cron '%s' with %s; every carrier must use a different minute so the "
                "18 copies do not fire in the same minute"
                % (cron, ", ".join(sorted({row[0] for row in rows} - {repo_name})))
            )
            findings.append(_p65_finding_tuple(rel, line, message, repo_name))
    return findings


def check_p65_clones(root, replicas, repo_name="", table_path=None, canonical_dir=None, contract_path=None):
    """Return (findings, repos_checked, copies_checked) for rule P65."""
    clones = os.path.abspath(replicas)
    context, findings = _load_context(table_path, canonical_dir, contract_path)
    findings = [_as_p65_finding(item) for item in findings]
    if context is None:
        return _dedupe(findings), 0, 0
    entries, canonical_repo, table_abs, canonical_abs, contract_repos, canonical_hashes, canonical_paths = context
    if contract_repos is None:
        explicit = contract_path or os.path.join(canonical_abs, CONTRACT)
        try:
            contract_repos = set(contract_repos_from_file(explicit))
        except SharedTableError as error:
            findings.append(
                _p65_finding_tuple(os.path.basename(explicit), 1, str(error), "")
            )
            return _dedupe(findings), 0, 0
    if not os.path.isdir(clones):
        findings.append(
            _p65_finding_tuple(
                os.path.basename(clones) or "clones",
                1,
                "clones folder %s does not exist; P65 must check every contract repository" % clones,
                "",
            )
        )
        return _dedupe(findings), 0, 0
    targets = []
    seen = set()
    for listed in sorted(contract_repos):
        clone = find_clone(clones, listed)
        if clone is None:
            findings.append(
                _p65_finding_tuple(
                    "clones",
                    1,
                    "%s has no checkout in %s; P65 checks every contract repository that has a file at a shared path"
                    % (listed, clones),
                    "",
                )
            )
            continue
        real = os.path.realpath(clone)
        if real in seen:
            continue
        seen.add(real)
        targets.append((clone, listed))
    copies = 0
    canonical_cache = {}
    render_cache = {}
    for target_root, target_name in targets:
        for entry in entries:
            finding, existed = _p65_compare_entry_repo(
                entry, target_root, target_name, canonical_abs, canonical_cache, render_cache,
                canonical_repo,
            )
            if existed:
                copies += 1
            if finding is not None:
                findings.append(finding)
    findings.extend(_schedule_duplicate_findings(entries, targets))
    return _dedupe(findings), len(targets), copies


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
        findings.extend(_check_entry_for_repo(entry, root, repo_name, canonical_dir, canonical_cache, render_cache, canonical_repo))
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
    parser.add_argument(
        "--p65",
        action="store_true",
        help="run rule P65 on every contract checkout in --clones and print one summary line",
    )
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
    if args.p65:
        if not args.clones:
            print("Error: --p65 needs --clones DIR", file=sys.stderr)
            return 2
        try:
            findings, repo_count, copy_count = check_p65_clones(
                root, args.clones, repo_name=args.repo_name, table_path=args.table,
                canonical_dir=args.canonical_dir, contract_path=args.contract,
            )
        except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
            traceback.print_exc()
            print(failed_p65(error))
            print("drift")
            return 1
        for item in findings:
            print(_format(item))
        print(
            "%s (%d %s, %d %s, %d drift)"
            % (
                "ok" if not findings else "drift",
                repo_count,
                "repo" if repo_count == 1 else "repos",
                copy_count,
                "copy" if copy_count == 1 else "copies",
                len(findings),
            )
        )
        return 1 if findings else 0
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
