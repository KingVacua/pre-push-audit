#!/usr/bin/env python3
"""Run a customer scan from the GitHub app, with no terminal.

Usage:
    python3 scripts/customer_dispatch.py --repository owner/repo --note "First look" --mode report-only
    python3 scripts/customer_dispatch.py --repository owner/repo --mode report-and-commit
    python3 scripts/customer_dispatch.py --monthly --commit

The single-repository path checks the input, refuses a private or missing
repository with one plain line, scans the public workflows, and writes a dated
report under `customers/<owner>-<repo>/reports/`. It creates the customer
README when the folder is new and updates the last report date when the README
already exists. It never writes to another customer folder and never replaces
an existing report file.

`report-only` writes the files and makes no commit. `report-and-commit` also
commits the report and README. The monthly path scans every real customer
folder once, skips the made-up `EXAMPLE-` folder, writes each dated report, and
commits the changes when `--commit` is given.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import customer_scan
import customer_status

API = "https://api.github.com"
PRICE_LINE = "$19.77 per month"
MODES = ("report-only", "report-and-commit")
USER_AGENT = "kingvacua-customer-dispatch"
LAST_REPORT_LINE = re.compile(r"(?m)^- Last monthly report:.*$")


class DispatchError(RuntimeError):
    """The request cannot be completed."""


class ReportExists(DispatchError):
    """The dated report file already exists."""


class ApiError(RuntimeError):
    """The GitHub API could not be read."""


class NotFound(ApiError):
    """The GitHub API returned 404."""


def _query(params):
    return urllib.parse.urlencode(sorted(params.items()))


class Client:
    """Small GitHub API client. The token travels in a header, never in argv."""

    def __init__(self, token=None, base=API):
        if token is None:
            token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
        self.token = str(token).strip()
        self.base = base

    def get(self, path):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise NotFound("HTTP 404 on GET %s" % path) from error
            raise ApiError("HTTP %d on GET %s" % (error.code, path)) from error
        except Exception as error:  # noqa: BLE001 - a network error is a clear refusal
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error


def _reason(error):
    text = " ".join(str(error).split())
    return text or type(error).__name__


def parse_repository(value):
    """Return owner/repo or raise DispatchError with one plain line."""
    try:
        owner, name = customer_scan.parse_repository(value)
    except ValueError as error:
        raise DispatchError("Refused: repository must be written as owner/repo.") from error
    return "%s/%s" % (owner, name)


def check_repository(client, repo):
    """Refuse a private or missing repository with one plain line."""
    owner, name = repo.split("/", 1)
    try:
        meta = client.get("/repos/%s/%s" % (owner, name))
    except NotFound as error:
        raise DispatchError(
            "Refused: %s was not found or is not public." % repo
        ) from error
    except ApiError as error:
        raise DispatchError("Refused: could not read %s: %s" % (repo, _reason(error))) from error
    if not isinstance(meta, dict):
        raise DispatchError("Refused: could not read %s." % repo)
    if meta.get("private") is True:
        raise DispatchError(
            "Refused: %s is private. The scan only reads public repositories." % repo
        )
    return meta


def fetch_workflow_files(client, repo):
    """Read the workflow files of a public repository through the client."""
    owner, name = repo.split("/", 1)
    base = "/repos/%s/%s" % (owner, name)
    try:
        listing = client.get(base + "/contents/.github/workflows")
    except NotFound:
        return [], []
    except ApiError as error:
        raise DispatchError(
            "Refused: could not read workflows for %s: %s" % (repo, _reason(error))
        ) from error
    if not isinstance(listing, list):
        return [], []

    files = []
    unreadable = []
    for item in listing:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "file":
            continue
        path = str(item.get("path") or "")
        if not path.endswith((".yml", ".yaml")):
            continue
        try:
            payload = client.get(base + "/contents/" + urllib.parse.quote(path, safe="/"))
            text = customer_scan._decode_file(payload)
        except Exception as error:  # noqa: BLE001 - one unreadable file must not stop the scan
            unreadable.append({"path": path, "reason": _reason(error)})
            continue
        files.append({"path": path, "text": text})
    files.sort(key=lambda item: item["path"])
    unreadable.sort(key=lambda item: item["path"])
    return files, unreadable


def finding_counts(result):
    """Count findings by level from one customer_scan result."""
    counts = {"findings": 0, "high": 0, "medium": 0, "low": 0}
    for item in result.get("files", []):
        for row in item.get("findings", []):
            severity = row.get("severity")
            if severity in ("high", "medium", "low"):
                counts[severity] += 1
                counts["findings"] += 1
    return counts


def format_findings(counts):
    """Plain words for the Day 1 findings line."""
    total = counts["findings"]
    word = "finding" if total == 1 else "findings"
    if total == 0:
        return "0 findings"
    parts = []
    for level in ("high", "medium", "low"):
        if counts[level]:
            parts.append("%d %s" % (counts[level], level.capitalize()))
    return "%d %s (%s)" % (total, word, ", ".join(parts))


def worst_level(result):
    worst = result.get("summary", {}).get("worst_level", "none")
    return worst.capitalize() if worst != "none" else "None"


def readme_text(repo, date, counts):
    """The README for a new customer folder."""
    return (
        "# Customer: %s\n\n"
        "- Repository: https://github.com/%s\n"
        "- Start date: %s\n"
        "- Price: %s\n"
        "- Day 1 findings: %s\n"
        "- Last monthly report: %s\n\n"
        "## Fixed\n\n"
        % (repo, repo, date, PRICE_LINE, format_findings(counts), date)
    )


def update_readme(text, date):
    """Update only the last report date in an existing customer README."""
    replacement = "- Last monthly report: %s" % date
    if LAST_REPORT_LINE.search(text):
        return LAST_REPORT_LINE.sub(replacement, text, count=1)
    marker = "## Fixed"
    if marker in text:
        return text.replace(marker, "%s\n\n%s" % (replacement, marker), 1)
    return text.rstrip() + "\n%s\n" % replacement


def report_paths(customers_dir, repo, date):
    """Return (customer folder, markdown path, JSON path) for one dated report."""
    slug = customer_scan.report_slug(repo)
    folder = os.path.join(customers_dir, slug)
    reports = os.path.join(folder, "reports")
    stem = "%s-%s" % (slug, date)
    return folder, os.path.join(reports, stem + ".md"), os.path.join(reports, stem + ".json")


def write_customer_files(result, customers_dir, date, note, payment_line=""):
    """Write one dated report and create or update the customer README."""
    repo = result["repository"]
    folder, markdown_path, json_path = report_paths(customers_dir, repo, date)
    if os.path.exists(markdown_path) or os.path.exists(json_path):
        existing = markdown_path if os.path.exists(markdown_path) else json_path
        raise ReportExists("Refused: report already exists: %s" % existing)

    os.makedirs(os.path.dirname(markdown_path), exist_ok=True)
    text = customer_scan.render_markdown(result, note=note)
    if payment_line:
        date_line = "Date: %s\n" % result["date"]
        if date_line in text:
            text = text.replace(
                date_line, date_line + payment_line + "\n", 1
            )
    with open(markdown_path, "w", encoding="utf-8") as handle:
        handle.write(text)
    with open(json_path, "w", encoding="utf-8") as handle:
        handle.write(customer_scan.render_json(result))

    readme_path = os.path.join(folder, "README.md")
    created = False
    if os.path.isfile(readme_path):
        with open(readme_path, encoding="utf-8") as handle:
            text = handle.read()
        new_text = update_readme(text, date)
        if new_text != text:
            with open(readme_path, "w", encoding="utf-8") as handle:
                handle.write(new_text)
    else:
        with open(readme_path, "w", encoding="utf-8") as handle:
            handle.write(readme_text(repo, date, finding_counts(result)))
        created = True
    return {
        "folder": folder,
        "report_md": markdown_path,
        "report_json": json_path,
        "readme": readme_path,
        "readme_created": created,
    }


def commit_paths(paths, message, runner=subprocess.run):
    """Commit the given paths. Return True when a commit was made."""
    paths = [path for path in paths if path]
    if not paths:
        return False
    try:
        runner(["git", "add", "--"] + paths, check=True)
        diff = runner(["git", "diff", "--cached", "--quiet"], check=False)
        if getattr(diff, "returncode", 0) == 0:
            return False
        runner(["git", "commit", "-q", "-m", message], check=True)
    except Exception as error:  # noqa: BLE001 - a failed commit is a clear refusal
        raise DispatchError("Refused: could not commit the customer files: %s" % _reason(error)) from error
    return True


def dispatch_repository(
    repo,
    note,
    mode,
    customers_dir,
    client,
    today,
    commit=None,
    runner=subprocess.run,
    payment_line="",
):
    """Scan one repository, write its report and README, and commit if asked."""
    if mode not in MODES:
        raise DispatchError("Refused: mode must be report-only or report-and-commit.")
    repo = parse_repository(repo)
    import owner_dues

    slug = customer_scan.report_slug(repo)
    if owner_dues.is_skipped_folder(customers_dir, slug, repo):
        raise DispatchError(
            "Refused: %s is a demo or own-repo folder and is not billed." % repo
        )
    check_repository(client, repo)
    files, unreadable = fetch_workflow_files(client, repo)
    date = today.isoformat() if hasattr(today, "isoformat") else str(today)
    result = customer_scan.analyze_repository(repo, files, unreadable, date=date)
    written = write_customer_files(
        result, customers_dir, date, note, payment_line=payment_line
    )
    should_commit = mode == "report-and-commit" and (commit is None or bool(commit))
    committed = False
    if should_commit:
        committed = commit_paths(
            [written["report_md"], written["report_json"], written["readme"]],
            "customer-scan: add report for %s" % repo,
            runner=runner,
        )
    return {
        "repository": repo,
        "result": result,
        "written": written,
        "committed": committed,
        "mode": mode,
    }


def summary_line(outcome):
    """One short line for the run: repository, findings, worst level, file."""
    result = outcome["result"]
    counts = finding_counts(result)
    return "Repository: %s. Findings: %d. Worst level: %s. File: %s" % (
        outcome["repository"],
        counts["findings"],
        worst_level(result),
        outcome["written"]["report_md"],
    )


def repo_from_record(record):
    """Read owner/repo from a customer README record."""
    text = str(record.get("repository") or "").strip()
    for prefix in ("https://github.com/", "http://github.com/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    return parse_repository(text.strip("/"))


def monthly_mail_text(repo, date, report_md, payment_line=None):
    """Ready-to-send mail body for one dated monthly report."""
    import customers_watch

    month = str(date)[:7]
    line = payment_line or customers_watch.payment_line(month)
    return (
        "%s\n"
        "Subject: %s\n\n"
        "Hello,\n\n"
        "Your monthly report for %s is ready. %s\n\n"
        "%s\n\n"
        "%s\n\n"
        "Thank you.\n"
    ) % (
        customers_watch.READY_TO_SEND_LINE,
        customers_watch.mail_subject(month),
        month,
        customers_watch.REPORT_ATTACHED_LINE,
        line,
        customers_watch.CANCEL_LINE,
    )


def monthly_pass(customers_dir, client, today, commit=False, runner=subprocess.run):
    """Scan every real customer folder once and write each dated report."""
    date = today.isoformat() if hasattr(today, "isoformat") else str(today)
    if not os.path.isdir(customers_dir):
        return {
            "lines": [],
            "failed": True,
            "changed_paths": [],
            "errors": [
                {
                    "folder": customers_dir,
                    "message": "customer folder does not exist or is not a directory",
                }
            ],
        }
    records, errors = customer_status.load_customers(customers_dir)
    import customer_cancel
    import customers_watch
    import owner_dues
    import payment_ledger

    skipped = set(owner_dues.skipped_folders(customers_dir))
    errors = [
        error for error in errors if error.get("folder") not in skipped
    ]
    month = date[:7]
    customers = [
        record["folder"] for record in records if record["folder"] not in skipped
    ]
    cancels, _cancel_findings = customer_cancel.scan_cancels(
        customers_dir, customers
    )
    ledgers, _ledger_findings = payment_ledger.scan_ledgers(
        customers_dir, customers
    )
    lines = []
    changed_paths = []
    failed = False
    for record in records:
        if record["folder"] in skipped:
            continue
        folder = record["folder"]
        if customer_cancel.is_cancelled(cancels, folder, month):
            stop_month = (cancels.get(folder) or {}).get("month") or ""
            lines.append(
                "%s: cancelled from %s. No report written for %s."
                % (folder, stop_month, month)
            )
            continue
        paid = month in (ledgers.get(folder) or {})
        line = customers_watch.payment_line(month, paid=paid)
        try:
            repo = repo_from_record(record)
            outcome = dispatch_repository(
                repo,
                "Monthly report",
                "report-and-commit",
                customers_dir,
                client,
                today,
                commit=False,
                runner=runner,
                payment_line=line,
            )
        except ReportExists:
            lines.append("%s: report already exists for %s; skipped" % (record["folder"], date))
            continue
        except DispatchError as error:
            lines.append("%s: %s" % (record["folder"], error))
            failed = True
            continue
        report_md = outcome["written"]["report_md"]
        mail_path = os.path.splitext(report_md)[0] + "-mail.txt"
        try:
            with open(mail_path, "w", encoding="utf-8") as handle:
                handle.write(
                    monthly_mail_text(repo, date, report_md, payment_line=line)
                )
        except OSError as error:
            lines.append(
                "%s: could not write the monthly mail body: %s"
                % (record["folder"], _reason(error))
            )
            failed = True
            continue
        lines.append(summary_line(outcome))
        changed_paths.extend(
            [
                report_md,
                outcome["written"]["report_json"],
                outcome["written"]["readme"],
                mail_path,
            ]
        )
    if commit and changed_paths:
        try:
            commit_paths(
                changed_paths,
                "customer-monthly: refresh monthly reports",
                runner=runner,
            )
        except DispatchError as error:
            lines.append(str(error))
            failed = True
    return {
        "lines": lines,
        "failed": failed,
        "changed_paths": changed_paths,
        "errors": errors,
    }


def _write_github_output(outcome):
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    written = outcome["written"]
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("report_path=%s\n" % written["report_md"])
        handle.write("report_json=%s\n" % written["report_json"])
        handle.write("readme_path=%s\n" % written["readme"])


def main(argv=None, client=None, today=None, runner=subprocess.run):
    parser = argparse.ArgumentParser(
        description="Run a customer scan from the GitHub app."
    )
    parser.add_argument("--repository", default="", help="public repository as owner/repo")
    parser.add_argument("--note", default="", help="note for the report header")
    parser.add_argument(
        "--mode",
        default="report-only",
        choices=MODES,
        help="report-only or report-and-commit (default: report-only)",
    )
    parser.add_argument(
        "--monthly",
        action="store_true",
        help="scan every real customer folder once",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="commit the written files (monthly pass)",
    )
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="report date as YYYY-MM-DD (default: today in UTC)",
    )
    args = parser.parse_args(argv)

    if today is None:
        if args.date is not None:
            try:
                today = dt.date.fromisoformat(args.date)
            except ValueError as error:
                print("Refused: date must be YYYY-MM-DD.", file=sys.stderr)
                return 2
        else:
            today = dt.datetime.now(dt.timezone.utc).date()

    if client is None:
        client = Client()

    if args.monthly:
        outcome = monthly_pass(
            args.customers_dir,
            client,
            today,
            commit=args.commit,
            runner=runner,
        )
        for line in outcome["lines"]:
            print(line)
        for error in outcome["errors"]:
            print(
                "customer status: %s: %s" % (error["folder"], error["message"]),
                file=sys.stderr,
            )
        return 1 if outcome["failed"] or outcome["errors"] else 0

    try:
        outcome = dispatch_repository(
            args.repository,
            args.note,
            args.mode,
            args.customers_dir,
            client,
            today,
            commit=args.commit or None,
            runner=runner,
        )
    except DispatchError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(summary_line(outcome))
    print("Committed: %s" % ("yes" if outcome["committed"] else "no"))
    _write_github_output(outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
