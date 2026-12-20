#!/usr/bin/env python3
"""Map workflow schedule minutes across contract repositories (rule P60).

The default mode reads every `.github/workflows/*.yml` and `*.yaml` file in
each repository of `contract/contract.json` through the GitHub API, read-only.
For each repository it makes one bounded tarball request with a small timeout
and a size cap. Each cron line is expanded to the set of `(hour, minute)` pairs
it fires at in UTC, including `*`, lists, ranges and step values.

A clash is two workflows in the same repository firing at the same
`(hour, minute)`. The plain output prints one line per clash with the
repository, the two workflow files, the minute and the cron text, then a
per-repository busiest-minute table. A file or repository that cannot be read
or parsed prints a plain line and never looks clean. The exit code is 1 when
there is any clash, parse error or API error, and 0 when the map is clean.

`--json` prints the same report as one machine-readable object. `--repo
owner/name` scans one repository through the API. A positional checkout path
checks one local checkout without an API call; `scripts/check_all.py` uses
`check_repo()` for rule P60 on each repository in the workflow checker.

P17 stays as it is. P17 checks scheduled workflows in a checkout, including
the day fields; P60 adds the ecosystem-wide minute map and the before-PR view.
`scripts/pr_preflight.py` calls `scan_local_repo()` from this file, so P60 and
the preflight share the one `scan_repo()` cron expansion and clash function.

Usage:
    python3 scripts/schedule_map.py [--contract contract/contract.json] [--json]
    python3 scripts/schedule_map.py --repo KingVacua/Orca [--json]
    python3 scripts/schedule_map.py <repo-root> [--repo-name owner/name] [--json]

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tarfile
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
sys.path.insert(0, HERE)

import workflow_text  # noqa: E402

RULE = "P60"
CAUSE = "K-79"
REQUEST_TIMEOUT = 30
MAX_TARBALL_BYTES = 32 * 1024 * 1024
MAX_WORKFLOW_BYTES = 1024 * 1024
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
WORKFLOW_RE = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")


class ScheduleMapError(RuntimeError):
    """Base error for a schedule map that cannot run."""


class ApiError(ScheduleMapError):
    """The GitHub API or its archive response could not be read."""


class CronError(ValueError):
    """A cron line is not valid five-field cron syntax."""


def short_reason(error, limit=240):
    """Collapse one error to a short plain line."""
    text = " ".join(str(error).split())
    if len(text) > limit:
        text = text[: max(0, limit - 3)].rstrip() + "..."
    return text


def expand_field(field, low, high, name="field"):
    """Expand one cron field into a set of integers.

    Handles `*`, comma lists, ranges, step values and a single value with a
    step. Out-of-range values, zero steps and malformed parts raise CronError.
    """
    text = str(field).strip()
    if not text:
        raise CronError("empty %s field" % name)
    out = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise CronError("empty part in %s field %r" % (name, field))
        step = 1
        has_step = "/" in part
        base = part
        if has_step:
            base, step_text = part.split("/", 1)
            if not step_text.isdigit() or int(step_text) <= 0:
                raise CronError("bad step %r in %s field" % (step_text, name))
            step = int(step_text)
        if base == "*":
            first, last = low, high
        elif "-" in base:
            bits = base.split("-", 1)
            if not all(bit.isdigit() for bit in bits):
                raise CronError("bad range %r in %s field" % (base, name))
            first, last = int(bits[0]), int(bits[1])
        elif base.isdigit():
            first = int(base)
            last = high if has_step else first
        else:
            raise CronError("bad value %r in %s field" % (base, name))
        if first < low or last > high or first > last:
            raise CronError(
                "value %r out of range %d-%d in %s field"
                % (part, low, high, name)
            )
        out.update(range(first, last + 1, step))
    if not out:
        raise CronError("empty %s field %r" % (name, field))
    return out


def parse_cron(cron):
    """Return the set of (hour, minute) UTC pairs a five-field cron fires at.

    Date fields are validated but do not remove an hour/minute pair: the map
    answers whether two workflows share a clock minute on any day.
    """
    text = str(cron).strip()
    fields = text.split()
    if len(fields) != 5:
        raise CronError("cron must have 5 fields, got %d: %r" % (len(fields), text))
    minutes = expand_field(fields[0], 0, 59, "minute")
    hours = expand_field(fields[1], 0, 23, "hour")
    expand_field(fields[2], 1, 31, "day of month")
    expand_field(fields[3], 1, 12, "month")
    expand_field(fields[4], 0, 7, "day of week")
    return {(hour, minute) for hour in hours for minute in minutes}


def schedules_from_doc(doc):
    """Return (cron, line) pairs under `on.schedule` for one parsed workflow."""
    triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
    if not isinstance(triggers, dict):
        return []
    node = triggers.get("schedule")
    if node is None:
        return []
    if not isinstance(node, list):
        raise CronError("on.schedule must be a list")
    out = []
    for index, item in enumerate(node):
        if not isinstance(item, dict) or "cron" not in item:
            raise CronError("on.schedule item %d has no cron" % (index + 1))
        raw = item.get("cron")
        if raw is None:
            raise CronError("on.schedule item %d has no cron" % (index + 1))
        cron = str(raw).strip()
        if not cron:
            raise CronError("on.schedule item %d has an empty cron" % (index + 1))
        line = doc.line(
            ("on", "schedule", index, "cron"),
            doc.line(("on", "schedule"), doc.line(("on",), 1)),
        )
        out.append((cron, int(line)))
    return out


def scan_repo(repo, files, read_errors=None):
    """Build the schedule map for one repository from path -> bytes.

    This is the one shared scan function: P60 and `scripts/pr_preflight.py`
    both call it through `scan_local_repo()` (the API path calls it directly).
    """
    parse_errors = list(read_errors or [])
    workflows = []
    for rel in sorted(files):
        raw = files[rel]
        if len(raw) > MAX_WORKFLOW_BYTES:
            parse_errors.append(
                {
                    "repo": repo,
                    "file": rel,
                    "message": "file is larger than the %d-byte limit"
                    % MAX_WORKFLOW_BYTES,
                }
            )
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            parse_errors.append(
                {
                    "repo": repo,
                    "file": rel,
                    "message": "not valid UTF-8: %s" % short_reason(error),
                }
            )
            continue
        try:
            doc = workflow_text.load_yaml(text)
            schedules = schedules_from_doc(doc)
            parsed = []
            for cron, line in schedules:
                parsed.append((cron, line, parse_cron(cron)))
        except Exception as error:  # noqa: BLE001 - one unparsable file is a plain line
            parse_errors.append(
                {
                    "repo": repo,
                    "file": rel,
                    "message": short_reason(error),
                }
            )
            continue
        workflows.append({"file": rel, "crons": parsed})

    per_minute = {}
    for workflow in workflows:
        rel = workflow["file"]
        for cron, line, pairs in workflow["crons"]:
            for hour, minute in pairs:
                key = "%02d:%02d" % (hour, minute)
                slot = per_minute.setdefault(key, {})
                info = slot.setdefault(rel, {"crons": set(), "line": line})
                info["crons"].add(cron)

    minutes = []
    clashes = []
    for minute in sorted(per_minute):
        slots = per_minute[minute]
        names = sorted(slots)
        minutes.append(
            {"minute": minute, "workflows": len(names), "files": names}
        )
        for index, file_a in enumerate(names):
            for file_b in names[index + 1 :]:
                crons_a = sorted(slots[file_a]["crons"])
                crons_b = sorted(slots[file_b]["crons"])
                text_a = ", ".join(crons_a)
                text_b = ", ".join(crons_b)
                shared = text_a == text_b
                cron_text = text_a if shared else "%s | %s" % (text_a, text_b)
                clashes.append(
                    {
                        "repo": repo,
                        "minute": minute,
                        "file_a": file_a,
                        "file_b": file_b,
                        "workflows": [file_a, file_b],
                        "crons_a": crons_a,
                        "crons_b": crons_b,
                        "cron_text": cron_text,
                        "shared_cron": shared,
                        "line": int(slots[file_b]["line"]),
                        "line_a": int(slots[file_a]["line"]),
                    }
                )
    if minutes:
        busiest = sorted(
            minutes, key=lambda item: (-item["workflows"], item["minute"])
        )[0]
        busiest = {
            "minute": busiest["minute"],
            "workflows": busiest["workflows"],
            "files": list(busiest["files"]),
        }
    else:
        busiest = {"minute": None, "workflows": 0, "files": []}
    return {
        "repo": repo,
        "workflows": len(workflows),
        "clashes": clashes,
        "busiest": busiest,
        "minutes": minutes,
        "parse_errors": parse_errors,
        "error": None,
    }


def local_workflow_files(root):
    """Return (files, read_errors) for one local checkout."""
    folder = os.path.join(root, ".github", "workflows")
    files = {}
    errors = []
    if not os.path.isdir(folder):
        return files, errors
    for name in sorted(os.listdir(folder)):
        if not name.endswith((".yml", ".yaml")):
            continue
        path = os.path.join(folder, name)
        rel = ".github/workflows/" + name
        if os.path.islink(path):
            errors.append(
                {
                    "repo": "",
                    "file": rel,
                    "message": "workflow file is a symbolic link",
                }
            )
            continue
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as handle:
                raw = handle.read(MAX_WORKFLOW_BYTES + 1)
        except OSError as error:
            errors.append(
                {
                    "repo": "",
                    "file": rel,
                    "message": "cannot read workflow: %s" % short_reason(error),
                }
            )
            continue
        files[rel] = raw
    return files, errors


def scan_local_repo(root, repo_name=""):
    """Scan one local checkout without using the API."""
    root = os.path.abspath(root)
    files, errors = local_workflow_files(root)
    for error in errors:
        error["repo"] = repo_name
    return scan_repo(repo_name, files, errors)


def tarball_workflow_files(payload):
    """Read only `.github/workflows/*.yml` and `*.yaml` from a gzip tarball."""
    files = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            for member in archive:
                if not member.isfile():
                    continue
                name = member.name.replace("\\", "/")
                while name.startswith("./"):
                    name = name[2:]
                if name.startswith(".github/workflows/"):
                    rel = name
                else:
                    parts = name.split("/", 1)
                    if len(parts) != 2:
                        continue
                    rel = parts[1]
                if not WORKFLOW_RE.match(rel):
                    continue
                handle = archive.extractfile(member)
                if handle is None:
                    continue
                files[rel] = handle.read(MAX_WORKFLOW_BYTES + 1)
    except (tarfile.TarError, OSError, EOFError) as error:
        raise ApiError(
            "cannot read repository archive: %s" % short_reason(error)
        ) from error
    return files


class Client:
    """Read-only GitHub API client with one bounded tarball call per repo."""

    def __init__(self, token=None, base="https://api.github.com", timeout=REQUEST_TIMEOUT):
        self.token = token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
        self.base = base.rstrip("/")
        self.timeout = timeout

    def get_tarball(self, repo):
        """Fetch one repository tarball with a bounded timeout and size."""
        path = "/repos/%s/tarball" % repo
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-schedule-map",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(
            self.base + path, headers=headers, method="GET"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read(MAX_TARBALL_BYTES + 1)
        except urllib.error.HTTPError as error:
            raise ApiError("HTTP %d on GET %s" % (error.code, path)) from error
        except Exception as error:  # noqa: BLE001 - one repo failure is a plain line
            raise ApiError(
                "%s: %s" % (type(error).__name__, short_reason(error))
            ) from error
        if len(body) > MAX_TARBALL_BYTES:
            raise ApiError(
                "the archive on GET %s is larger than the %d-byte size limit"
                % (path, MAX_TARBALL_BYTES)
            )
        return body


def scan_api_repo(repo, client):
    """Scan one repository through the API and never raise past this call."""
    try:
        payload = client.get_tarball(repo)
        if not isinstance(payload, (bytes, bytearray)):
            raise ApiError("the archive response is not bytes")
        files = tarball_workflow_files(bytes(payload))
        return scan_repo(repo, files)
    except Exception as error:  # noqa: BLE001 - API failure is one plain line
        if not isinstance(error, ApiError):
            error = ApiError("%s: %s" % (type(error).__name__, short_reason(error)))
        return {
            "repo": repo,
            "workflows": 0,
            "clashes": [],
            "busiest": {"minute": None, "workflows": 0, "files": []},
            "minutes": [],
            "parse_errors": [],
            "error": short_reason(error),
        }


def build_report(results):
    """Return the full JSON-ready report for one or more repo results."""
    summary = {
        "repos": len(results),
        "workflows": sum(item["workflows"] for item in results),
        "clashes": sum(len(item["clashes"]) for item in results),
        "parse_errors": sum(len(item["parse_errors"]) for item in results),
        "api_errors": sum(1 for item in results if item.get("error")),
    }
    return {
        "schema_version": 1,
        "rule": RULE,
        "cause": CAUSE,
        "repos": results,
        "summary": summary,
    }


def scan_contract(contract_path, client=None, only_repo=None):
    """Scan every contract repo or one named repo through the API."""
    if only_repo is not None and not REPO_RE.match(str(only_repo)):
        raise ScheduleMapError(
            "--repo must be owner/name, got %r" % only_repo
        )
    repos = None
    if only_repo is None or os.path.isfile(contract_path):
        try:
            with open(contract_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            raise ScheduleMapError(
                "cannot read contract %s: %s" % (contract_path, short_reason(error))
            ) from error
        repos_obj = data.get("repos") if isinstance(data, dict) else None
        if only_repo is None:
            if not isinstance(repos_obj, dict) or not repos_obj:
                raise ScheduleMapError(
                    "contract %s has no repos object" % contract_path
                )
            repos = list(repos_obj)
        elif isinstance(repos_obj, dict) and only_repo in repos_obj:
            repos = [only_repo]
        else:
            repos = [only_repo]
    else:
        repos = [only_repo]
    client = client or Client()
    results = [scan_api_repo(repo, client) for repo in repos]
    return build_report(results)


def clash_line(clash):
    """Return the one plain line for one clash."""
    cron = (
        "shared cron: %s" % clash["cron_text"]
        if clash["shared_cron"]
        else "cron: %s" % clash["cron_text"]
    )
    return "%s: %s and %s clash at %s UTC (%s)" % (
        clash["repo"],
        clash["file_a"],
        clash["file_b"],
        clash["minute"],
        cron,
    )


def plain_lines(report):
    """Return the plain report: errors, clash lines and busiest table."""
    lines = []
    for item in report["repos"]:
        if item.get("error"):
            lines.append(
                "%s: %s API error: %s" % (item["repo"], RULE, item["error"])
            )
        for error in item["parse_errors"]:
            lines.append(
                "%s: %s: %s cannot parse workflow: %s"
                % (item["repo"], error["file"], RULE, error["message"])
            )
    for item in report["repos"]:
        for clash in item["clashes"]:
            lines.append(clash_line(clash))
    lines.append("Busiest minute by repository:")
    lines.append("| Repository | Busiest minute (UTC) | Workflows | Files |")
    lines.append("| --- | --- | --- | --- |")
    for item in report["repos"]:
        if item.get("error"):
            lines.append("| %s | error | - | - |" % item["repo"])
            continue
        busiest = item["busiest"]
        if busiest["minute"]:
            lines.append(
                "| %s | %s | %d | %s |"
                % (
                    item["repo"],
                    busiest["minute"],
                    busiest["workflows"],
                    ", ".join(busiest["files"]),
                )
            )
        else:
            lines.append("| %s | - | 0 | - |" % item["repo"])
    summary = report["summary"]
    lines.append(
        "%d clashes, %d parse errors, %d API errors across %d repositories."
        % (
            summary["clashes"],
            summary["parse_errors"],
            summary["api_errors"],
            summary["repos"],
        )
    )
    return lines


def report_exit_code(report):
    """Return 1 when anything is a clash or an error, else 0."""
    summary = report["summary"]
    return (
        1
        if summary["clashes"] or summary["parse_errors"] or summary["api_errors"]
        else 0
    )


def check_repo(root, repo_name=""):
    """Return P60 findings as tuples for scripts/check_all.py."""
    result = scan_local_repo(root, repo_name)
    findings = []
    for error in result["parse_errors"]:
        label = (
            "%s/%s" % (repo_name, error["file"]) if repo_name else error["file"]
        )
        findings.append(
            (
                label,
                1,
                RULE,
                "cannot parse workflow: %s" % error["message"],
            )
        )
    for clash in result["clashes"]:
        label = (
            "%s/%s" % (repo_name, clash["file_b"])
            if repo_name
            else clash["file_b"]
        )
        cron = (
            "shared cron: %s" % clash["cron_text"]
            if clash["shared_cron"]
            else "cron: %s" % clash["cron_text"]
        )
        message = "%s and %s fire at %s UTC together (%s)." % (
            clash["file_a"],
            clash["file_b"],
            clash["minute"],
            cron,
        )
        findings.append((label, int(clash["line"]), RULE, message))
    unique, seen = [], set()
    for finding in findings:
        if finding in seen:
            continue
        seen.add(finding)
        unique.append(finding)
    unique.sort(key=lambda item: (item[0], item[1], item[2]))
    return unique


def print_report(report, as_json=False):
    """Print the report as JSON or plain lines."""
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for line in plain_lines(report):
            print(line)


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(
        description="Map workflow schedule minutes across contract repositories (P60)."
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=None,
        help="local repository checkout to scan without an API call",
    )
    parser.add_argument(
        "--repo",
        dest="repo_full",
        default=None,
        help="one repository owner/name to scan through the API",
    )
    parser.add_argument(
        "--repo-name",
        default="",
        help="output prefix for a local checkout, for example owner/name",
    )
    parser.add_argument(
        "--contract",
        default=DEFAULT_CONTRACT,
        help="path to contract/contract.json (default: contract/contract.json)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print JSON instead of plain lines",
    )
    args = parser.parse_args(argv)
    if args.root and args.repo_full:
        print(
            "Error: give either a checkout path or --repo, not both",
            file=sys.stderr,
        )
        return 2
    if args.root:
        root = os.path.abspath(args.root)
        if not os.path.isdir(root):
            print(
                "Error: repository path is not a directory: %s" % args.root,
                file=sys.stderr,
            )
            return 2
        repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
        report = build_report([scan_local_repo(root, repo_name)])
        print_report(report, args.json)
        return report_exit_code(report)
    try:
        report = scan_contract(
            args.contract, client=client, only_repo=args.repo_full
        )
    except ScheduleMapError as error:
        print("Error: %s" % short_reason(error), file=sys.stderr)
        return 2
    print_report(report, args.json)
    return report_exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
