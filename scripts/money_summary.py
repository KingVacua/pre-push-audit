#!/usr/bin/env python3
"""Write one short monthly money summary issue for the owner.

Usage:
    python3 scripts/money_summary.py --customers-dir customers --repo KingVacua/pre-push-audit
    python3 scripts/money_summary.py --customers-dir customers --repo KingVacua/pre-push-audit --month 2026-12
    python3 scripts/money_summary.py --customers-dir customers --repo KingVacua/pre-push-audit --dry-run

The script lists every real customer folder under `--customers-dir`, using the
same skip rules as `owner_dues.py`: dotfiles and the made-up `EXAMPLE-` folder
are skipped. It reads the same report, mail body and owner dues issue data as
`check_money_cycle.py`.

For the month it opens or updates one issue titled
`Money summary for <YYYY-MM>` with the marker `money-summary:<month>`. The
body is short and plain: the number of real customers, the price each month
from `MONTHLY_PRICE`, the total due for the month, and one line per customer
with its report, mail body and owner dues issue check result, plus whether the
owner dues issue is open or closed. When the summary issue already exists, the
script updates its body only when the facts changed; otherwise it does nothing.
It opens no second issue for the month. It sends no mail, takes no money, and
never edits the owner dues issue or any customer file.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal

import check_money_cycle
import customer_cancel
import owner_dues
import payment_ledger
from customers_watch import MONTHLY_PRICE

DEFAULT_REPO = "KingVacua/pre-push-audit"
MARKER = "money-summary:%s"
TITLE = "Money summary for %s"


def issue_title(month):
    """The plain issue title for one month."""
    return TITLE % month


def issue_marker(month):
    """The hidden marker for the money summary issue of one month."""
    return MARKER % month


def _status(label, gaps):
    """Return one plain pass or fail text for one check."""
    if not gaps:
        return "%s pass" % label
    return "%s fail: %s" % (label, " ".join(gaps))


def collect_facts(customers_dir, month, customers, issues):
    """Return the summary facts for the month from customer files and issues."""
    records, ledger_gaps = payment_ledger.scan_ledgers(customers_dir, customers)
    cancels, cancel_findings = customer_cancel.scan_cancels(
        customers_dir, customers, records=records
    )
    active = customer_cancel.active_customers(cancels, customers, month)
    payment_state = payment_ledger.month_state(
        customers_dir,
        month,
        active,
        scanned=(records, ledger_gaps),
        cancels=cancels,
    )
    dues_issue = check_money_cycle.find_marker_issue(
        issues, owner_dues.MARKER % month
    )
    summary_issue = check_money_cycle.find_marker_issue(
        issues, issue_marker(month)
    )
    arrears = payment_ledger.arrears_state(
        customers_dir,
        month,
        active,
        scanned=(records, ledger_gaps),
        cancels=cancels,
    )
    arrears_by_folder = {
        row["folder"]: row for row in arrears["customers"]
    }
    dues_present = dues_issue is not None
    dues_state = "missing"
    if dues_issue is not None:
        dues_state = str(dues_issue.get("state") or "open").lower()
    summary_gaps = check_money_cycle.dues_gaps(
        month,
        active,
        dues_present,
        dues_issue=dues_issue,
        customers_dir=customers_dir,
        scanned=(records, ledger_gaps),
        cancels=cancels,
    )
    cancel_gaps = list(cancel_findings)
    cancel_gaps.extend(
        check_money_cycle.cancel_issue_gaps(
            month,
            dues_issue=dues_issue,
            summary_issue=summary_issue,
            cancels=cancels,
        )
    )
    rows = []
    for payment_row in payment_state["customers"]:
        folder = payment_row["folder"]
        checks = check_money_cycle.customer_checks(customers_dir, month, folder)
        dues_gaps = check_money_cycle.dues_gaps(
            month,
            [folder],
            dues_present,
            dues_issue=dues_issue,
            check_summary=False,
        )
        arrears_row = arrears_by_folder.get(folder) or {
            "months": [],
            "total_text": owner_dues.format_amount(owner_dues.monthly_amount() * 0),
        }
        rows.append(
            {
                "folder": folder,
                "report": checks["report"] + checks["json"],
                "mail": checks["mail"],
                "dues": dues_gaps,
                "paid": payment_row["paid"],
                "record": payment_row["record"],
                "arrears_months": arrears_row["months"],
                "arrears_total": arrears_row["total_text"],
            }
        )
    return {
        "month": month,
        "customers": rows,
        "dues_state": dues_state,
        "summary_gaps": summary_gaps,
        "ledger_gaps": ledger_gaps,
        "cancel_gaps": cancel_gaps,
        "paid": payment_state["paid"],
        "unpaid": payment_state["unpaid"],
        "collected": payment_state["collected_text"],
        "still_due": payment_state["still_due_text"],
        "arrears_total": arrears["total_text"],
        "arrears_months_total": arrears["total_months"],
    }


def render_body(month, facts):
    """Build the short plain money summary issue body."""
    amount = owner_dues.monthly_amount()
    total = amount * len(facts["customers"])
    lines = [
        "<!-- %s -->" % issue_marker(month),
        "# %s" % issue_title(month),
        "",
        "Customers: %d." % len(facts["customers"]),
        "Price: %s." % MONTHLY_PRICE,
        "Total due for %s: %s." % (month, owner_dues.format_amount(total)),
        "",
    ]
    if facts.get("summary_gaps"):
        lines.append(
            "Dues issue summary fail: %s." % " ".join(facts["summary_gaps"])
        )
    else:
        lines.append("Dues issue summary pass.")
    if facts.get("ledger_gaps"):
        lines.append("Ledger fail: %s." % " ".join(facts["ledger_gaps"]))
    else:
        lines.append("Ledger pass.")
    if facts.get("cancel_gaps"):
        lines.append("Cancel fail: %s." % " ".join(facts["cancel_gaps"]))
    lines.extend(["", "## Customers", ""])
    for row in facts["customers"]:
        lines.append(
            "- `%s`: %s; %s; %s. Dues issue state: %s."
            % (
                row["folder"],
                _status("report", row["report"]),
                _status("mail body", row["mail"]),
                _status("dues issue", row["dues"]),
                facts["dues_state"],
            )
        )
    lines.extend(["", "## Payments", ""])
    for row in facts["customers"]:
        if row.get("paid"):
            record = row.get("record") or {}
            amount = owner_dues.format_amount(Decimal(record.get("amount") or "0"))
            lines.append(
                "- `%s`: paid for %s (%s on %s)."
                % (row["folder"], month, amount, record.get("date") or "")
            )
        else:
            lines.append("- `%s`: unpaid for %s." % (row["folder"], month))
    lines.append(
        "Total collected for %s: %s." % (month, facts.get("collected") or "$0.00")
    )
    lines.append(
        "Total still due for %s: %s." % (month, facts.get("still_due") or "$0.00")
    )
    lines.append("An unpaid customer is not a gap.")
    lines.extend(
        [
            "",
            "## Earlier unpaid months",
            "",
            "Earlier months count when they are before %s, have a customer "
            "report, and have no payment. %s itself is not counted as late."
            % (month, month),
            "",
        ]
    )
    for row in facts["customers"]:
        months = row.get("arrears_months") or []
        if months:
            lines.append(
                "- `%s`: owes for earlier months %s; total owed %s."
                % (
                    row["folder"],
                    ", ".join(months),
                    row.get("arrears_total") or "$0.00",
                )
            )
        else:
            lines.append(
                "- `%s`: owes for earlier months none; total owed $0.00."
                % row["folder"]
            )
    lines.append(
        "Total owed from earlier months by everyone: %s."
        % (facts.get("arrears_total") or "$0.00")
    )
    lines.extend(
        [
            "",
            "This summary sends no mail and takes no money.",
            "",
        ]
    )
    return "\n".join(lines)


def check_month(customers_dir, repo, month, client, dry_run=False):
    """Check one month and open, update or leave the one summary issue."""
    month = check_money_cycle.parse_month(month)
    customers = owner_dues.list_customers(customers_dir)
    if not customers:
        _records, ledger_findings = payment_ledger.scan_ledgers(
            customers_dir, customers
        )
        _cancels, cancel_findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=_records
        )
        if not ledger_findings and not cancel_findings:
            return {
                "month": month,
                "customers": [],
                "facts": None,
                "body": "",
                "gaps": [],
                "action": "none",
                "line": "No customer folders. No issue opened.",
            }

    issues = check_money_cycle.list_issues(client, repo)
    facts = collect_facts(customers_dir, month, customers, issues)
    body = render_body(month, facts)
    gaps = list(facts.get("summary_gaps") or [])
    gaps.extend(facts.get("ledger_gaps") or [])
    gaps.extend(facts.get("cancel_gaps") or [])
    for row in facts["customers"]:
        gaps.extend(row["report"])
        gaps.extend(row["mail"])
        gaps.extend(row["dues"])
    title = issue_title(month)
    existing = check_money_cycle.find_marker_issue(issues, issue_marker(month))

    if existing is None:
        if dry_run:
            return {
                "month": month,
                "customers": customers,
                "facts": facts,
                "body": body,
                "gaps": gaps,
                "action": "dry-run-open",
                "line": 'Dry run: would open issue "%s" for %s.' % (title, month),
            }
        created = client.post(
            "/repos/%s/issues" % repo, {"title": title, "body": body}
        )
        if not isinstance(created, dict):
            raise check_money_cycle.ApiError("the new issue response is not an object")
        number = created.get("number")
        url = created.get("html_url") or ""
        label = "#%s" % number if number else "an issue"
        return {
            "month": month,
            "customers": customers,
            "facts": facts,
            "body": body,
            "gaps": gaps,
            "action": "opened",
            "issue": created,
            "line": "Opened issue %s for %s%s"
            % (label, month, (": " + url) if url else "."),
        }

    number = existing.get("number")
    label = "#%s" % number if number else "an issue"
    existing_body = str(existing.get("body") or "")
    if existing_body.strip() == body.strip():
        return {
            "month": month,
            "customers": customers,
            "facts": facts,
            "body": body,
            "gaps": gaps,
            "action": "none",
            "issue": existing,
            "line": "Issue %s for %s already has the same summary; nothing done."
            % (label, month),
        }
    if dry_run:
        return {
            "month": month,
            "customers": customers,
            "facts": facts,
            "body": body,
            "gaps": gaps,
            "action": "dry-run-update",
            "issue": existing,
            "line": "Dry run: would update issue %s for %s because the facts changed."
            % (label, month),
        }
    if not number:
        raise check_money_cycle.ApiError("the money summary issue has no number to update")
    client.patch("/repos/%s/issues/%s" % (repo, number), {"body": body})
    return {
        "month": month,
        "customers": customers,
        "facts": facts,
        "body": body,
        "gaps": gaps,
        "action": "updated",
        "issue": existing,
        "line": "Updated issue %s for %s because the facts changed."
        % (label, month),
    }


def main(argv=None, client=None, month=None):
    parser = argparse.ArgumentParser(
        description="Write one short monthly money summary issue for the owner."
    )
    parser.add_argument(
        "--customers-dir",
        default="customers",
        help="customer folder root (default: customers)",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="repository as owner/name (default: GITHUB_REPOSITORY or %s)"
        % DEFAULT_REPO,
    )
    parser.add_argument(
        "--month",
        default=None,
        help="month as YYYY-MM (default: current month in UTC)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what it would do and write nothing",
    )
    args = parser.parse_args(argv)

    try:
        raw_month = (
            month
            if month is not None
            else (
                args.month
                if args.month is not None
                else check_money_cycle.current_month()
            )
        )
        chosen = check_money_cycle.parse_month(raw_month)
    except ValueError as error:
        print("money summary: %s" % error, file=sys.stderr)
        return 2

    if client is None:
        token = os.environ.get("GH_TOKEN", "").strip() or os.environ.get(
            "GITHUB_TOKEN", ""
        ).strip()
        if not token:
            print(
                "::error title=GH_TOKEN not set::GH_TOKEN is not set. "
                "The money summary script needs this repository's own token.",
                file=sys.stderr,
            )
            return 1
        client = check_money_cycle.Client(token)

    try:
        outcome = check_month(
            args.customers_dir,
            args.repo,
            chosen,
            client,
            dry_run=args.dry_run,
        )
    except Exception as error:  # noqa: BLE001 - one plain error line
        print("money summary: %s" % check_money_cycle._reason(error), file=sys.stderr)
        return 1
    print(outcome["line"])
    for gap in outcome.get("gaps") or []:
        print("money summary: %s" % gap)
    return 1 if outcome.get("gaps") else 0


if __name__ == "__main__":
    sys.exit(main())
