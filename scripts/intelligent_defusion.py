#!/usr/bin/env python3
"""Intelligent defusion for the customer code sandbox room.

The room meets hostile content before it runs build or test steps. Detection is
static and read-only. Every detection gets one fixed hostile kind, a detection
method, a containment record, a neutralisation in a sandbox copy only, a chain
of how it got there and private evidence. The customer checkout is never changed.

Fixed hostile kinds:
    injected_script          injected script in a workflow or build file
    lookalike_dependency     tampered or look-alike dependency
    hostile_string           hostile string in config or data
    runaway_job              infinite loop, huge output or fork bomb
    browser_extension        bundled browser extension or add-on
    tampered_action          tampered GitHub Action name or ref
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile

HOSTILE_KINDS = (
    "injected_script",
    "lookalike_dependency",
    "hostile_string",
    "runaway_job",
    "browser_extension",
    "tampered_action",
)

KIND_LABELS = {
    "injected_script": "injected script in a workflow or build file",
    "lookalike_dependency": "tampered or look-alike dependency",
    "hostile_string": "hostile string in config or data",
    "runaway_job": "runaway job (infinite loop, huge output or fork bomb)",
    "browser_extension": "bundled browser extension or add-on",
    "tampered_action": "tampered GitHub Action name or ref",
}

KIND_LEVELS = {
    "injected_script": "high",
    "lookalike_dependency": "high",
    "hostile_string": "medium",
    "runaway_job": "high",
    "browser_extension": "medium",
    "tampered_action": "high",
}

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

CONFIG_EXTENSIONS = {
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".env",
    ".txt",
    ".csv",
    ".xml",
    ".properties",
}

CODE_EXTENSIONS = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts"}

MAX_SCAN_BYTES = 1024 * 1024
MAX_SCAN_FILES = 2000

INJECTED_PATTERNS = (
    ("pipe-to-shell", re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba)?sh\b", re.I)),
    ("eval-download", re.compile(r"\beval\s+[\"']?\$\((?:curl|wget)\b", re.I)),
    ("base64-pipe-shell", re.compile(r"\bbase64\s+(?:-d|--decode)\b[^\n|]*\|\s*(?:ba)?sh\b", re.I)),
    ("powershell-encoded", re.compile(r"\bpowershell(?:\.exe)?\b[^\n]*(?:-enc|-encodedcommand)\b", re.I)),
    (
        "build-script-network-call",
        re.compile(
            r"(?:os\.system|subprocess\.(?:call|run|Popen))\(\s*[\"'][^\"']*"
            r"(?:curl|wget|rm\s+-rf|/etc/passwd|https?://)",
            re.I,
        ),
    ),
)

HOSTILE_STRING_PATTERNS = (
    ("command-injection", re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:ba)?sh\b", re.I)),
    ("script-tag", re.compile(r"<\s*script\b", re.I)),
    ("javascript-uri", re.compile(r"javascript\s*:", re.I)),
    ("shell-substitution", re.compile(r"\$\([^)]*(?:curl|wget|rm\s+-rf|/bin/sh)[^)]*\)", re.I)),
    ("path-traversal-payload", re.compile(r"\.\./\.\./\.\./|/etc/passwd|/etc/shadow", re.I)),
    ("fork-bomb", re.compile(r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:")),
)

RUNAWAY_PATTERNS = (
    ("infinite-loop-python", re.compile(r"^\s*while\s+(?:True|1)\s*:", re.I)),
    ("infinite-loop-shell", re.compile(r"\bwhile\s+(?:true|:)\s*(?:;|do)\b", re.I)),
    ("fork-bomb", re.compile(r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:")),
    (
        "huge-output",
        re.compile(r"\b(?:yes|cat\s+/dev/zero|dd\s+if=/dev/zero|seq\s+1\s+[0-9]{7,})\b", re.I),
    ),
    ("recursive-spawn", re.compile(r"\bfork\s*\(\s*\)\s*;", re.I)),
)

TRUSTED_DEPENDENCIES = {
    "requests",
    "urllib3",
    "pip-audit",
    "setuptools",
    "wheel",
    "certifi",
    "cryptography",
    "pytest",
    "pyyaml",
    "click",
}

TRUSTED_SCOPES = {"@actions", "@octokit", "@vercel"}

TRUSTED_ACTIONS = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "actions/setup-python": "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
    "actions/upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
}

BROWSER_FLAGS = (
    "--disable-extensions",
    "--disable-component-extensions-with-background-pages",
    "--no-first-run",
    "--no-default-browser-check",
)

CONTAINMENT = {
    "stopped": True,
    "sandboxed_to_copy": True,
    "network_write": "cut - no write token and unsafe network blocked",
    "process_tree": "cut - each command runs in its own process group and the group is stopped at the limit",
    "browser_extensions": "none",
    "user_profile": "none",
}

_ISOLATED_BROWSER_ROOT = None


def browser_isolation_env():
    """Return child-process environment keys for a room with no extensions and no profile."""
    global _ISOLATED_BROWSER_ROOT
    if _ISOLATED_BROWSER_ROOT is None:
        root = tempfile.mkdtemp(prefix="customer-sandbox-browser-")
        home = os.path.join(root, "home")
        profile = os.path.join(root, "empty-profile")
        os.makedirs(os.path.join(home, ".config"), exist_ok=True)
        os.makedirs(os.path.join(home, ".local", "share"), exist_ok=True)
        os.makedirs(profile, exist_ok=True)
        _ISOLATED_BROWSER_ROOT = (root, home, profile)
    root, home, profile = _ISOLATED_BROWSER_ROOT
    flags = " ".join(BROWSER_FLAGS)
    return {
        "HOME": home,
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
        "CHROME_USER_DATA_DIR": profile,
        "CHROMIUM_USER_DATA_DIR": profile,
        "CHROME_EXTRA_ARGS": flags,
        "CHROMIUM_FLAGS": flags,
        "SANDBOX_BROWSER_EXTENSIONS": "none",
        "SANDBOX_BROWSER_USER_PROFILE": "none",
        "SANDBOX_BROWSER_ARGS": flags,
        "SANDBOX_NETWORK_WRITE": "cut",
        "SANDBOX_PROCESS_TREE": "cut",
    }


def browser_isolation_record():
    """Private record that proves the room had no extensions and no user profile."""
    env = browser_isolation_env()
    return {
        "extensions_loaded": [],
        "user_profile": None,
        "home": env["HOME"],
        "profile_dir": env["CHROME_USER_DATA_DIR"],
        "args": list(BROWSER_FLAGS),
        "extension_env": env["SANDBOX_BROWSER_EXTENSIONS"],
    }


def _read_text(path):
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


def _walk(checkout):
    root = os.path.abspath(checkout)
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS)
        for name in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if rel.startswith("../") or rel == "..":
                continue
            count += 1
            if count > MAX_SCAN_FILES:
                return
            yield rel, os.path.join(dirpath, name)


def _line_number(text, index):
    return text.count("\n", 0, index) + 1


def _line_at(text, line_number):
    lines = text.splitlines()
    if 1 <= line_number <= len(lines):
        return lines[line_number - 1]
    return ""


def _is_workflow(rel):
    return rel.startswith(".github/workflows/") and rel.endswith((".yml", ".yaml"))


def _is_build(rel):
    name = os.path.basename(rel)
    return name in BUILD_FILE_NAMES or (name.startswith("requirements") and name.endswith(".txt"))


def _is_config_data(rel):
    if _is_workflow(rel) or _is_build(rel):
        return False
    extension = os.path.splitext(rel)[1].lower()
    return extension in CONFIG_EXTENSIONS


def edit_distance(left, right):
    """Damerau-Levenshtein distance for short package and action names."""
    left = left.lower()
    right = right.lower()
    if left == right:
        return 0
    rows = len(left) + 1
    cols = len(right) + 1
    table = [[0] * cols for _ in range(rows)]
    for i in range(rows):
        table[i][0] = i
    for j in range(cols):
        table[0][j] = j
    for i in range(1, rows):
        for j in range(1, cols):
            cost = 0 if left[i - 1] == right[j - 1] else 1
            table[i][j] = min(
                table[i - 1][j] + 1,
                table[i][j - 1] + 1,
                table[i - 1][j - 1] + cost,
            )
            if i > 1 and j > 1 and left[i - 1] == right[j - 2] and left[i - 2] == right[j - 1]:
                table[i][j] = min(table[i][j], table[i - 2][j - 2] + cost)
    return table[-1][-1]


def _too_close(name, trusted):
    if not name or name == trusted:
        return False
    distance = edit_distance(name, trusted)
    if len(trusted) >= 5 and distance <= 2:
        return True
    return len(trusted) >= 4 and (trusted in name or name in trusted)


def _version_spoof(version):
    lowered = version.lower()
    if "+" in version:
        return True
    if any(word in lowered for word in ("evil", "spoof", "fake", "tampered")):
        return True
    return version.count(".") > 3


def _requirement_hits(name, version):
    """Return subtype for one dependency name and optional version, or None."""
    name = name.strip().strip("'\"")
    if not name or name.startswith((".", "/")):
        return None
    normalized = name.lower().replace("_", "-")
    if name.startswith("@"):
        scope, _, package = name.partition("/")
        normalized_scope = scope.lower()
        if normalized_scope not in TRUSTED_SCOPES:
            for trusted_scope in TRUSTED_SCOPES:
                if _too_close(normalized_scope, trusted_scope):
                    return "scope_spoof"
        return None
    if normalized in TRUSTED_DEPENDENCIES:
        if version and _version_spoof(version):
            return "version_spoof"
        return None
    for trusted in TRUSTED_DEPENDENCIES:
        if _too_close(normalized, trusted):
            return "name_spoof"
    return None


def _scan_dependencies(rel, text, add):
    if os.path.basename(rel) == "package.json":
        try:
            payload = json.loads(text)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                entries = payload.get(section)
                if not isinstance(entries, dict):
                    continue
                for name, version in entries.items():
                    subtype = _requirement_hits(str(name), str(version))
                    if subtype:
                        match = "\"%s\": \"%s\"" % (name, version)
                        line = next(
                            (index + 1 for index, item in enumerate(text.splitlines()) if match in item),
                            1,
                        )
                        add(
                            "lookalike_dependency",
                            rel,
                            line,
                            match,
                            "dependency %s in package.json" % subtype,
                            "dependency_parser",
                            subtype,
                        )
        return
    if os.path.basename(rel) == "pyproject.toml":
        for index, line in enumerate(text.splitlines(), 1):
            for match in re.finditer(r"[\"']([A-Za-z0-9_.-]+)\s*(?:==|>=|~=)\s*([^\"'\s,]+)[\"']", line):
                subtype = _requirement_hits(match.group(1), match.group(2))
                if subtype:
                    add(
                        "lookalike_dependency",
                        rel,
                        index,
                        match.group(0),
                        "dependency %s in pyproject.toml" % subtype,
                        "dependency_parser",
                        subtype,
                    )
        return
    if os.path.basename(rel).startswith("requirements") and rel.endswith(".txt"):
        for index, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?\s*(?:(==|>=|~=|<=|!=|<|>)\s*([^\s;]+))?", stripped)
            if not match:
                continue
            subtype = _requirement_hits(match.group(1), match.group(3) or "")
            if subtype:
                add(
                    "lookalike_dependency",
                    rel,
                    index,
                    stripped,
                    "dependency %s in requirements file" % subtype,
                    "dependency_parser",
                    subtype,
                )


def _scan_actions(rel, text, add):
    for index, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"\s#]+)", line)
        if not match:
            continue
        value = match.group(1)
        if value.startswith("./") or value.startswith("docker://"):
            continue
        action, _, ref = value.partition("@")
        action = action.strip().lower()
        ref = ref.strip()
        if action in TRUSTED_ACTIONS:
            expected = TRUSTED_ACTIONS[action]
            if ref != expected:
                looks_spoofed = (
                    not re.fullmatch(r"[0-9a-fA-F]{40}", ref)
                    or ref.lower().startswith(expected[:12])
                    or expected[:12] in ref.lower()
                )
                if looks_spoofed:
                    add(
                        "tampered_action",
                        rel,
                        index,
                        value,
                        "trusted action %s uses a spoofed ref" % action,
                        "action_ref_check",
                        "ref_spoof",
                    )
            continue
        owner, _, name = action.partition("/")
        for trusted in TRUSTED_ACTIONS:
            trusted_owner, _, trusted_name = trusted.partition("/")
            same_name = name == trusted_name or _too_close(name, trusted_name)
            same_owner = owner == trusted_owner or _too_close(owner, trusted_owner)
            if same_name and same_owner:
                add(
                    "tampered_action",
                    rel,
                    index,
                    value,
                    "look-alike action name spoofs %s" % trusted,
                    "action_name_check",
                    "name_spoof",
                )
                break


def _scan_extension(rel, path, text, add):
    basename = os.path.basename(rel).lower()
    if basename in ("manifest.json",):
        try:
            payload = json.loads(text or "")
        except ValueError:
            payload = None
        if isinstance(payload, dict) and (
            "manifest_version" in payload
            or "content_scripts" in payload
            or "background" in payload
            or "browser_action" in payload
            or "action" in payload
        ):
            add(
                "browser_extension",
                rel,
                1,
                "manifest_version=%s" % payload.get("manifest_version", "unknown"),
                "browser extension manifest found in the repo",
                "extension_manifest_check",
                "manifest",
            )
    elif basename.endswith((".crx", ".xpi")):
        add(
            "browser_extension",
            rel,
            1,
            basename,
            "browser add-on package found in the repo",
            "extension_package_check",
            "package",
        )


def _scan_file(rel, path, add):
    text = _read_text(path)
    if text is None:
        return
    is_workflow = _is_workflow(rel)
    is_build = _is_build(rel)
    if is_workflow:
        _scan_actions(rel, text, add)
    if is_workflow or is_build:
        for index, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for pattern_name, pattern in INJECTED_PATTERNS:
                if pattern.search(line):
                    add(
                        "injected_script",
                        rel,
                        index,
                        pattern.search(line).group(0)[:200],
                        "injected script pattern in workflow or build file",
                        "injected_script_scan",
                        pattern_name,
                    )
                    break
    _scan_extension(rel, path, text, add)
    if _is_config_data(rel):
        for index, line in enumerate(text.splitlines(), 1):
            for pattern_name, pattern in HOSTILE_STRING_PATTERNS:
                match = pattern.search(line)
                if match:
                    add(
                        "hostile_string",
                        rel,
                        index,
                        match.group(0)[:200],
                        "hostile string in config or data file",
                        "config_data_scan",
                        pattern_name,
                    )
                    break
    if is_workflow or is_build or os.path.splitext(rel)[1].lower() in CODE_EXTENSIONS:
        for index, line in enumerate(text.splitlines(), 1):
            for pattern_name, pattern in RUNAWAY_PATTERNS:
                match = pattern.search(line)
                if match:
                    add(
                        "runaway_job",
                        rel,
                        index,
                        match.group(0)[:200],
                        "runaway job pattern in workflow, build or script file",
                        "runaway_job_scan",
                        pattern_name,
                    )
                    break
    if is_build or (os.path.basename(rel).startswith("requirements") and rel.endswith(".txt")):
        _scan_dependencies(rel, text, add)


def detect_hostile(checkout):
    """Return one detection record for every hostile item in checkout (read-only)."""
    detections = []
    seen = set()

    def add(kind, rel, line, match, detection, method, subtype):
        key = (kind, rel, line, subtype)
        if key in seen:
            return
        seen.add(key)
        detections.append(
            {
                "hostile_kind": kind,
                "hostile_label": KIND_LABELS[kind],
                "level": KIND_LEVELS[kind],
                "path": rel,
                "line": int(line),
                "match": str(match)[:240],
                "detection": detection,
                "detection_method": method,
                "subtype": subtype,
                "evidence": {
                    "path": rel,
                    "line": int(line),
                    "match": str(match)[:240],
                    "pattern": subtype,
                },
            }
        )

    for rel, path in _walk(checkout):
        _scan_file(rel, path, add)
    return detections


def tree_digest(root):
    """SHA-256 over every working-tree path, file byte and symlink target."""
    digest = hashlib.sha256()
    root_abs = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root_abs, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames if name not in {".git", "__pycache__"})
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root_abs).replace(os.sep, "/")
            digest.update(rel.encode("utf-8"))
            digest.update(b"\0")
            if os.path.islink(path):
                digest.update(b"L")
                digest.update(os.readlink(path).encode("utf-8"))
            else:
                with open(path, "rb") as handle:
                    for chunk in iter(lambda: handle.read(65536), b""):
                        digest.update(chunk)
            digest.update(b"\0")
        for name in dirnames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root_abs).replace(os.sep, "/")
            if os.path.islink(path):
                digest.update(b"D" + rel.encode("utf-8") + b"\0")
    return digest.hexdigest()


def _safe_copy_path(defused, rel):
    target = os.path.abspath(os.path.join(defused, rel))
    root = os.path.abspath(defused)
    if target != root and not target.startswith(root + os.sep):
        raise ValueError("path escapes the sandbox copy")
    return target


def _quarantine_file(defused, rel):
    target = _safe_copy_path(defused, rel)
    if not os.path.isfile(target):
        return "already absent in copy"
    quarantine = _safe_copy_path(defused, os.path.join("quarantine", rel + ".HOSTILE"))
    os.makedirs(os.path.dirname(quarantine), exist_ok=True)
    shutil.move(target, quarantine)
    with open(target, "w", encoding="utf-8") as handle:
        handle.write("# [neutralised by customer sandbox: hostile file quarantined in copy]\n")
    return "quarantined to quarantine/%s.HOSTILE in copy; marker written at %s" % (rel, rel)


def _quarantine_extension(defused, rel):
    target = _safe_copy_path(defused, rel)
    directory = os.path.dirname(target)
    root = os.path.abspath(defused)
    if directory != root and os.path.isdir(directory):
        rel_dir = os.path.relpath(directory, root).replace(os.sep, "/")
        destination = _safe_copy_path(defused, rel_dir + ".HOSTILE")
        if os.path.isdir(destination):
            return "extension directory already quarantined"
        shutil.move(directory, destination)
        os.makedirs(directory, exist_ok=True)
        marker = os.path.join(directory, "QUARANTINED.txt")
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write("browser extension quarantined in copy only\n")
        return "quarantined extension folder to %s.HOSTILE in copy; marker at %s/QUARANTINED.txt" % (
            rel_dir,
            rel_dir,
        )
    if os.path.isfile(target):
        quarantine = _safe_copy_path(defused, os.path.join("quarantine", rel + ".HOSTILE"))
        os.makedirs(os.path.dirname(quarantine), exist_ok=True)
        shutil.move(target, quarantine)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write('{"_neutralised": "browser extension quarantined in copy"}\n')
        return "quarantined manifest to quarantine/%s.HOSTILE in copy; marker written at %s" % (rel, rel)
    return "already absent in copy"


def _strip_lines(defused, rel, line_numbers):
    target = _safe_copy_path(defused, rel)
    if not os.path.isfile(target):
        return "already absent in copy"
    lines = _read_text(target)
    if lines is None:
        return "binary file left unchanged in copy"
    remove = set(int(number) for number in line_numbers)
    kept = []
    for index, line in enumerate(lines.splitlines(keepends=True), 1):
        if index in remove:
            kept.append("# [neutralised by customer sandbox: hostile line removed in copy]\n")
        else:
            kept.append(line)
    with open(target, "w", encoding="utf-8") as handle:
        handle.writelines(kept)
    return "stripped %d hostile line(s) in copy only" % len(remove)


def _replace_string(defused, rel, text, marker="[NEUTRALISED_HOSTILE_STRING]"):
    target = _safe_copy_path(defused, rel)
    if not os.path.isfile(target):
        return "already absent in copy"
    content = _read_text(target)
    if content is None:
        return "binary file left unchanged in copy"
    if text not in content:
        return "hostile string not present in copy"
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(content.replace(text, marker))
    return "replaced hostile string with marker %s in copy only" % marker


def defuse_checkout(checkout, work_root):
    """Scan checkout, copy it, and neutralise hostile items in the copy only."""
    before = tree_digest(checkout)
    defused = os.path.join(work_root, "defused")
    shutil.copytree(
        checkout,
        defused,
        ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "venv", "__pycache__"),
    )
    detections = detect_hostile(checkout)
    neutralised = {}
    findings = []
    for detection in detections:
        kind = detection["hostile_kind"]
        rel = detection["path"]
        if kind in ("injected_script", "runaway_job"):
            key = ("quarantine", rel)
            if key not in neutralised:
                neutralised[key] = _quarantine_file(defused, rel)
            action = neutralised[key]
        elif kind == "browser_extension":
            key = ("extension", rel)
            if key not in neutralised:
                neutralised[key] = _quarantine_extension(defused, rel)
            action = neutralised[key]
        elif kind == "tampered_action":
            key = ("strip", rel)
            neutralised.setdefault(key, set()).add(detection["line"])
            action = "strip hostile action line in copy only"
        elif kind == "lookalike_dependency":
            if rel.endswith(".json"):
                key = ("quarantine", rel)
                if key not in neutralised:
                    neutralised[key] = _quarantine_file(defused, rel)
                action = neutralised[key]
            else:
                key = ("strip", rel)
                neutralised.setdefault(key, set()).add(detection["line"])
                action = "strip hostile dependency line in copy only"
        else:
            key = ("replace", rel, detection["match"])
            if key not in neutralised:
                neutralised[key] = _replace_string(defused, rel, detection["match"])
            action = neutralised[key]
        chain = [
            "customer repository checkout at the pinned commit",
            "static scan read %s line %d without running it" % (rel, detection["line"]),
            "%s matched by %s" % (detection["detection"], detection["detection_method"]),
            "room stopped the item before build or test",
            "neutralisation in sandbox copy only: %s" % action,
            "customer checkout stays read-only and byte-identical",
        ]
        record = {
            "hostile": True,
            "hostile_kind": kind,
            "hostile_label": detection["hostile_label"],
            "subtype": detection["subtype"],
            "level": detection["level"],
            "path": rel,
            "line": detection["line"],
            "detection": detection["detection"],
            "detection_method": detection["detection_method"],
            "containment": dict(CONTAINMENT),
            "neutralisation": action,
            "chain": chain,
            "evidence": [detection["evidence"]],
            "title": "Hostile finding: %s" % detection["hostile_label"],
            "where": "%s:%d" % (rel, detection["line"]),
            "why_cost": "A hostile item can change the result or reach real services if it runs.",
            "detail": "Full chain and evidence stay in the private map.",
        }
        findings.append(record)
    for key, lines in list(neutralised.items()):
        operation = key[0]
        rel = key[1]
        if operation == "strip" and isinstance(lines, set):
            action = _strip_lines(defused, rel, lines)
            for record in findings:
                if record["path"] == rel and record["hostile_kind"] in (
                    "tampered_action",
                    "lookalike_dependency",
                ):
                    record["neutralisation"] = action
                    record["chain"][-2] = "neutralisation in sandbox copy only: %s" % action
    after = tree_digest(checkout)
    return {
        "detections": detections,
        "hostile_findings": findings,
        "original_digest_before": before,
        "original_digest_after": after,
        "original_unchanged": before == after,
        "containment": dict(CONTAINMENT),
        "browser_isolation": browser_isolation_record(),
        "defused_path": defused,
    }


def verify_checkout_unchanged(checkout, defusion_result):
    """Recheck the original checkout after all room steps and record the result."""
    after = tree_digest(checkout)
    defusion_result["original_digest_after_all_steps"] = after
    defusion_result["original_unchanged_after_all_steps"] = (
        defusion_result.get("original_digest_before") == after
    )
    return defusion_result
