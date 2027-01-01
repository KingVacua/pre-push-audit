#!/usr/bin/env python3
"""Show where every customer stands, using the shared money facts.

Usage:
    python3 scripts/customer_status.py
    python3 scripts/customer_status.py --month 2026-12
    python3 scripts/customer_status.py --month 2026-12 --json
    python3 scripts/customer_status.py --customer acme-widgets
    python3 scripts/customer_status.py --reports --strict

By default the command reads the same customer folders, README start dates,
reports, payment ledgers and cancellation files as the other money scripts. It
prints one plain block per real customer folder in folder name order, skipping
`EXAMPLE-` folders and dotfiles. Each block names the repository, folder, first
month seen, last report committed, last month paid and amount, month now due
and amount, and a one line standing: `paid up`, `due this month`, `behind
since <month>`, `cancelled from <month>`, or `not started`. The totals section
matches `money_summary` for the same month.

`--json` prints the same facts in a stable shape. `--customer <folder>` shows
one customer only and refuses an unknown or `EXAMPLE-` folder. The script only
reads and prints: it never writes a file, opens or edits an issue, sends mail,
touches GitHub or stores card data. It exits nonzero with a plain line naming
the file only on a broken or corrupt ledger, cancel file or unreadable folder.

`--reports` keeps the older report-freshness view with `OVERDUE` and
`NO REPORT FOR YYYY-MM`. Without `--strict` that view exits 0 when a report is
needed; with `--strict` it exits 1. A folder with a missing or invalid field
exits 2 and names the folder.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

import report_safety as safety
from decimal import Decimal

CUSTOMERS_DIR = "customers"
OVERDUE_DAYS = 32
EXAMPLE_PREFIX = "EXAMPLE-"
CUSTOMER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MAX_CUSTOMER_NAME = 200
MAX_ERROR_LINE = 300
REQUIRED_FIELDS = (
    "Repository",
    "Start date",
    "Price",
    "Day 1 findings",
    "Last monthly report",
)
FIELD_ALIASES = {
    "repository": "Repository",
    "repository address": "Repository",
    "start date": "Start date",
    "started": "Start date",
    "price": "Price",
    "day 1 findings": "Day 1 findings",
    "found on day 1": "Day 1 findings",
    "day 1": "Day 1 findings",
    "last monthly report": "Last monthly report",
    "last report": "Last monthly report",
}
NO_REPORT = {"", "-", "none", "never", "no report", "n/a", "na"}
KEY_LINE = re.compile(r"^\s*(?:[-*]\s*)?([A-Za-z][A-Za-z0-9 _-]*?)\s*:\s*(.*?)\s*$")
HEADING = re.compile(r"^\s*##\s+(.+?)\s*$")
BULLET = re.compile(r"^\s*[-*]\s+(.+?)\s*$")
MONTHLY_REPORT = re.compile(r"(?<![0-9])(\d{4}-\d{2})(?:-\d{2})?\.md$")


def _normalize_key(text):
    return re.sub(r"\s+", " ", str(text).strip().lower().replace("_", " ").replace("-", " "))


def _parse_date(value):
    return dt.date.fromisoformat(str(value).strip())


def _read_customer(folder, path):
    """Return (record, errors) for one customer README."""
    errors = []
    fields = {}
    raw_fields = {}
    fixes = 0
    fixed_section = False
    section = None
    try:
        lines = safety.read_text(path, label="README.md", allow_empty=True).splitlines()
    except (OSError, ValueError) as error:
        return None, [
            {
                "folder": folder,
                "field": "README.md",
                "message": "cannot read README.md: %s" % safety.one_line(error),
            }
        ]

    for raw in lines:
        heading = HEADING.match(raw)
        if heading:
            section = _normalize_key(heading.group(1))
            if section == "fixed":
                fixed_section = True
            continue
        match = KEY_LINE.match(raw)
        if match:
            key = _normalize_key(match.group(1))
            value = match.group(2).strip()
            raw_fields[key] = value
            canonical = FIELD_ALIASES.get(key)
            if canonical:
                fields[canonical] = value
        if section == "fixed":
            bullet = BULLET.match(raw)
            if bullet and bullet.group(1).strip():
                fixes += 1

    for field in REQUIRED_FIELDS:
        if field not in fields:
            errors.append(
                {"folder": folder, "field": field, "message": "missing field: %s" % field}
            )
            continue
        value = fields[field]
        if field == "Last monthly report":
            if value.strip().lower() in NO_REPORT:
                fields[field] = None
            else:
                try:
                    fields[field] = _parse_date(value)
                except ValueError:
                    errors.append(
                        {
                            "folder": folder,
                            "field": field,
                            "message": "invalid date in %s: %s" % (field, value),
                        }
                    )
        elif not value.strip():
            errors.append(
                {"folder": folder, "field": field, "message": "missing field: %s" % field}
            )
        elif field == "Start date":
            try:
                fields[field] = _parse_date(value)
            except ValueError:
                errors.append(
                    {
                        "folder": folder,
                        "field": field,
                        "message": "invalid date in %s: %s" % (field, value),
                    }
                )

    if not fixed_section:
        if "fixed" in raw_fields or "fixes" in raw_fields:
            value = raw_fields.get("fixed", raw_fields.get("fixes", "")).strip()
            if value.isdigit():
                fixes = int(value)
            elif value:
                fixes = 1
            else:
                errors.append(
                    {"folder": folder, "field": "Fixed", "message": "missing field: Fixed"}
                )
        else:
            errors.append(
                {"folder": folder, "field": "Fixed", "message": "missing field: Fixed"}
            )

    if errors:
        return None, errors
    folder_path = os.path.dirname(path)
    report_months = monthly_report_months(folder_path)
    last_report = fields["Last monthly report"]
    if report_months:
        latest_month = report_months[-1]
        if last_report is None or last_report.strftime("%Y-%m") < latest_month:
            last_report = dt.date.fromisoformat(latest_month + "-01")
    return (
        {
            "folder": folder,
            "repository": fields["Repository"],
            "start_date": fields["Start date"],
            "price": fields["Price"],
            "day_1_findings": fields["Day 1 findings"],
            "fixes": fixes,
            "last_report": last_report,
            "reports_dir_exists": report_months is not None,
            "report_months": report_months or [],
        },
        [],
    )


def monthly_report_months(folder_path):
    """Return the report months in one customer folder, or None when absent."""
    reports_dir = os.path.join(folder_path, "reports")
    if not os.path.isdir(reports_dir):
        return None
    months = set()
    try:
        names = os.listdir(reports_dir)
    except OSError:
        return []
    for name in names:
        if name.startswith("."):
            continue
        if not os.path.isfile(os.path.join(reports_dir, name)):
            continue
        match = MONTHLY_REPORT.search(name)
        if match:
            months.add(match.group(1))
    return sorted(months)


def customer_name_problem(folder):
    """Return one plain reason a customer folder name is not safe, or None."""
    name = str(folder or "")
    if not name.strip():
        return "missing customer folder name"
    if len(name) > MAX_CUSTOMER_NAME:
        return "customer folder name is too long"
    if name != name.strip():
        return "customer folder name must not have leading or trailing spaces"
    if name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        return "customer folder name must be one plain folder name"
    if name.startswith("."):
        return "customer folder name must not start with a dot"
    if not CUSTOMER_NAME_RE.match(name):
        return (
            "customer folder name must use only ASCII letters, digits, dot, "
            "dash or underscore"
        )
    return None


def is_safe_customer_folder(customers_dir, folder):
    """True when folder is a safe non-symlink folder inside customers_dir."""
    if customer_name_problem(folder):
        return False
    path = os.path.join(customers_dir, folder)
    if os.path.islink(path):
        return False
    try:
        root = os.path.realpath(customers_dir)
        real = os.path.realpath(path)
        return real != root and os.path.commonpath([root, real]) == root
    except (OSError, ValueError):
        return False


def unsafe_customer_errors(customers_dir):
    """Return plain folder errors for unsafe names and symlink folders."""
    errors = []
    try:
        names = sorted(os.listdir(customers_dir))
    except OSError:
        return errors
    for name in names:
        if name.startswith("."):
            continue
        path = os.path.join(customers_dir, name)
        if os.path.islink(path):
            errors.append(
                {
                    "folder": name,
                    "field": "",
                    "message": "customer folder is a symlink; skipped",
                }
            )
            continue
        if os.path.isdir(path) and customer_name_problem(name):
            errors.append(
                {
                    "folder": name,
                    "field": "",
                    "message": customer_name_problem(name),
                }
            )
    return errors


def load_customers(customers_dir=CUSTOMERS_DIR):
    """Read every customer folder. Return (records, errors)."""
    records = []
    errors = []
    if not os.path.isdir(customers_dir):
        return records, errors
    try:
        names = sorted(os.listdir(customers_dir))
    except OSError as error:
        return records, [
            {
                "folder": customers_dir,
                "field": "",
                "message": "cannot read customer folder: %s" % error,
            }
        ]
    errors.extend(unsafe_customer_errors(customers_dir))
    for name in names:
        if name.startswith("."):
            continue
        folder_path = os.path.join(customers_dir, name)
        if os.path.islink(folder_path):
            continue
        if not os.path.isdir(folder_path):
            continue
        if customer_name_problem(name):
            continue
        readme = os.path.join(folder_path, "README.md")
        if not os.path.isfile(readme):
            errors.append(
                {"folder": name, "field": "README.md", "message": "missing README.md"}
            )
            continue
        record, problems = _read_customer(name, readme)
        if problems:
            errors.extend(problems)
        else:
            records.append(record)
    return records, errors


def is_example_folder(folder):
    """True for the made-up example customer folder."""
    return str(folder or "").strip().upper().startswith(EXAMPLE_PREFIX)


def is_overdue(record, today):
    """True when the last report is missing or more than 32 days old."""
    last = record.get("last_report")
    if last is None:
        return True
    return (today - last).days > OVERDUE_DAYS


def has_report_for_month(record, today):
    """True when the customer has a report for the current month."""
    month = today.strftime("%Y-%m")
    if record.get("reports_dir_exists"):
        return month in set(record.get("report_months") or [])
    last = record.get("last_report")
    return last is not None and last.strftime("%Y-%m") == month


def missing_current_month(record, today):
    """True when the customer has no report for the current month."""
    return not has_report_for_month(record, today)


def format_line(record, today):
    """One line for one customer, with OVERDUE and current-month flags."""
    last = record["last_report"]
    last_text = last.isoformat() if last else "none"
    line = "%s: start %s, fixes %d, last report %s" % (
        record["folder"],
        record["start_date"].isoformat(),
        record["fixes"],
        last_text,
    )
    if is_overdue(record, today):
        if last is None:
            line += " (OVERDUE: no report)"
        else:
            line += " (OVERDUE: %d days)" % (today - last).days
    if missing_current_month(record, today):
        line += " (NO REPORT FOR %s)" % today.strftime("%Y-%m")
    return line


class MoneySourceError(Exception):
    """A broken, corrupt or unreadable customer source file."""


def _one_line(value):
    return " ".join(str(value or "").split())


def _short(value, limit=MAX_ERROR_LINE):
    text = _one_line(value)
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _reason(error):
    return _short(error) or type(error).__name__


def _money_helpers():
    import check_money_cycle
    import customer_cancel
    import owner_dues
    import payment_ledger

    return check_money_cycle, customer_cancel, owner_dues, payment_ledger


def _append_error(errors, message):
    text = _short(message)
    if text and text not in errors:
        errors.append(text)


def collect_money_status(customers_dir, month, customer=None, errors=None):
    """Return the plain money status facts for every shown customer."""
    (
        check_money_cycle,
        customer_cancel,
        owner_dues,
        payment_ledger,
    ) = _money_helpers()
    if errors is None:
        errors = []
    month = check_money_cycle.parse_month(month)
    try:
        all_customers = owner_dues.list_customers(customers_dir)
    except OSError as error:
        raise MoneySourceError(
            "cannot read customer folder %s: %s"
            % (customers_dir, _reason(error))
        ) from error
    if customer is not None:
        customer = str(customer)
        if owner_dues.is_skipped_folder(customers_dir, customer):
            raise ValueError("skipped folders cannot be shown: %s" % _short(customer))
        name_problem = customer_name_problem(customer)
        if name_problem:
            raise ValueError("invalid customer folder name: %s" % name_problem)
        if customer not in all_customers:
            if os.path.islink(os.path.join(customers_dir, customer)):
                raise ValueError(
                    "customer folder is a symlink: %s" % _short(customer)
                )
            raise ValueError("unknown customer: %s" % _short(customer))
        shown = [customer]
    else:
        shown = list(all_customers)
        for item in unsafe_customer_errors(customers_dir):
            _append_error(
                errors,
                "customers/%s: %s"
                % (item["folder"], item["message"]),
            )
    valid_shown = []
    for folder in shown:
        folder_path = os.path.join(customers_dir, folder)
        try:
            os.listdir(folder_path)
        except OSError as error:
            message = "customers/%s: cannot read customer folder: %s" % (
                folder,
                _reason(error),
            )
            if customer is not None:
                raise MoneySourceError(message) from error
            _append_error(errors, message)
            continue
        if not os.path.isfile(os.path.join(folder_path, "README.md")):
            message = "customers/%s: missing README.md" % folder
            if customer is not None:
                raise MoneySourceError(message)
            _append_error(errors, message)
            continue
        valid_shown.append(folder)
    shown = valid_shown

    records, ledger_findings = payment_ledger.scan_ledgers(
        customers_dir, all_customers
    )
    for finding in ledger_findings:
        _append_error(errors, finding)
    cancels, cancel_findings = customer_cancel.scan_cancels(
        customers_dir, all_customers, records=records
    )
    for finding in cancel_findings:
        _append_error(errors, finding)

    scanned = (records, ledger_findings)
    month_state = payment_ledger.month_state(
        customers_dir,
        month,
        shown,
        scanned=scanned,
        cancels=cancels,
    )
    arrears = payment_ledger.arrears_state(
        customers_dir,
        month,
        shown,
        scanned=scanned,
        cancels=cancels,
    )
    paid_by_folder = {
        row["folder"]: row["paid"] for row in month_state["customers"]
    }
    arrears_by_folder = {
        row["folder"]: row for row in arrears["customers"]
    }
    price = owner_dues.monthly_amount()
    zero = owner_dues.format_amount(price * 0)
    rows = []
    for folder in shown:
        repository = check_money_cycle.customer_repository(
            customers_dir, folder
        )
        first_month = customer_cancel.first_recorded_month(
            customers_dir, folder, records=records
        )
        report_months = payment_ledger.report_months(customers_dir, folder)
        last_report = report_months[-1] if report_months else None
        paid_records = records.get(folder) or {}
        last_paid = max(paid_records) if paid_records else None
        last_paid_amount = None
        if last_paid is not None:
            last_paid_amount = owner_dues.format_amount(
                Decimal(str(paid_records[last_paid].get("amount") or "0"))
            )
        stopped = str((cancels.get(folder) or {}).get("month") or "")
        cancelled_for_month = customer_cancel.is_cancelled(
            cancels, folder, month
        )
        if cancelled_for_month:
            standing = "cancelled from %s" % stopped
            month_due = None
            amount_due = zero
        else:
            month_due = month
            paid_current = bool(paid_by_folder.get(folder))
            amount_due = (
                zero if paid_current else owner_dues.format_amount(price)
            )
            arrears_row = arrears_by_folder.get(folder) or {}
            months = list(arrears_row.get("months") or [])
            if not report_months:
                standing = "not started"
            elif months:
                standing = "behind since %s" % months[0]
            elif paid_current:
                standing = "paid up"
            else:
                standing = "due this month"
        rows.append(
            {
                "folder": folder,
                "repository": repository,
                "first_month_seen": first_month,
                "last_report_committed": last_report,
                "last_month_paid": last_paid,
                "last_paid_amount": last_paid_amount,
                "month_now_due": month_due,
                "amount_due": amount_due,
                "standing": standing,
            }
        )
    totals = {
        "customers": len(shown),
        "active": len(month_state["customers"]),
        "cancelled": len(shown) - len(month_state["customers"]),
        "paid_current_month": len(month_state["paid"]),
        "collected_current_month": month_state["collected_text"],
        "due_current_month": month_state["still_due_text"],
        "behind_earlier_months": arrears["total_text"],
    }
    return {
        "schema_version": 1,
        "month": month,
        "customers": rows,
        "totals": totals,
    }


def format_money_status(status):
    """Build the plain blocks and totals for the money status view."""
    lines = []
    for row in status["customers"]:
        paid = "none"
        if row["last_month_paid"] is not None:
            paid = "%s (%s)" % (
                row["last_month_paid"],
                row["last_paid_amount"],
            )
        due = "none (%s)" % row["amount_due"]
        if row["month_now_due"] is not None:
            due = "%s (%s)" % (row["month_now_due"], row["amount_due"])
        lines.extend(
            [
                "Folder: %s" % row["folder"],
                "Repository: %s" % row["repository"],
                "First month seen: %s" % (row["first_month_seen"] or "none"),
                "Last report committed: %s"
                % (row["last_report_committed"] or "none"),
                "Last month paid: %s" % paid,
                "Month now due: %s" % due,
                "Standing: %s" % row["standing"],
                "",
            ]
        )
    totals = status["totals"]
    lines.extend(
        [
            "Totals:",
            "Customers: %d" % totals["customers"],
            "Active: %d" % totals["active"],
            "Cancelled: %d" % totals["cancelled"],
            "Paid this month: %d" % totals["paid_current_month"],
            "Collected this month: %s" % totals["collected_current_month"],
            "Due this month: %s" % totals["due_current_month"],
            "Behind from earlier months: %s"
            % totals["behind_earlier_months"],
        ]
    )
    return "\n".join(lines)


def _run_money_status(args):
    import check_money_cycle

    try:
        raw_month = (
            args.month
            if args.month is not None
            else check_money_cycle.current_month()
        )
        chosen = check_money_cycle.parse_month(raw_month)
    except ValueError as error:
        print("Error: %s" % _reason(error), file=sys.stderr)
        return 2
    errors = []
    try:
        status = collect_money_status(
            args.customers_dir,
            chosen,
            customer=args.customer,
            errors=errors,
        )
    except MoneySourceError as error:
        print("Error: %s" % _reason(error), file=sys.stderr)
        return 1
    except ValueError as error:
        print("Error: %s" % _reason(error), file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - one plain error line
        print("Error: %s" % _reason(error), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(status, indent=2))
    else:
        print(format_money_status(status))
    for line in errors:
        print("Error: %s" % _short(line), file=sys.stderr)
    return 1 if errors else 0


def _run_reports(args, today):
    if today is None:
        if args.today is not None:
            try:
                today = dt.date.fromisoformat(args.today)
            except ValueError:
                print(
                    "Error: date must be YYYY-MM-DD: %s" % _short(args.today),
                    file=sys.stderr,
                )
                return 2
        else:
            today = dt.datetime.now(dt.timezone.utc).date()

    records, errors = load_customers(args.customers_dir)
    import owner_dues

    skipped = set(owner_dues.skipped_folders(args.customers_dir))
    records = [record for record in records if record["folder"] not in skipped]
    errors = [error for error in errors if error["folder"] not in skipped]
    for record in records:
        print(format_line(record, today))
    for error in errors:
        print(
            "Error: %s: %s" % (error["folder"], error["message"]),
            file=sys.stderr,
        )
    if errors:
        return 2
    if not records:
        print("No customer folders.")
        return 0
    needing_report = [
        record
        for record in records
        if is_overdue(record, today) or missing_current_month(record, today)
    ]
    if args.strict and needing_report:
        return 1
    return 0


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(_one_line(message))


def main(argv=None, today=None):
    parser = _ArgumentParser(
        description="Show where every customer stands: paid, due, behind, cancelled or not started."
    )
    parser.add_argument(
        "--customers-dir",
        default=CUSTOMERS_DIR,
        help="customer folder root (default: %s)" % CUSTOMERS_DIR,
    )
    parser.add_argument(
        "--month",
        default=None,
        help="month as YYYY-MM (default: current month in UTC)",
    )
    parser.add_argument(
        "--customer",
        default=None,
        help="show one customer folder only",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the same facts as JSON",
    )
    parser.add_argument(
        "--reports",
        action="store_true",
        help="show the older monthly report overdue view",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="with --reports, exit 1 when any customer is overdue",
    )
    parser.add_argument(
        "--today",
        default=None,
        help="with --reports, date as YYYY-MM-DD (default: today in UTC)",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        print("Error: %s" % _short(error), file=sys.stderr)
        return 2
    if args.reports or args.strict or args.today is not None or today is not None:
        if args.json or args.customer is not None or args.month is not None:
            print(
                "Error: --reports, --strict and --today cannot be combined "
                "with --json, --customer or --month.",
                file=sys.stderr,
            )
            return 2
        return _run_reports(args, today)
    return _run_money_status(args)


if __name__ == "__main__":
    sys.exit(main())
