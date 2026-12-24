#!/usr/bin/env python3
"""Repository Organizer switch and dry-run report (P90, P91).

The organizer is off by default. It reads `config/organizer.json`:

    {
      "schema_version": 1,
      "enabled": false,                 <- master switch
      "repositories": [
        {"repository": "owner/name", "enabled": false, "host": "github"},
        {"repository": "local/app", "enabled": false, "host": "folder",
         "path": "/path/to/app"}
      ]
    }

A repository is on only when the master switch and its own switch are both
true. When a repository is off, the script prints one line saying so and does
nothing else. The `host` value defaults to `github` when it is omitted. An
unknown host is refused with one plain line.

The rules live in `organizer_core.py` and read a plain folder of files. The
adapters in `organizer_hosts.py` read one folder on disk or one GitHub
repository, and the report shape and plain lines are the same for both.

This piece is read-only. It sends GET requests only to GitHub and writes
nothing anywhere, inside or outside this repository.

When a GitHub repository watched by the service (in `uptime/repos.txt`) has
no entry in the organizer settings, the run prints one plain line saying it is
not listed for the organizer.

Usage:
    python3 scripts/repo_organizer.py --dry-run
    python3 scripts/repo_organizer.py --dry-run --settings config/organizer.json
    python3 scripts/repo_organizer.py --dry-run --today 2026-12-24

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import datetime  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402

import organizer_core as core  # noqa: E402
import organizer_hosts as hosts  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SETTINGS = os.path.join(ROOT, "config", "organizer.json")
DEFAULT_WATCHED = os.path.join(ROOT, "uptime", "repos.txt")
SCHEMA_VERSION = 1
QUIET_DAYS = 30
SETTINGS_KEYS = {"schema_version", "enabled", "repositories"}
REPO_ENTRY_KEYS = {"repository", "enabled", "host", "path"}
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FOLDER_LABEL_RE = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?$")
DEFAULT_LABELS = hosts.DEFAULT_LABELS
OrganizerError = core.OrganizerError


def _check_bool(value, label):
    if not isinstance(value, bool):
        raise OrganizerError("%s must be true or false, got %r." % (label, value))
    return value


def load_settings(path):
    """Return validated settings, or None when the settings file is missing."""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as error:
        raise OrganizerError("cannot read settings file %s: %s." % (path, error)) from error
    except ValueError as error:
        raise OrganizerError("settings file %s is not valid JSON: %s." % (path, error)) from error
    if not isinstance(data, dict):
        raise OrganizerError("settings file %s must be a JSON object." % path)
    unknown = sorted(set(data) - SETTINGS_KEYS)
    if unknown:
        raise OrganizerError(
            "settings file %s has unknown keys: %s." % (path, ", ".join(unknown))
        )
    version = data.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise OrganizerError(
            "settings file %s schema_version must be %d." % (path, SCHEMA_VERSION)
        )
    if "enabled" not in data:
        raise OrganizerError("settings file %s must have a master enabled switch." % path)
    master = _check_bool(data.get("enabled"), "master enabled switch in %s" % path)
    raw_repos = data.get("repositories")
    if not isinstance(raw_repos, list):
        raise OrganizerError(
            "settings file %s must have a repositories list with one switch per repository."
            % path
        )
    repositories = []
    seen = set()
    for index, entry in enumerate(raw_repos, 1):
        label = "repository entry %d in %s" % (index, path)
        if not isinstance(entry, dict):
            raise OrganizerError("%s must be a JSON object." % label)
        unknown = sorted(set(entry) - REPO_ENTRY_KEYS)
        if unknown:
            raise OrganizerError(
                "%s has unknown keys: %s." % (label, ", ".join(unknown))
            )
        host = entry.get("host", "github")
        if not isinstance(host, str) or host not in hosts.HOSTS:
            raise OrganizerError(
                "%s host %r is not known; use github or folder." % (label, host)
            )
        name = entry.get("repository")
        if not isinstance(name, str):
            raise OrganizerError(
                "%s repository must be owner/name, got %r." % (label, name)
            )
        if host == "github":
            if not REPO_NAME_RE.match(name):
                raise OrganizerError(
                    "%s repository must be owner/name, got %r." % (label, name)
                )
        elif not FOLDER_LABEL_RE.match(name):
            raise OrganizerError(
                "%s repository must be a plain name or owner/name, got %r." % (label, name)
            )
        if name in seen:
            raise OrganizerError("%s lists %s more than once." % (label, name))
        seen.add(name)
        if "enabled" not in entry:
            raise OrganizerError("%s for %s must have an enabled switch." % (label, name))
        enabled = _check_bool(entry.get("enabled"), "enabled switch for %s" % name)
        folder_path = entry.get("path")
        if folder_path is not None and not isinstance(folder_path, str):
            raise OrganizerError("%s path must be a string for %s." % (label, name))
        if host == "folder" and (not isinstance(folder_path, str) or not folder_path.strip()):
            raise OrganizerError("folder host for %s needs a folder path." % name)
        repositories.append(
            {
                "repository": name,
                "enabled": enabled,
                "host": host,
                "path": folder_path,
            }
        )
    return {"master": master, "repositories": repositories}


def parse_today(value):
    """Return a UTC date from YYYY-MM-DD, or today when value is None."""
    if not value:
        return datetime.datetime.now(datetime.timezone.utc).date()
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as error:
        raise OrganizerError("--today must be YYYY-MM-DD, got %r." % value) from error


def load_watched(path, required=False):
    """Return the watched GitHub repository list from uptime/repos.txt."""
    if not os.path.isfile(path):
        if required:
            raise OrganizerError("watched repository list %s does not exist." % path)
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            return [
                line.strip()
                for line in handle
                if line.strip() and not line.strip().startswith("#")
            ]
    except OSError as error:
        raise OrganizerError("cannot read watched repository list %s: %s." % (path, error)) from error


def _resolve_folder(path):
    if os.path.isabs(path):
        return path
    return os.path.join(ROOT, path)


def _off_lines(settings):
    lines = []
    for entry in settings["repositories"]:
        repo = entry["repository"]
        if not settings["master"]:
            lines.append("%s: off - master switch is off; nothing to do." % repo)
        else:
            lines.append("%s: off - repository switch is off; nothing to do." % repo)
    return lines


def _guard_lines(settings, watched):
    listed = {entry["repository"] for entry in settings["repositories"]}
    return [
        "%s: not listed for the organizer; add an entry to the organizer settings." % repo
        for repo in watched
        if repo not in listed
    ]


def main(argv=None, fetch=None, environ=None):
    """Run the organizer dry run. Return 0 on a report, 2 on a bad setting or read."""
    parser = argparse.ArgumentParser(
        description="Repository Organizer switch and read-only dry-run report (P90, P91)."
    )
    parser.add_argument(
        "--settings",
        default=DEFAULT_SETTINGS,
        help="path to config/organizer.json (default: repo settings file)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the report; this piece writes nothing anywhere",
    )
    parser.add_argument(
        "--today",
        default=None,
        help="UTC date YYYY-MM-DD used for the 30-day quiet test (default: today)",
    )
    parser.add_argument(
        "--watched",
        default=None,
        help="path to the watched repository list (default: uptime/repos.txt for the service settings)",
    )
    args = parser.parse_args(argv)
    if fetch is None:
        fetch = hosts._http_get
    env = os.environ if environ is None else environ
    token = env.get("GITHUB_TOKEN") or env.get("GH_TOKEN") or ""
    try:
        settings = load_settings(args.settings)
        if settings is None:
            print(
                "Repository Organizer: settings file not found at %s; "
                "organizer is off for every repository." % args.settings
            )
            return 0
        today = parse_today(args.today)
        watch_service = bool(args.watched) or (
            os.path.abspath(args.settings) == os.path.abspath(DEFAULT_SETTINGS)
        )
        watched = []
        if watch_service:
            watched = load_watched(args.watched or DEFAULT_WATCHED, required=bool(args.watched))
        guard_lines = _guard_lines(settings, watched)
        if not settings["master"]:
            for line in _off_lines(settings):
                print(line)
            for line in guard_lines:
                print(line)
            return 0
        if not args.dry_run:
            print("Repository Organizer: dry run only; no changes are written.")
        for entry in settings["repositories"]:
            repo = entry["repository"]
            if not entry["enabled"]:
                print("%s: off - repository switch is off; nothing to do." % repo)
                continue
            if entry["host"] == "folder":
                facts = hosts.folder_facts(_resolve_folder(entry["path"]))
            else:
                facts = hosts.github_facts(repo, token, today, fetch)
            for line in core.build_report_lines(repo, facts, entry["host"]):
                print(line)
        for line in guard_lines:
            print(line)
        return 0
    except OrganizerError as error:
        print("Repository Organizer: %s" % error)
        return 2


if __name__ == "__main__":
    sys.exit(main())
