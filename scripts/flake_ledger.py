#!/usr/bin/env python3
"""Record flaky checks in plans/knowledge/flakes.json.

A flake is a failed workflow run on main followed later by a success of the
same workflow on the same commit. The code did not change, so the red run is
not a break and the green run is not a fix.

For one repository (`--repo owner/name`) or every repository in the contract
(`--all-repos`), this script reads the newest completed runs on main, groups
them by commit and workflow, finds every group that ended failed and then
ended success later, reads the failing run's log tail to extract the failing
Python test and assertion line, and appends one row per group to the ledger.
Existing rows are never removed or rewritten except that an open row becomes
`closed` after 20 runs on a later commit without the same test flaking again.

It also keeps one issue titled `Flaky checks in the last 30 days` in the
target issue repository, updated in place, with a table by repository and test
and counts. The issue is opened only when a test flaked twice or more in the
last 30 days. No issue is opened per flake.

Usage:
    python3 scripts/flake_ledger.py --repo KingVacua/pre-push-audit
    python3 scripts/flake_ledger.py --all-repos --contract contract/contract.json

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import os
import re
import sys
import urllib.parse

import ecosystem_report
import open_repeat_issues
import report_safety as safety

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONTRACT = os.path.join(HERE, "..", "contract", "contract.json")
DEFAULT_LEDGER = os.path.join("plans", "knowledge", "flakes.json")
DEFAULT_ISSUE_REPO = "KingVacua/pre-push-audit"
ISSUE_TITLE = "Flaky checks in the last 30 days"
WINDOW_DAYS = 30
CLOSE_AFTER_RUNS = 20
DEFAULT_RUN_LIMIT = 100
LOG_TAIL_LINES = 400
BRANCH = ecosystem_report.BRANCH
FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
# Schedule health reads live run history in other repositories. A same-commit
# red then green there is external state that changed, not a code test flake.
EXTERNAL_STATE_WORKFLOWS = ("schedule health",)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s?")
UNITTEST_HEADER_RE = re.compile(r"^(?:FAIL|ERROR):\s+([^\s(]+)\s+\(([^)]+)\)")
PYTEST_HEADER_RE = re.compile(r"^(?:FAILED|ERROR)\s+([^\s]+::[^\s]+)")
PYTEST_ASSERT_RE = re.compile(r"^E\s+assert\b")


class Client(open_repeat_issues.Client):
    """GitHub API client with POST and PATCH for the one flake issue."""

    def patch(self, path, payload):
        """Update one issue and return the API response."""
        return self.request("PATCH", path, payload=payload)


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def empty_ledger():
    """Return a new empty ledger object."""
    return {"schema_version": 1, "flakes": []}


def load_ledger(path):
    """Read the ledger without changing past rows."""
    if not path or not os.path.lexists(path):
        return empty_ledger()
    data = safety.read_json(path, label=str(path))
    if isinstance(data, dict):
        rows = data.get("flakes")
        if not isinstance(rows, list):
            raise ValueError("%s must hold a flakes list." % path)
    elif isinstance(data, list):
        rows = data
    else:
        raise ValueError("%s must hold a JSON object with a flakes list." % path)
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("%s has a row that is not an object." % path)
        clean.append(row)
    return {"schema_version": 1, "flakes": clean}


def save_ledger(path, ledger):
    """Write the ledger atomically."""
    safety.write_text_atomic(
        path,
        json.dumps(ledger, indent=2) + "\n",
        label="flake ledger",
    )


def format_utc(moment):
    """Format one UTC time as GitHub writes it."""
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_main_runs(client, repo, limit=DEFAULT_RUN_LIMIT):
    """Return the newest completed main runs for one repository."""
    per_page = max(1, min(int(limit), 100))
    path = "/repos/%s/actions/runs?%s" % (
        repo,
        query({"branch": BRANCH, "per_page": per_page, "status": "completed"}),
    )
    data = client.get(path)
    if not isinstance(data, dict):
        raise ecosystem_report.ApiError(
            "the runs response for %s is not an object" % repo
        )
    raw_runs = data.get("workflow_runs")
    if not isinstance(raw_runs, list):
        raise ecosystem_report.ApiError(
            "the runs response for %s has no workflow_runs list" % repo
        )
    runs = []
    for raw in raw_runs:
        if not isinstance(raw, dict):
            continue
        try:
            run_id = safety.positive_id(raw.get("id"), "run id")
        except ValueError:
            continue
        raw_time = raw.get("created_at") or raw.get("run_started_at") or ""
        moment = ecosystem_report.parse_time(raw_time)
        if moment is None:
            continue
        branch = raw.get("head_branch")
        if branch and branch != BRANCH:
            continue
        status = str(raw.get("status") or "").strip().lower()
        if status and status != "completed":
            continue
        sha = str(raw.get("head_sha") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            continue
        workflow = (
            safety.safe_title(raw.get("name") or raw.get("path") or "unknown", 120)
            or "unknown"
        )
        runs.append(
            {
                "id": run_id,
                "head_sha": sha,
                "workflow": workflow,
                "path": safety.safe_text(raw.get("path") or "", 200),
                "conclusion": str(raw.get("conclusion") or "").strip().lower(),
                "created_at": raw_time,
                "moment": moment,
            }
        )
    runs.sort(key=lambda run: (run["moment"], run["id"]), reverse=True)
    return runs


def kind_for_workflow(workflow):
    """Classify one workflow: external-state reds or code flakes."""
    name = str(workflow or "").strip().lower()
    for prefix in EXTERNAL_STATE_WORKFLOWS:
        if name == prefix or name.startswith(prefix + " ("):
            return "external-state"
    return "code"


def row_kind(row):
    """Return the row kind, defaulting old rows by workflow name."""
    kind = str(row.get("kind") or "").strip().lower()
    if kind in ("code", "external-state"):
        return kind
    return kind_for_workflow(row.get("workflow"))


def find_flakes(repo, runs):
    """Find failed-then-passed groups on one commit and one workflow."""
    groups = collections.defaultdict(list)
    for run in runs:
        groups[(run["head_sha"], run["workflow"])].append(run)
    flakes = []
    for (sha, workflow), group in sorted(groups.items()):
        ordered = sorted(group, key=lambda run: (run["moment"], run["id"]))
        first_fail = None
        for index, run in enumerate(ordered):
            if run["conclusion"] in FAILED_CONCLUSIONS:
                first_fail = index
                break
        if first_fail is None:
            continue
        success_index = None
        for index in range(first_fail + 1, len(ordered)):
            if ordered[index]["conclusion"] == "success":
                success_index = index
                break
        if success_index is None:
            continue
        failed = [
            run
            for run in ordered[first_fail:success_index]
            if run["conclusion"] in FAILED_CONCLUSIONS
        ]
        if not failed:
            continue
        success = ordered[success_index]
        first = failed[0]
        minutes = max(
            0.0,
            (success["moment"] - first["moment"]).total_seconds() / 60.0,
        )
        flakes.append(
            {
                "repo": repo,
                "commit": sha,
                "workflow": workflow,
                "run_ids": [run["id"] for run in failed] + [success["id"]],
                "first_failure_time": format_utc(first["moment"]),
                "later_success_time": format_utc(success["moment"]),
                "minutes_lost": round(minutes, 2),
                "failing_test": "",
                "assertion_text": "",
                "kind": kind_for_workflow(workflow),
                "status": "open",
            }
        )
    flakes.sort(
        key=lambda row: (
            row["first_failure_time"],
            row["repo"],
            row["workflow"],
            row["commit"],
        )
    )
    return flakes


def clean_log_lines(text, tail=LOG_TAIL_LINES):
    """Return timestamp-stripped log lines, keeping the tail."""
    cleaned = ANSI_RE.sub("", text or "")
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for raw in cleaned.split("\n"):
        lines.append(TIMESTAMP_RE.sub("", raw).rstrip())
    if tail and len(lines) > tail:
        lines = lines[-tail:]
    return lines


def extract_failure(text):
    """Return (failing_test, assertion_text) from a failing job log."""
    lines = clean_log_lines(text)
    failing = ""
    assertion = ""
    for raw in lines:
        line = raw.strip()
        if not failing:
            match = UNITTEST_HEADER_RE.match(line)
            if match:
                full = match.group(2).strip()
                failing = full or match.group(1)
                continue
            match = PYTEST_HEADER_RE.match(line)
            if match:
                failing = match.group(1)
                continue
    for raw in lines:
        line = raw.strip()
        if "AssertionError" in line:
            assertion = line[line.index("AssertionError"):].strip()
            break
        if PYTEST_ASSERT_RE.match(line):
            assertion = line[2:].strip()
            break
    return (
        safety.safe_text(failing, 300),
        safety.safe_text(assertion, 400),
    )


def record_repo(client, repo, rows, limit=DEFAULT_RUN_LIMIT):
    """Append new flake rows for one repository and return (runs, new_rows)."""
    runs = fetch_main_runs(client, repo, limit)
    found = find_flakes(repo, runs)
    existing = {
        (row.get("repo"), row.get("commit"), row.get("workflow"))
        for row in rows
    }
    new_rows = []
    for row in found:
        key = (row["repo"], row["commit"], row["workflow"])
        if key in existing:
            continue
        try:
            log_text, _tail, _error = open_repeat_issues.newest_log(
                client,
                repo,
                {"id": row["run_ids"][0], "head_sha": row["commit"], "name": row["workflow"]},
            )
        except Exception:  # noqa: BLE001 - a missing log leaves the test fields blank
            log_text = None
        if log_text:
            failing_test, assertion_text = extract_failure(log_text)
            row["failing_test"] = failing_test
            row["assertion_text"] = assertion_text
        new_rows.append(row)
        existing.add(key)
    new_rows.sort(
        key=lambda row: (
            row["first_failure_time"],
            row["repo"],
            row["workflow"],
            row["commit"],
        )
    )
    rows.extend(new_rows)
    return runs, new_rows


def test_identity(row):
    """The test key used for repeats and the closing rule."""
    name = str(row.get("failing_test") or "").strip()
    if name:
        return name
    workflow = str(row.get("workflow") or "unknown").strip()
    return "workflow: " + workflow


def update_statuses(rows, repo, runs):
    """Close open rows after 20 later-commit runs without the same flake."""
    changed = []
    for row in rows:
        if row.get("repo") != repo or str(row.get("status") or "open").lower() != "open":
            continue
        success_moment = ecosystem_report.parse_time(row.get("later_success_time") or "")
        if success_moment is None:
            continue
        later_runs = [
            run
            for run in runs
            if run["workflow"] == row.get("workflow")
            and run["head_sha"] != row.get("commit")
            and run["moment"] > success_moment
        ]
        if len(later_runs) < CLOSE_AFTER_RUNS:
            continue
        identity = test_identity(row)
        repeated = False
        for other in rows:
            if other is row or other.get("repo") != repo:
                continue
            if test_identity(other) != identity:
                continue
            other_time = ecosystem_report.parse_time(other.get("first_failure_time") or "")
            if other_time is not None and other_time > success_moment:
                repeated = True
                break
        if not repeated:
            row["status"] = "closed"
            changed.append(row)
    return changed


def recent_groups(rows, now, kind="code"):
    """Group rows of one kind from the last 30 days by (repo, test)."""
    cutoff = now - dt.timedelta(days=WINDOW_DAYS)
    groups = collections.defaultdict(list)
    for row in rows:
        if row_kind(row) != kind:
            continue
        moment = ecosystem_report.parse_time(row.get("first_failure_time") or "")
        if moment is None or moment < cutoff:
            continue
        repo = str(row.get("repo") or "unknown")
        test = str(row.get("failing_test") or "").strip()
        if not test:
            workflow = str(row.get("workflow") or "unknown").strip()
            test = "%s (check)" % workflow
        groups[(repo, test)].append(row)
    return groups


def summarize_groups(groups):
    """Count groups, repeats and the worst group."""
    flakes = sum(len(entries) for entries in groups.values())
    repeats = sum(1 for entries in groups.values() if len(entries) >= 2)
    worst = None
    if groups:
        items = sorted(
            groups.items(),
            key=lambda item: (-len(item[1]), item[0][0], item[0][1]),
        )
        (repo, test), entries = items[0]
        ordered = sorted(
            entries,
            key=lambda row: str(row.get("first_failure_time") or ""),
            reverse=True,
        )
        worst = {
            "repo": repo,
            "test": test,
            "count": len(entries),
            "last_failure_time": ordered[0].get("first_failure_time") or "",
        }
    return {"flakes": flakes, "repeats": repeats, "worst_test": worst}


def summarize(rows, now):
    """Count code flakes and external-state reds separately in the last 30 days."""
    code = summarize_groups(recent_groups(rows, now, "code"))
    external = summarize_groups(recent_groups(rows, now, "external-state"))
    return {
        "flakes": code["flakes"],
        "repeats": code["repeats"],
        "worst_test": code["worst_test"],
        "external_state": external,
    }


def summary_line(summary):
    """One plain line for logs and the ecosystem report."""
    worst = summary.get("worst_test")
    if isinstance(worst, dict):
        worst_text = "%s %s (%d)" % (
            safety.safe_text(worst.get("repo") or "unknown", 140),
            safety.safe_text(worst.get("test") or "unknown", 200),
            int(worst.get("count") or 0),
        )
    else:
        worst_text = "none"
    line = "Flakes in the last 30 days: %d; repeats: %d; worst test: %s." % (
        int(summary.get("flakes") or 0),
        int(summary.get("repeats") or 0),
        worst_text,
    )
    external = summary.get("external_state") or {}
    if int(external.get("flakes") or 0):
        worst_ext = external.get("worst_test")
        if isinstance(worst_ext, dict):
            ext_text = "%s %s (%d)" % (
                safety.safe_text(worst_ext.get("repo") or "unknown", 140),
                safety.safe_text(worst_ext.get("test") or "unknown", 200),
                int(worst_ext.get("count") or 0),
            )
        else:
            ext_text = "none"
        line += " External-state reds: %d; repeats: %d; worst: %s." % (
            int(external.get("flakes") or 0),
            int(external.get("repeats") or 0),
            ext_text,
        )
    return line


def render_issue_body(rows, now):
    """Build the one owner-visible issue body."""
    groups = recent_groups(rows, now)
    summary = summarize(rows, now)
    lines = [
        "# %s" % ISSUE_TITLE,
        "",
        "Updated: %s" % ecosystem_report.format_time(format_utc(now)),
        "",
        summary_line(summary),
        "",
        "A flake is a red run followed by a green run of the same workflow on the "
        "same commit. The code did not change, so the red run is not a break and "
        "the green run is not a fix.",
        "",
        "| Repo | Test | Flakes | Status | Last seen |",
        "| --- | --- | ---: | --- | --- |",
    ]
    ordered = sorted(
        groups.items(),
        key=lambda item: (-len(item[1]), item[0][0], item[0][1]),
    )
    if not ordered:
        lines.append("| _none_ | _none_ | 0 | - | - |")
    for (repo, test), entries in ordered:
        statuses = {str(row.get("status") or "open").lower() for row in entries}
        state = "closed" if statuses == {"closed"} else "open"
        last_time = max(
            (str(row.get("first_failure_time") or "") for row in entries),
            default="",
        )
        lines.append(
            "| %s | %s | %d | %s | %s |"
            % (
                safety.safe_text(repo, 140),
                safety.safe_text(test, 200),
                len(entries),
                state,
                ecosystem_report.format_time(last_time),
            )
        )
    lines.extend(
        [
            "",
            "## External-state reds (not code flakes)",
            "",
            "These are checks that watch live state in other repositories. A red then green on the same commit can mean the external state changed.",
            "",
            "| Repo | Test | Reds | Status | Last seen |",
            "| --- | --- | ---: | --- | --- |",
        ]
    )
    ext_groups = recent_groups(rows, now, "external-state")
    ext_ordered = sorted(
        ext_groups.items(),
        key=lambda item: (-len(item[1]), item[0][0], item[0][1]),
    )
    if not ext_ordered:
        lines.append("| _none_ | _none_ | 0 | - | - |")
    for (repo, test), entries in ext_ordered:
        statuses = {str(row.get("status") or "open").lower() for row in entries}
        state = "closed" if statuses == {"closed"} else "open"
        last_time = max(
            (str(row.get("first_failure_time") or "") for row in entries),
            default="",
        )
        lines.append(
            "| %s | %s | %d | %s | %s |"
            % (
                safety.safe_text(repo, 140),
                safety.safe_text(test, 200),
                len(entries),
                state,
                ecosystem_report.format_time(last_time),
            )
        )
    lines.append("")
    return "\n".join(lines)


def issue_number(issue):
    """Return an issue number for sorting, or a large fallback."""
    try:
        return safety.positive_id(issue.get("number"), "issue number")
    except (ValueError, AttributeError):
        return 10 ** 18


def update_issue(client, issue_repo, rows, now):
    """Create, update or close the one flake issue. Return (action, number)."""
    summary = summarize(rows, now)
    try:
        issues = open_repeat_issues.list_issues(client, issue_repo)
    except Exception as error:  # noqa: BLE001 - one unreadable issue list is plain
        return "error: %s" % open_repeat_issues.reason(error), None
    matches = sorted(
        (
            issue
            for issue in issues
            if safety.safe_text(issue.get("title") or "", 256) == ISSUE_TITLE
        ),
        key=issue_number,
    )
    open_matches = [
        issue for issue in matches if str(issue.get("state") or "").lower() == "open"
    ]
    existing = open_matches[0] if open_matches else (matches[0] if matches else None)
    # External-state reds are shown in the issue body but never open it alone.
    required = int(summary.get("repeats") or 0) >= 1
    if not required:
        if existing is not None and str(existing.get("state") or "").lower() == "open":
            number = safety.positive_id(existing.get("number"), "issue number")
            body = render_issue_body(rows, now)
            client.patch(
                "/repos/%s/issues/%d" % (issue_repo, number),
                {"state": "closed", "body": body},
            )
            return "closed", number
        return "none", None
    body = render_issue_body(rows, now)
    if existing is not None:
        number = safety.positive_id(existing.get("number"), "issue number")
        payload = {"body": body}
        if str(existing.get("state") or "").lower() != "open":
            payload["state"] = "open"
        client.patch("/repos/%s/issues/%d" % (issue_repo, number), payload)
        return "updated", number
    owner = issue_repo.split("/", 1)[0]
    created = client.post(
        "/repos/%s/issues" % issue_repo,
        {"title": ISSUE_TITLE, "body": body, "assignees": [owner]},
    )
    number = None
    if isinstance(created, dict) and created.get("number") is not None:
        try:
            number = safety.positive_id(created.get("number"), "issue number")
        except ValueError:
            number = None
    return "created", number


def main(argv=None, client=None, now=None):
    parser = safety.PlainArgumentParser(
        description="Record flaky checks on main and keep one flake issue."
    )
    parser.add_argument("--repo", default="", help="one repository as owner/name")
    parser.add_argument(
        "--all-repos",
        action="store_true",
        help="read every repository in the contract",
    )
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--ledger", default=DEFAULT_LEDGER)
    parser.add_argument("--issue-repo", default=DEFAULT_ISSUE_REPO)
    parser.add_argument(
        "--no-issue",
        action="store_true",
        help="do not create or update the flake issue",
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_RUN_LIMIT)
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % safety.one_line(error), file=sys.stderr)
        return 1
    if bool(args.all_repos) == bool(args.repo.strip()):
        print(
            "Error: Give either --repo owner/name or --all-repos.",
            file=sys.stderr,
        )
        return 1
    if args.limit < 1 or args.limit > 100:
        print("Error: --limit must be between 1 and 100.", file=sys.stderr)
        return 1
    try:
        issue_repo = safety.validate_repo_name(args.issue_repo, "issue repository")
        single_repo = None
        if not args.all_repos:
            single_repo = safety.validate_repo_name(args.repo, "repository")
        safety.ensure_distinct(
            [("ledger", args.ledger)]
            + ([("contract", args.contract)] if args.all_repos else []),
            label="flake ledger output",
        )
    except ValueError as error:
        print("Error: %s" % safety.one_line(error, 300), file=sys.stderr)
        return 1
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(now, dt.datetime):
        print("Error: now must be a datetime.", file=sys.stderr)
        return 1
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now = now.astimezone(dt.timezone.utc)
    if args.all_repos:
        try:
            contract = ecosystem_report.load_contract(args.contract)
        except (OSError, ValueError) as error:
            print(
                "Error: Could not read the contract: %s"
                % safety.one_line(error, 300),
                file=sys.stderr,
            )
            return 1
        repos = sorted(contract.get("repos") or {})
    else:
        repos = [single_repo]
    try:
        ledger = load_ledger(args.ledger)
    except (OSError, ValueError) as error:
        print(
            "Error: Could not read the flake ledger: %s"
            % safety.one_line(error, 300),
            file=sys.stderr,
        )
        return 1
    if client is None:
        token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get(
            "GITHUB_TOKEN", ""
        ).strip()
        client = Client(token)
    rows = ledger["flakes"]
    for repo in repos:
        try:
            runs, new_rows = record_repo(client, repo, rows, args.limit)
        except Exception as error:  # noqa: BLE001 - one repo failure is plain
            if not args.all_repos:
                print(
                    "Error: Could not read %s: %s"
                    % (repo, open_repeat_issues.reason(error)),
                    file=sys.stderr,
                )
                return 1
            print("Skipped %s: %s" % (repo, open_repeat_issues.reason(error)))
            continue
        for row in new_rows:
            print(
                "Recorded %s %s %s: %s (%s min)."
                % (
                    row["repo"],
                    row["workflow"],
                    row["commit"][:7],
                    row.get("failing_test") or "no Python test parsed",
                    row["minutes_lost"],
                )
            )
        for row in update_statuses(rows, repo, runs):
            print(
                "Closed %s %s %s after %d later runs."
                % (
                    row["repo"],
                    row["workflow"],
                    row["commit"][:7],
                    CLOSE_AFTER_RUNS,
                )
            )
    try:
        save_ledger(args.ledger, ledger)
    except (OSError, ValueError) as error:
        print(
            "Error: Flake ledger not written: %s"
            % safety.one_line(error, 300),
            file=sys.stderr,
        )
        return 1
    if not args.no_issue:
        try:
            action, number = update_issue(client, issue_repo, rows, now)
        except Exception as error:  # noqa: BLE001 - keep the ledger even if the issue fails
            action = "error: %s" % open_repeat_issues.reason(error)
            number = None
        if number:
            print("Flake issue #%d: %s." % (number, action))
        else:
            print("Flake issue: %s." % action)
    summary = summarize(rows, now)
    print(summary_line(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
