#!/usr/bin/env python3
"""Open one monthly GitHub issue that reminds the owner to collect payments.

Usage:
    python3 scripts/owner_dues.py --customers-dir customers --repo KingVacua/pre-push-audit
    python3 scripts/owner_dues.py --customers-dir customers --repo KingVacua/pre-push-audit --date 2026-12-01

The script lists every real customer folder under `--customers-dir`, skips the
made-up `EXAMPLE-` folder, folders marked `"demo": true` in
`customers/index.json`, and folders whose repository owner is KingVacua, and
opens exactly one issue for the month, assigned to KingVacua. The issue lists
each customer folder, the amount due from the one `MONTHLY_PRICE` constant in
`customers_watch.py`, the PayPal and Cash App links from `PAYMENT_LINKS`, the
total due, the mail body path to send with the payment link, and one line with
the number of skipped demo or own-repo entries.
When a customer's mail body file is missing, the issue lists that customer
under a plain `Mail body missing:` line with the path, so the owner never
follows a link to a file that does not exist. If an issue for the month
already exists, the script leaves it in place and opens no second issue. It
exits nonzero with one plain line naming the file when a customer ledger or
cancel file is corrupt, misplaced or invalid.

The script sends no mail and takes no money. It writes no repository files.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

import customer_cancel
import customer_status
from customers_watch import MONTHLY_PRICE, PAYMENT_LINKS, mail_problems

API = "https://api.github.com"
DEFAULT_OWNER = "KingVacua"
DEFAULT_REPO = "KingVacua/pre-push-audit"
PRICE_AMOUNT = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)")
MARKER = "owner-dues:%s"
EXAMPLE_PREFIX = "EXAMPLE-"


class ApiError(Exception):
    """One short plain error from the GitHub API."""


def _reason(error):
    text = " ".join(str(error or "").split())
    return text or type(error).__name__


def query(params):
    """Build a deterministic query string."""
    return urllib.parse.urlencode(sorted(params.items()))


def monthly_amount():
    """Return the monthly price as a Decimal from MONTHLY_PRICE."""
    match = PRICE_AMOUNT.search(MONTHLY_PRICE)
    if not match:
        raise ValueError("MONTHLY_PRICE has no dollar amount: %s" % MONTHLY_PRICE)
    try:
        return Decimal(match.group(1))
    except InvalidOperation as error:
        raise ValueError("MONTHLY_PRICE has an invalid amount: %s" % MONTHLY_PRICE) from error


def format_amount(value):
    """Format a Decimal as a plain dollar amount with two decimals."""
    return "$%s" % value.quantize(Decimal("0.01"))


def body_has_marker(body, marker):
    """True when body holds the marker as an HTML comment or alone on a line."""
    text = str(body or "")
    wanted = str(marker or "")
    if not wanted:
        return False
    escaped = re.escape(wanted)
    if re.search(r"<!--\s*%s\s*-->" % escaped, text):
        return True
    return re.search(r"(?m)^\s*%s\s*$" % escaped, text) is not None


INDEX_FILE = "index.json"
OWN_OWNER = DEFAULT_OWNER.casefold()
REPOSITORY_LINE = re.compile(r"(?im)^\s*(?:[-*]\s*)?Repository\s*:\s*(\S+)")


def _candidate_folders(customers_dir):
    """Return safe customer folder names, sorted, before skip rules."""
    if not os.path.isdir(customers_dir):
        raise OSError("customer folder does not exist or is not a directory")
    names = []
    for name in sorted(os.listdir(customers_dir)):
        if name.startswith("."):
            continue
        path = os.path.join(customers_dir, name)
        if os.path.islink(path) or customer_status.customer_name_problem(name):
            continue
        if not os.path.isdir(path):
            continue
        names.append(name)
    return names


def _index_entries(customers_dir):
    """Return customers/index.json entries by folder name."""
    index_path = os.path.join(customers_dir, INDEX_FILE)
    if os.path.islink(index_path):
        raise ValueError("customer index is a symlink; refusing to use it")
    if not os.path.isfile(index_path):
        return {}
    try:
        with open(index_path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise ValueError("customer index cannot be read: %s" % _reason(error)) from error
    if not isinstance(data, dict):
        raise ValueError("customer index is not a JSON object")
    entries = data.get("customers")
    if not isinstance(entries, list):
        raise ValueError("customer index has no customers list")
    by_folder = {}
    for item in entries:
        if not isinstance(item, dict):
            continue
        folder = item.get("folder")
        if isinstance(folder, str) and folder:
            by_folder[folder] = item
    return by_folder


def _repository_from_readme(folder_path):
    """Return the repository name from one customer README, or an empty string."""
    path = os.path.join(folder_path, "README.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return ""
    match = REPOSITORY_LINE.search(text)
    if not match:
        return ""
    return repository_name(match.group(1))


def _repository_owner(folder, customers_dir, entry, repository=""):
    """Return the casefolded repository owner for one customer folder."""
    folder_path = os.path.join(customers_dir, folder)
    found = _repository_from_readme(folder_path)
    if not found:
        found = str(entry.get("repository") or "")
    if not found:
        found = str(repository or "")
    text = repository_name(found).strip("/")
    if "/" in text:
        return text.split("/", 1)[0].casefold()
    return folder.split("-", 1)[0].casefold()


def is_example_folder(folder):
    """True for the made-up example customer folder."""
    return str(folder or "").strip().upper().startswith(EXAMPLE_PREFIX)


def _is_skipped(customers_dir, folder, entry, repository=""):
    """True when a folder is an example, demo or KingVacua own repository."""
    if is_example_folder(folder):
        return True
    if entry.get("demo") is True:
        return True
    return _repository_owner(folder, customers_dir, entry, repository) == OWN_OWNER


def is_skipped_folder(customers_dir, folder, repository=""):
    """True when one folder must not be billed, even before it is created."""
    if is_example_folder(folder):
        return True
    entry = {}
    if customers_dir and os.path.isdir(customers_dir):
        entry = _index_entries(customers_dir).get(folder) or {}
    return _is_skipped(customers_dir, folder, entry, repository)


def skipped_folders(customers_dir):
    """Return folders skipped as examples, demos or KingVacua own repositories."""
    candidates = _candidate_folders(customers_dir)
    index = _index_entries(customers_dir)
    skipped = []
    for name in candidates:
        entry = index.get(name) or {}
        if _is_skipped(customers_dir, name, entry):
            skipped.append(name)
    return skipped


def list_customers(customers_dir):
    """Return every billable customer folder, sorted, skipping examples, demos and own repos."""
    skipped = set(skipped_folders(customers_dir))
    return [name for name in _candidate_folders(customers_dir) if name not in skipped]


def list_customers_for_month(customers_dir, month):
    """Return real customer folders still active for a month."""
    customers = list_customers(customers_dir)
    cancels, findings = customer_cancel.scan_cancels(customers_dir, customers)
    if findings:
        raise ValueError("; ".join(findings))
    return customer_cancel.active_customers(cancels, customers, month)


def issue_title(month):
    """The plain issue title for one month."""
    return "Collect %s from each customer for %s" % (
        format_amount(monthly_amount()),
        month,
    )


def repository_name(value):
    """Return owner/name from a repository URL or plain name."""
    text = str(value or "").strip().rstrip("/")
    for prefix in ("https://github.com/", "http://github.com/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if text.endswith(".git"):
        text = text[:-4]
    return text


def body_names_folder(body, folder):
    """True when the issue body names one customer folder."""
    text = str(body or "")
    if "customers/%s/" % folder in text:
        return True
    pattern = r"(?<![A-Za-z0-9._-])%s(?![A-Za-z0-9._-])" % re.escape(folder)
    return re.search(pattern, text) is not None


def customer_problems(customers_dir, month):
    """Return plain problem lines for bad customer files or money sources."""
    import payment_ledger

    problems = []
    try:
        records, errors = customer_status.load_customers(customers_dir)
        real_customers = list_customers(customers_dir)
    except OSError as error:
        return ["cannot read customer folder: %s" % _reason(error)]
    scanned_records, ledger_findings = payment_ledger.scan_ledgers(
        customers_dir, real_customers
    )
    cancels, cancel_findings = customer_cancel.scan_cancels(
        customers_dir, real_customers, records=scanned_records
    )
    problems.extend(cancel_findings)
    problems.extend(ledger_findings)
    for error in errors:
        folder = error.get("folder")
        if folder not in real_customers:
            continue
        if customer_cancel.is_cancelled(cancels, folder, month):
            continue
        problems.append(
            "customer %s: %s" % (folder, error.get("message"))
        )
    expected = monthly_amount()
    for record in records:
        folder = record.get("folder")
        if folder not in real_customers:
            continue
        if customer_cancel.is_cancelled(cancels, folder, month):
            continue
        price = str(record.get("price") or "")
        match = PRICE_AMOUNT.search(price)
        amount = None
        if match:
            try:
                amount = Decimal(match.group(1))
            except InvalidOperation:
                amount = None
        if amount is None or amount != expected:
            problems.append(
                "customer %s has wrong price: %s, expected %s."
                % (folder, price or "missing", MONTHLY_PRICE)
            )
        mail_path = os.path.join(
            customers_dir, folder, "reports", month + "-mail.txt"
        )
        if not os.path.isfile(mail_path):
            continue
        try:
            with open(mail_path, encoding="utf-8") as handle:
                mail_text = handle.read()
        except OSError as error:
            problems.append(
                "customer %s mail body cannot be read: %s."
                % (folder, _reason(error))
            )
            continue
        for problem in mail_problems(month, mail_text):
            problems.append(
                "customer %s mail body %s: customers/%s/reports/%s-mail.txt."
                % (folder, problem, folder, month)
            )
    return problems


def missing_mail_bodies(customers, month, customers_dir):
    """Return (mail path, customer folder) for each customer with no mail body."""
    missing = []
    for folder in customers:
        mail_path = os.path.join(
            customers_dir, folder, "reports", month + "-mail.txt"
        )
        if not os.path.isfile(mail_path):
            missing.append(
                ("customers/%s/reports/%s-mail.txt" % (folder, month), folder)
            )
    return missing


def render_body(customers, month, customers_dir="customers"):
    """Build the issue body in plain words."""
    import payment_ledger

    real_customers = list_customers(customers_dir)
    records, ledger_findings = payment_ledger.scan_ledgers(
        customers_dir, real_customers
    )
    cancels, cancel_findings = customer_cancel.scan_cancels(
        customers_dir, real_customers, records=records
    )
    findings = list(cancel_findings) + list(ledger_findings)
    if findings:
        raise ValueError("; ".join(findings))
    customers = customer_cancel.active_customers(cancels, customers, month)
    skipped = skipped_folders(customers_dir)
    amount = monthly_amount()
    total = amount * len(customers)
    missing = missing_mail_bodies(customers, month, customers_dir)
    arrears = payment_ledger.arrears_state(
        customers_dir,
        month,
        customers,
        scanned=(records, []),
        cancels=cancels,
    )
    lines = [
        "<!-- %s -->" % (MARKER % month),
        "# %s" % issue_title(month),
        "",
        "Amount due: %s per customer." % MONTHLY_PRICE,
        PAYMENT_LINKS,
        "Customers: %d." % len(customers),
        "Skipped entries: %d (demo or own-repo, not billed)." % len(skipped),
        "Total due: %s for %s." % (format_amount(total), month),
        "",
        "## Customers",
        "",
    ]
    for folder in customers:
        lines.append(
            "- `customers/%s/` - %s. Mail body: `customers/%s/reports/%s-mail.txt`"
            % (folder, MONTHLY_PRICE, folder, month)
        )
    if arrears["debtors"]:
        lines.extend(["", "## Earlier unpaid months", ""])
        lines.append(
            "Earlier months count when they are before %s, have a customer "
            "report, and have no payment. %s itself is not counted as late."
            % (month, month)
        )
        lines.append("")
        for row in arrears["debtors"]:
            lines.append(
                "- `customers/%s/`: owes for earlier months %s; total owed %s."
                % (
                    row["folder"],
                    ", ".join(row["months"]),
                    row["total_text"],
                )
            )
        lines.append("")
        lines.append(
            "Total owed from earlier months by everyone: %s."
            % arrears["total_text"]
        )
    if missing:
        lines.extend(["", "## Mail body missing", ""])
        for path, folder in missing:
            lines.append(
                "Mail body missing: %s (customer `customers/%s/`)."
                % (path, folder)
            )
    lines.extend(
        [
            "",
            "## What to do",
            "",
            "Send each customer the month's mail body from "
            "`customers/<owner>-<repo>/reports/<YYYY-MM>-mail.txt` "
            "(for %s: `customers/<owner>-<repo>/reports/%s-mail.txt`) "
            "with the payment link." % (month, month),
        ]
    )
    if missing:
        lines.append(
            "Write each missing mail body before you send mail. "
            "The issue must never point at a file that does not exist."
        )
    lines.extend(
        [
            "",
            "Collect the payment by hand. This workflow sends no mail and takes no money.",
            "",
        ]
    )
    return "\n".join(lines)


def find_existing_issue(issues, month, title):
    """Return the first issue for this month, open or closed, or None."""
    marker = MARKER % month
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if str(issue.get("title") or "") == title:
            return issue
        if body_has_marker(issue.get("body"), marker):
            return issue
    return None


def list_issues(client, repo):
    """Return all issues in a repository, without pull requests."""
    issues = []
    page = 1
    while page <= 20:
        data = client.get(
            "/repos/%s/issues?%s"
            % (
                repo,
                query(
                    {
                        "direction": "desc",
                        "page": page,
                        "per_page": 100,
                        "sort": "created",
                        "state": "all",
                    }
                ),
            )
        )
        if not isinstance(data, list):
            raise ApiError("the issues response for %s is not a list" % repo)
        issues.extend(
            item
            for item in data
            if isinstance(item, dict) and "pull_request" not in item
        )
        if len(data) < 100:
            break
        page += 1
    return issues


class Client:
    """Small GitHub API client for listing and opening issues."""

    def __init__(self, token, base=API):
        self.token = token
        self.base = base

    def request(self, method, path, payload=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "kingvacua-owner-dues",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            raise ApiError("HTTP %d on %s %s" % (error.code, method, path)) from error
        except Exception as error:  # noqa: BLE001 - one plain error line
            raise ApiError("%s: %s" % (type(error).__name__, error)) from error
        try:
            return json.loads(body) if body else {}
        except ValueError as error:
            raise ApiError("invalid JSON response on %s %s" % (method, path)) from error

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, payload):
        return self.request("POST", path, payload=payload)


def open_monthly_issue(customers_dir, repo, owner, date, client):
    """Open or find the one owner dues issue for the month."""
    if date is None:
        when = dt.datetime.now(dt.timezone.utc).date().isoformat()
    else:
        when = dt.date.fromisoformat(str(date).strip()).isoformat()
    month = when[:7]
    all_customers = list_customers(customers_dir)
    customers = list_customers_for_month(customers_dir, month)
    problems = customer_problems(customers_dir, month)
    if problems:
        raise ValueError("; ".join(problems))
    if not customers:
        line = (
            "No customer folders. No issue opened."
            if not all_customers
            else "All customers are cancelled. No issue opened."
        )
        skipped = skipped_folders(customers_dir)
        if skipped:
            line += " Skipped entries: %d (demo or own-repo, not billed)." % len(skipped)
        return {
            "month": month,
            "customers": [],
            "created": False,
            "issue": None,
            "line": line,
        }
    title = issue_title(month)
    body = render_body(customers, month, customers_dir)
    issues = list_issues(client, repo)
    existing = find_existing_issue(issues, month, title)
    if existing is not None:
        existing_body = str(existing.get("body") or "")
        missing_customers = [
            folder
            for folder in customers
            if not body_names_folder(existing_body, folder)
        ]
        if missing_customers:
            raise ValueError(
                "existing owner dues issue #%s is missing customer %s."
                % (
                    existing.get("number"),
                    ", ".join(
                        "customers/%s/" % folder for folder in missing_customers
                    ),
                )
            )
        number = existing.get("number")
        label = "#%s" % number if number else "an issue"
        return {
            "month": month,
            "customers": customers,
            "created": False,
            "issue": existing,
            "title": title,
            "body": body,
            "line": "Issue %s for %s already exists; no new issue opened." % (label, month),
        }
    created = client.post(
        "/repos/%s/issues" % repo,
        {"title": title, "body": body, "assignees": [owner]},
    )
    number = created.get("number") if isinstance(created, dict) else None
    url = created.get("html_url") if isinstance(created, dict) else ""
    label = "#%s" % number if number else "an issue"
    return {
        "month": month,
        "customers": customers,
        "created": True,
        "issue": created,
        "title": title,
        "body": body,
        "line": "Opened issue %s for %s%s"
        % (label, month, (": " + url) if url else "."),
    }


def main(argv=None, client=None, date=None):
    parser = argparse.ArgumentParser(
        description="Open one monthly issue that reminds the owner to collect payments."
    )
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository as owner/name (default: GITHUB_REPOSITORY or %s)" % DEFAULT_REPO,
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help="GitHub login to assign the issue to (default: %s)" % DEFAULT_OWNER,
    )
    parser.add_argument(
        "--date",
        default=None,
        help="date as YYYY-MM-DD (default: today in UTC)",
    )
    args = parser.parse_args(argv)

    try:
        if date is not None:
            raw_date = date
        elif args.date is not None:
            raw_date = args.date
        else:
            raw_date = dt.datetime.now(dt.timezone.utc).date().isoformat()
        when = dt.date.fromisoformat(str(raw_date).strip()).isoformat()
    except ValueError as error:
        print("owner dues: date must be YYYY-MM-DD: %s" % error, file=sys.stderr)
        return 2

    if client is None:
        token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get(
            "GITHUB_TOKEN", ""
        ).strip()
        if not token:
            print(
                "::error title=GH_TOKEN not set::GH_TOKEN is not set. "
                "The owner dues script needs this repository's own token.",
                file=sys.stderr,
            )
            return 1
        client = Client(token)

    try:
        outcome = open_monthly_issue(
            args.customers_dir, args.repo, args.owner, when, client
        )
    except Exception as error:  # noqa: BLE001 - one plain error line
        print("owner dues: %s" % _reason(error), file=sys.stderr)
        return 1
    print(outcome["line"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
