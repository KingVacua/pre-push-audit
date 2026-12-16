#!/usr/bin/env python3
"""Run the customer scan trial against the accepted baseline.

Usage:
    python3 scripts/customer_trial.py
    python3 scripts/customer_trial.py --update

The trial reads `config/customer-trial.json`, scans each repository with
`customer_scan.py`, and prints one line per repository: what it found now, what
was accepted, and the difference. It exits 1 when a repository gains a High or
Medium finding, or when a High or Medium count rises above the accepted
baseline. Low advice findings may move freely and do not fail the trial.

`--update` rewrites the stored numbers from the current scan and reports how
many repositories changed. The workflow never passes `--update`.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.request

import customer_scan

DEFAULT_CONFIG = "config/customer-trial.json"
LEVELS = ("high", "medium", "low")
COUNT_KEYS = ("findings", "high", "medium", "low")
# Customer folders hold private notes and reports, never workflow files.
IGNORED_PREFIXES = ("customers/",)


def _non_negative_int(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("%s must be a non-negative integer" % label)
    return value


def load_config(path):
    """Read the accepted baseline and return a list of repository entries."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("the config must be a JSON object")
    raw = data.get("repositories")
    if isinstance(raw, dict):
        items = []
        for repo, value in raw.items():
            if not isinstance(value, dict):
                raise ValueError("repository %s must be an object" % repo)
            item = dict(value)
            item.setdefault("repository", repo)
            items.append(item)
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError("the config needs a repositories list or object")

    entries = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each repository entry must be an object")
        repo = str(item.get("repository") or item.get("repo") or "").strip()
        owner, name = customer_scan.parse_repository(repo)
        repo = "%s/%s" % (owner, name)
        if repo in seen:
            raise ValueError("repository %s is listed more than once" % repo)
        seen.add(repo)
        levels = item.get("levels")
        if not isinstance(levels, dict):
            levels = item
        counts = {}
        for level in LEVELS:
            value = levels.get(level, item.get(level, 0))
            counts[level] = _non_negative_int(value, "%s %s" % (repo, level))
        findings = item.get("findings", sum(counts.values()))
        findings = _non_negative_int(findings, "%s findings" % repo)
        entries.append({"repository": repo, "findings": findings, "levels": counts})
    return entries


def write_config(path, entries, date):
    """Write the accepted baseline in the canonical format."""
    data = {
        "schema_version": 1,
        "updated": date,
        "repositories": [
            {
                "repository": entry["repository"],
                "findings": entry["findings"],
                "levels": {level: entry["levels"][level] for level in LEVELS},
            }
            for entry in entries
        ],
    }
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    os.replace(temp, path)


def counts_from_result(result):
    """Count findings by level from one customer_scan result."""
    counts = {"findings": 0, "high": 0, "medium": 0, "low": 0}
    for item in result.get("files", []):
        for row in item.get("findings", []):
            severity = row.get("severity")
            if severity in LEVELS:
                counts[severity] += 1
                counts["findings"] += 1
    return counts


def _ignored_path(path):
    """True for a path inside the top-level customers folder."""
    normalized = str(path or "").replace("\\", "/").lstrip("/")
    return normalized == "customers" or normalized.startswith(IGNORED_PREFIXES)


def scan_repository(repo, client, date=None):
    """Read and analyze one repository through the supplied client."""
    files, unreadable = client(repo)
    files = [item for item in (files or []) if not _ignored_path(item.get("path"))]
    unreadable = [
        item for item in (unreadable or []) if not _ignored_path(item.get("path"))
    ]
    result = customer_scan.analyze_repository(repo, files, unreadable, date=date)
    return counts_from_result(result)


def make_client(token=None):
    """Build the default GitHub client, using GH_TOKEN or GITHUB_TOKEN if set."""
    if token is None:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    token = str(token).strip()

    def opener(request, timeout=30):
        if token:
            request.add_header("Authorization", "Bearer " + token)
        return urllib.request.urlopen(request, timeout=timeout)

    def client(repo):
        return customer_scan.fetch_workflow_files(repo, opener=opener)

    return client


def format_counts(counts):
    return "%d (high %d, medium %d, low %d)" % (
        counts["findings"],
        counts["high"],
        counts["medium"],
        counts["low"],
    )


def format_line(row):
    if row["skipped"]:
        return "%s: skipped (%s)" % (row["repository"], row["reason"])
    return "%s: now %s; accepted %s; difference %s" % (
        row["repository"],
        format_counts(row["now"]),
        format_counts(row["accepted"]),
        format_counts(row["difference"]),
    )


def run_trial(entries, client, date=None):
    """Scan every configured repository and compare it with the baseline."""
    rows = []
    for entry in entries:
        repo = entry["repository"]
        try:
            now = scan_repository(repo, client, date=date)
        except Exception as error:  # noqa: BLE001 - one unreadable repo must not stop the trial
            reason = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
            rows.append({"repository": repo, "skipped": True, "reason": reason})
            continue
        accepted = {
            "findings": entry["findings"],
            "high": entry["levels"]["high"],
            "medium": entry["levels"]["medium"],
            "low": entry["levels"]["low"],
        }
        difference = {key: now[key] - accepted[key] for key in COUNT_KEYS}
        worse = now["high"] > accepted["high"] or now["medium"] > accepted["medium"]
        rows.append(
            {
                "repository": repo,
                "skipped": False,
                "now": now,
                "accepted": accepted,
                "difference": difference,
                "worse": worse,
            }
        )
    return rows


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(
        description="Run the customer scan trial against the accepted baseline."
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help="baseline config path (default: %s)" % DEFAULT_CONFIG,
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="rewrite the baseline with the current scan",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="date for the scan and updated baseline as YYYY-MM-DD",
    )
    args = parser.parse_args(argv)
    try:
        if args.date is not None:
            dt.date.fromisoformat(args.date)
        entries = load_config(args.config)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print("customer trial: %s" % error, file=sys.stderr)
        return 2

    if client is None:
        client = make_client()
    rows = run_trial(entries, client, date=args.date)

    print("Low advice findings may move freely and do not fail the trial.")
    for row in rows:
        print(format_line(row))

    skipped = sum(1 for row in rows if row["skipped"])
    if args.update:
        by_repo = {entry["repository"]: entry for entry in entries}
        changed = 0
        for row in rows:
            if row["skipped"]:
                continue
            entry = by_repo[row["repository"]]
            if any(row["now"][key] != row["accepted"][key] for key in COUNT_KEYS):
                changed += 1
                entry["findings"] = row["now"]["findings"]
                for level in LEVELS:
                    entry["levels"][level] = row["now"][level]
        date = args.date or dt.datetime.now(dt.timezone.utc).date().isoformat()
        try:
            write_config(args.config, entries, date)
        except OSError as error:
            print("customer trial: could not write %s: %s" % (args.config, error), file=sys.stderr)
            return 2
        print("Updated baseline: %d repositories changed." % changed)
        if skipped:
            print("Skipped %d repositories; their stored numbers were kept." % skipped)
        return 0

    worse = [row for row in rows if not row["skipped"] and row["worse"]]
    if worse:
        print("Trial failed: %d repositories got worse." % len(worse))
        return 1
    print("Trial passed: no repository got worse.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
