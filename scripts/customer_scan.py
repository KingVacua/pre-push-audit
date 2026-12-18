#!/usr/bin/env python3
"""Scan a public GitHub repository's workflows and write a customer report.

Usage:
    python3 scripts/customer_scan.py owner/repo --out-dir reports/samples

The scan reads `.github/workflows/*.yml` and `*.yaml` through the public GitHub
API. It needs no token and never writes to the scanned repository. It writes
two files in the output folder: `<owner>-<repo>.md` and `<owner>-<repo>.json`.

The checks reuse the rules already kept in `check_workflows.py`,
`hardening_rules.py` and `check_workflow_state.py`:

    - every action uses a full 40-character commit ID;
    - the top permission block starts empty;
    - no write permission is granted at the top level;
    - every workflow has Purpose and State header lines;
    - schedules do not use a range with a step;
    - no workflow is parked or in an unknown state.

A file that cannot be read is named in the report, and the scan continues.
Findings are reported at one of three levels: High, Medium or Low.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import check_workflow_state
import check_workflows
import hardening_rules

API = "https://api.github.com"
WORKFLOW_DIR = ".github/workflows"
USER_AGENT = "kingvacua-customer-scan"
SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}
RANGE_STEP = re.compile(r"(?:^|,)\d+-\d+/\d+")
REPO_PART = re.compile(r"^[A-Za-z0-9._-]+$")
MAX_REPO_PART_LENGTH = 100
# Customer folders hold private notes and reports, never workflow files.
IGNORED_PREFIXES = ("customers/",)

CHECKS = [
    "Every action is pinned to a full commit ID.",
    "Every workflow declares permissions at the top or on every job.",
    "No workflow grants write permission at the top level.",
    "Every workflow has a Purpose line and a State line (advice).",
    "No schedule uses a range with a step.",
    "No workflow is parked or in an unknown state.",
]


class ScanError(RuntimeError):
    """The repository could not be listed or read."""


def parse_repository(value):
    """Return (owner, name) for an `owner/name` value, or raise ValueError."""
    text = str(value or "").strip()
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.strip().strip("/")
    parts = text.split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError("repository must be written as owner/repo")
    owner, name = parts
    if not REPO_PART.fullmatch(owner) or not REPO_PART.fullmatch(name):
        raise ValueError("repository must be written as owner/repo")
    if (
        len(owner) > MAX_REPO_PART_LENGTH
        or len(name) > MAX_REPO_PART_LENGTH
        or owner in (".", "..")
        or name in (".", "..")
    ):
        raise ValueError("repository must be written as owner/repo")
    if owner.upper().startswith("EXAMPLE-") or name.upper().startswith("EXAMPLE-"):
        return owner, name
    return owner.lower(), name.lower()


def _ignored_path(path):
    """True for a path inside the top-level customers folder."""
    normalized = str(path or "").replace("\\", "/").lstrip("/")
    return normalized == "customers" or normalized.startswith(IGNORED_PREFIXES)


def _json_request(url, opener):
    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
    )
    with opener(request, timeout=30) as response:
        raw = response.read()
    text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
    return json.loads(text) if text else {}


def _plain_http_error(error):
    """A short reason that is safe to show in a customer report."""
    if isinstance(error, urllib.error.HTTPError):
        return "GitHub returned HTTP %d" % int(error.code)
    if isinstance(error, urllib.error.URLError):
        return "the network request failed"
    if isinstance(error, TimeoutError):
        return "the request timed out"
    return "the file could not be read"


def _decode_file(payload):
    """Return the text of a contents API file payload."""
    if not isinstance(payload, dict):
        raise ValueError("the file response is not valid")
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("the file has no readable content")
    encoding = str(payload.get("encoding") or "").lower()
    if encoding != "base64":
        raise ValueError("the file content is not in the expected format")
    try:
        return base64.b64decode(content).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise ValueError("the file content is not valid text")


def fetch_workflow_files(repo, opener=None):
    """Read the workflow files of a public repository without writing to it.

    Returns `(files, unreadable)` where `files` is a list of
    `{"path": ... , "text": ...}` and `unreadable` is a list of
    `{"path": ..., "reason": ...}`. A file that fails is named, and the
    remaining files are still read.
    """
    owner, name = parse_repository(repo)
    opener = opener or urllib.request.urlopen
    base = "%s/repos/%s/%s" % (API, urllib.parse.quote(owner), urllib.parse.quote(name))
    listing_url = "%s/contents/%s" % (base, urllib.parse.quote(WORKFLOW_DIR, safe="/"))
    try:
        listing = _json_request(listing_url, opener)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise ScanError(_plain_http_error(error)) from error
        # The repository may exist with no workflow folder. Check the
        # repository itself so a missing repository is not called clean.
        try:
            _json_request(base, opener)
        except Exception as repo_error:  # noqa: BLE001 - report a clear scan failure
            raise ScanError(_plain_http_error(repo_error)) from repo_error
        return [], []
    except Exception as error:  # noqa: BLE001 - a scan failure must be clear
        raise ScanError(_plain_http_error(error)) from error

    if not isinstance(listing, list):
        return [], []

    files = []
    unreadable = []
    for item in listing:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "file":
            continue
        item_path = str(item.get("path") or "")
        if _ignored_path(item_path):
            continue
        if not item_path.endswith((".yml", ".yaml")):
            continue
        file_url = "%s/contents/%s" % (base, urllib.parse.quote(item_path, safe="/"))
        try:
            payload = _json_request(file_url, opener)
            text = _decode_file(payload)
        except Exception as error:  # noqa: BLE001 - one unreadable file must not stop the scan
            unreadable.append({"path": item_path, "reason": _plain_http_error(error)})
            continue
        files.append({"path": item_path, "text": text})
    files.sort(key=lambda item: item["path"])
    unreadable.sort(key=lambda item: item["path"])
    return files, unreadable


def _finding(line, severity, title, detail, fix):
    """One finding in the shape shared by the JSON and Markdown reports."""
    return {
        "line": int(line),
        "severity": severity,
        "title": title,
        "detail": detail,
        "fix": fix,
    }


def _action_findings(doc):
    """Turn the existing action-pin rule into plain customer findings."""
    out = []
    for line, _rule, message in check_workflows.check_p2(doc):
        no_ref = re.fullmatch(
            r"action (.+?) has no ref\. Pin it to the full 40-character commit SHA\.",
            message,
        )
        moving = re.fullmatch(
            r"action (.+?) is pinned to '(.+?)', which can move\. "
            r"Pin it to the full 40-character commit SHA\.",
            message,
        )
        if no_ref:
            action = no_ref.group(1)
            out.append(
                _finding(
                    line,
                    "high",
                    "Action is not pinned to a full commit ID",
                    "Action `%s` has no version." % action,
                    "Pin `%s` to a full 40-character commit ID." % action,
                )
            )
        elif moving:
            action, ref = moving.group(1), moving.group(2)
            out.append(
                _finding(
                    line,
                    "high",
                    "Action is not pinned to a full commit ID",
                    "Action `%s` is pinned to `%s`, which can move." % (action, ref),
                    "Pin `%s` to a full 40-character commit ID." % action,
                )
            )
        else:
            out.append(
                _finding(
                    line,
                    "high",
                    "Action is not pinned to a full commit ID",
                    "An action in this workflow does not use a full 40-character commit ID.",
                    "Pin every action to a full 40-character commit ID.",
                )
            )
    return out


def _top_permissions(doc):
    """Return (present, empty, writes, line) for the top permission block.

    `writes` is a list of `(scope, line)` pairs. The repository's small YAML
    reader keeps one-line maps such as `permissions: {contents: read}` as text,
    so both mapping forms are handled here.
    """
    if "permissions" not in doc.data:
        return False, False, [], doc.line(("jobs",), 1)
    line = doc.line(("permissions",), 1)
    value = doc.data.get("permissions")
    if isinstance(value, dict):
        if not value:
            return True, True, [], line
        writes = []
        for scope, permission in value.items():
            if not isinstance(permission, str):
                continue
            if permission.strip().lower() == "write":
                writes.append((str(scope), doc.line(("permissions", scope), line)))
        return True, False, writes, line
    if isinstance(value, str):
        text = value.strip()
        if text in ("{}", "{ }"):
            return True, True, [], line
        if text.lower() == "write-all":
            return True, False, [("all", line)], line
        if text.startswith("{") and text.endswith("}"):
            inner = text[1:-1].strip()
            if not inner:
                return True, True, [], line
            writes = []
            for part in inner.split(","):
                if ":" not in part:
                    continue
                scope, permission = part.split(":", 1)
                if permission.strip().strip("'\"").lower() == "write":
                    writes.append((scope.strip().strip("'\""), line))
            return True, False, writes, line
        return True, False, [], line
    return True, False, [], line


def _reusable_only(doc):
    """True when a workflow runs only when another workflow calls it."""
    triggers = doc.data.get("on")
    if isinstance(triggers, str):
        events = {triggers}
    elif isinstance(triggers, list):
        events = {item for item in triggers if isinstance(item, str)}
    elif isinstance(triggers, dict):
        events = set(triggers)
    else:
        events = set()
    return events == {"workflow_call"}


def _permission_findings(doc):
    """Check permissions are declared and no write is granted at the top."""
    present, empty, writes, line = _top_permissions(doc)
    if not present:
        # Reuse the existing repository rule: a workflow passes when every job
        # declares its own permissions, even without a top-level block.
        missing = hardening_rules.check_p11(doc)
        if not missing:
            return []
        if _reusable_only(doc):
            return [
                _finding(
                    missing[0][0],
                    "low",
                    "Reusable workflow has no permission block (advice)",
                    "Advice only. This reusable workflow declares no permissions. It gets the "
                    "permissions of the job that calls it, or the repository default if the "
                    "caller sets none. Check every caller, or declare the permissions here.",
                    "Declare only the permissions this workflow needs at the top or on each job.",
                )
            ]
        message = missing[0][2]
        match = re.search(r"job\(s\) (.*?) get the repository default token scope", message)
        jobs = match.group(1) if match else "one or more jobs"
        return [
            _finding(
                missing[0][0],
                "medium",
                "Permission block is missing",
                "This workflow has no top permission block, and these jobs have none: %s. "
                "They get the repository default token scope." % jobs,
                "Add `permissions: {}` at the top and give each job only the permissions it needs.",
            )
        ]
    if writes:
        line_number = writes[0][1]
        scopes = ", ".join("`%s: write`" % scope for scope, _line in writes)
        if any(scope == "all" for scope, _line in writes):
            detail = "The top permission block grants write access to every permission for every job."
        else:
            detail = "The top permission block grants write access (%s) to every job." % scopes
        return [
            _finding(
                line_number,
                "high",
                "Write permission is granted at the workflow level",
                detail,
                "Set the top permission block to `permissions: {}` and grant write access only on the job that needs it.",
            )
        ]
    if not empty:
        detail = "Advice only. The top permission block is not empty, so it gives permissions to every job."
        value = doc.data.get("permissions")
        if isinstance(value, dict) and value:
            pairs = []
            for scope, permission in value.items():
                if isinstance(permission, str):
                    pairs.append("%s: %s" % (scope, permission.strip()))
            if pairs:
                detail = (
                    "Advice only. The top permission block is not empty (%s), so it gives "
                    "permissions to every job. Read-only permissions at the top are a common "
                    "style choice." % ", ".join(pairs)
                )
        elif isinstance(value, str) and value.strip() not in ("{}", "{ }"):
            detail = (
                "Advice only. The top permission block is not empty (`%s`), so it gives "
                "permissions to every job. Read-only permissions at the top are a common "
                "style choice." % value.strip()
            )
        return [
            _finding(
                line,
                "low",
                "Top permission block is not empty (advice)",
                detail,
                "If you want tighter limits, start with `permissions: {}` and give each job only the permissions it needs.",
            )
        ]
    return []


def _cron_findings(doc):
    """Flag any schedule field that uses a range with a step."""
    out = []
    for cron in hardening_rules.crons_of(doc):
        fields = cron.split()
        if not any(RANGE_STEP.search(field) for field in fields):
            continue
        line = hardening_rules._cron_line(doc, cron)
        out.append(
            _finding(
                line,
                "medium",
                "Schedule uses a range with a step",
                "The schedule expression `%s` uses a range with a step, which GitHub may stop running." % cron,
                "List the minutes or hours explicitly, or use a step with `*` (for example, `*/6`).",
            )
        )
    return out


def _state_finding(line, message):
    """Turn one finding from the existing workflow-state rule into plain words."""
    if "has no one-line purpose" in message:
        return _finding(
            line,
            "low",
            "Missing Purpose line",
            "Advice only. This workflow has no Purpose line. It is a style convention, not a security problem.",
            "Add a top comment line starting with `# Purpose:` that says what the workflow does.",
        )
    if "has no state" in message:
        return _finding(
            line,
            "low",
            "Missing State line",
            "Advice only. This workflow has no State line. It is a style convention, not a security problem.",
            "Add a top comment line starting with `# State:` and set it to `live` or `gated`.",
        )
    if "more than one state line" in message:
        return _finding(
            line,
            "medium",
            "Workflow state is unknown",
            "This workflow has more than one State line.",
            "Keep one State line and set it to `live` or `gated`.",
        )
    if "has state '" in message:
        match = re.search(r"has state '(.*?)'", message)
        value = match.group(1) if match else ""
        detail = "The State line uses the value `%s`, which is not a known state." % value
        return _finding(
            line,
            "medium",
            "Workflow state is unknown",
            detail,
            "Set the State line to `live` for a working workflow or `gated` for one that waits on a switch.",
        )
    if "marked parked" in message:
        return _finding(
            line,
            "medium",
            "Workflow is parked",
            "This workflow is marked parked, so it does not run.",
            "Restore it to live with a real trigger, or delete it if it is no longer needed.",
        )
    if "marked gated" in message:
        return _finding(
            line,
            "medium",
            "Gated workflow has no switch named",
            "The workflow is marked gated but does not name the switch or secret it waits on.",
            "Name it on a `Gate:` line, such as `vars.NAME` or `secrets.NAME`, or mark the workflow live.",
        )
    if "marked live" in message:
        return _finding(
            line,
            "low",
            "Workflow is marked live but only starts by hand (advice)",
            "Advice only. The workflow is marked live but has no automatic trigger. "
            "A workflow that is only meant to start by hand can be a deliberate choice.",
            "If the workflow should run by itself, add a push, pull request or schedule "
            "trigger. If it is only meant to start by hand, ignore this advice.",
        )
    return _finding(
        line,
        "medium",
        "Workflow state needs attention",
        "The workflow state or its header needs attention.",
        "Use a Purpose line and a State line that names a supported state, with the matching switch details.",
    )


def _state_findings(files):
    """Run the existing header/state rule on a temporary copy, one result per file."""
    per_file = {item["path"]: [] for item in files}
    if not files:
        return per_file
    with tempfile.TemporaryDirectory() as root:
        for item in files:
            rel = item["path"].replace("\\", "/").lstrip("/")
            if not rel.startswith(".github/workflows/"):
                rel = WORKFLOW_DIR + "/" + rel
            target = os.path.join(root, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(item["text"])
        raw = check_workflow_state.check_findings(root, "")
    for label, line, _rule, message in raw:
        rel = str(label).replace("\\", "/")
        if rel not in per_file:
            continue
        per_file[rel].append(_state_finding(line, message))
    for item in files:
        rel = item["path"].replace("\\", "/").lstrip("/")
        if not rel.startswith(".github/workflows/"):
            rel = WORKFLOW_DIR + "/" + rel
        states = check_workflow_state._status_lines(
            item["text"], check_workflow_state.STATE
        )
        parked = len(states) == 1 and states[0][1].strip().lower() == "parked"
        if parked and rel in per_file:
            if not any(row["title"] == "Workflow is parked" for row in per_file[rel]):
                per_file[rel].append(
                    _finding(
                        states[0][0],
                        "medium",
                        "Workflow is parked",
                        "This workflow is marked parked, so it does not run.",
                        "Restore it to live with a real trigger, or delete it if it is no longer needed.",
                    )
                )
    return per_file


def analyze_repository(repo, files, unreadable=None, date=None):
    """Build the complete customer report data for one repository.

    `files` is a list of `{"path": ..., "text": ...}` read from the repository.
    `unreadable` is an optional list of `{"path": ..., "reason": ...}`.
    """
    owner, name = parse_repository(repo)
    full_name = "%s/%s" % (owner, name)
    when = date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    ordered = []
    seen = set()
    for item in files or []:
        path = str(item.get("path") or "").replace("\\", "/").lstrip("/")
        if not path or _ignored_path(path):
            continue
        if not path.startswith(".github/workflows/"):
            path = WORKFLOW_DIR + "/" + path
        if path in seen:
            continue
        seen.add(path)
        ordered.append({"path": path, "text": item.get("text") or ""})
    ordered.sort(key=lambda item: item["path"])

    unreadable_rows = []
    for item in unreadable or []:
        path = str(item.get("path") or "").replace("\\", "/").lstrip("/")
        if not path or _ignored_path(path):
            continue
        unreadable_rows.append(
            {"path": path, "reason": str(item.get("reason") or "the file could not be read")}
        )
    unreadable_rows.sort(key=lambda item: item["path"])

    state_results = _state_findings(ordered)
    report_files = []
    total = 0
    worst = "none"
    for item in ordered:
        path = item["path"]
        try:
            doc = check_workflows.load_yaml(item["text"])
        except Exception:  # noqa: BLE001 - one unreadable workflow must not stop the scan
            doc = check_workflows.load_yaml("")
        findings = []
        findings.extend(_action_findings(doc))
        findings.extend(_permission_findings(doc))
        findings.extend(_cron_findings(doc))
        findings.extend(state_results.get(path, []))
        findings.sort(key=lambda row: (row["line"], -SEVERITY_ORDER[row["severity"]], row["title"]))
        report_files.append({"path": path, "findings": findings})
        total += len(findings)
        for row in findings:
            if worst == "none" or SEVERITY_ORDER[row["severity"]] > SEVERITY_ORDER[worst]:
                worst = row["severity"]

    return {
        "repository": full_name,
        "repository_url": "https://github.com/%s/%s" % (owner, name),
        "date": when,
        "summary": {
            "files_read": len(report_files),
            "findings": total,
            "worst_level": worst,
            "files_unreadable": len(unreadable_rows),
        },
        "checks": list(CHECKS),
        "files": report_files,
        "unreadable_files": unreadable_rows,
    }


def summary_line(result):
    """The one-line summary at the top of every report."""
    summary = result["summary"]
    files_word = "file" if summary["files_read"] == 1 else "files"
    findings_word = "finding" if summary["findings"] == 1 else "findings"
    worst = summary["worst_level"]
    worst_text = worst.capitalize() if worst != "none" else "None"
    parts = [
        "Read %d workflow %s." % (summary["files_read"], files_word),
        "Found %d %s." % (summary["findings"], findings_word),
        "Worst level: %s." % worst_text,
    ]
    if summary.get("files_unreadable"):
        unreadable = summary["files_unreadable"]
        noun = "file" if unreadable == 1 else "files"
        parts.append("Could not read %d %s." % (unreadable, noun))
    elif summary["findings"] == 0:
        if summary["files_read"] == 0:
            parts.append("Passed: no workflow files were found.")
        else:
            parts.append("Passed: no problems found.")
    return " ".join(parts)


def render_markdown(result, note=""):
    """Render the report data as a plain Markdown report."""
    lines = [
        "# Workflow report for %s" % result["repository"],
        "",
        "Repository: %s" % result["repository_url"],
        "Date: %s" % result["date"],
        "",
    ]
    note_text = " ".join(str(note or "").split())
    if note_text:
        lines.extend(["Note: %s" % note_text, ""])
    lines.extend([
        "**%s**" % summary_line(result),
        "",
        "## What was checked",
        "",
    ])
    for item in result["checks"]:
        lines.append("- %s" % item)
    lines.extend(["", "## Files read", ""])
    if result["files"]:
        for item in result["files"]:
            lines.append("- `%s`" % item["path"])
    else:
        lines.append("- None.")
    if result["unreadable_files"]:
        lines.extend(["", "## Files that could not be read", ""])
        for item in result["unreadable_files"]:
            lines.append(
                "- `%s`: %s. The rest of the scan continued. Check that the file is public "
                "and readable, then run the scan again."
                % (item["path"], item["reason"])
            )
    lines.extend(["", "## Findings", ""])
    if result["summary"]["findings"] == 0:
        lines.append("No problems were found in the workflow files that were read.")
        if result["unreadable_files"]:
            lines.append("")
            lines.append("Some files could not be read, so the scan could not check them.")
    else:
        for item in result["files"]:
            lines.extend(["### `%s`" % item["path"], ""])
            if not item["findings"]:
                lines.append("No findings in this file.")
                lines.append("")
                continue
            for row in item["findings"]:
                lines.append(
                    "- **%s, line %d: %s**"
                    % (row["severity"].capitalize(), row["line"], row["title"])
                )
                lines.append("  %s" % row["detail"])
                lines.append("  **What to do:** %s" % row["fix"])
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_json(result):
    """Render the report data as JSON."""
    return json.dumps(result, indent=2, ensure_ascii=False) + "\n"


def report_slug(repo):
    """A safe file stem for one repository."""
    owner, name = parse_repository(repo)
    return re.sub(r"[^A-Za-z0-9._-]", "-", "%s-%s" % (owner, name))


def write_reports(result, out_dir, note=""):
    """Write the Markdown and JSON report files and return their paths."""
    os.makedirs(out_dir, exist_ok=True)
    stem = report_slug(result["repository"])
    markdown_path = os.path.join(out_dir, stem + ".md")
    json_path = os.path.join(out_dir, stem + ".json")
    with open(markdown_path, "w", encoding="utf-8") as handle:
        handle.write(render_markdown(result, note=note))
    with open(json_path, "w", encoding="utf-8") as handle:
        handle.write(render_json(result))
    return markdown_path, json_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Scan one public repository's workflows and write a customer report."
    )
    parser.add_argument("repo", help="public repository as owner/repo")
    parser.add_argument(
        "--out-dir",
        default="reports",
        help="folder for the Markdown and JSON reports (default: reports)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="report date as YYYY-MM-DD (default: today in UTC)",
    )
    args = parser.parse_args(argv)
    try:
        owner, name = parse_repository(args.repo)
        repo = "%s/%s" % (owner, name)
        if args.date is not None:
            dt.date.fromisoformat(args.date)
    except ValueError as error:
        print("customer scan: %s" % error, file=sys.stderr)
        return 2
    try:
        files, unreadable = fetch_workflow_files(repo)
    except Exception as error:  # noqa: BLE001 - print one clear error, do not trace back
        print("customer scan: %s" % error, file=sys.stderr)
        return 2
    result = analyze_repository(repo, files, unreadable, date=args.date)
    markdown_path, json_path = write_reports(result, args.out_dir)
    print(summary_line(result))
    print("Report: %s" % markdown_path)
    print("Data: %s" % json_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
