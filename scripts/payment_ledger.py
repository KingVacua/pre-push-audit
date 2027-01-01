#!/usr/bin/env python3
"""Read and check the small payment ledger kept under each customer folder.

Each real customer folder may hold one JSON file per paid month at
`customers/<owner>-<repo>/payments/<YYYY-MM>.json`. The shape is:

    {
      "schema_version": 1,
      "customer": "<customer-folder>",
      "month": "YYYY-MM",
      "amount": "19.77",
      "date": "YYYY-MM-DD",
      "note": "payment link reference"
    }

`amount` is a string in dollars with exactly two decimals. `date` is the day
the payment arrived and may differ from the ledger month. `note` is free text
that Jermont types. The shape has no field for a card number, a bank number or
any other payment credential.

`EXAMPLE-` folders and dotfiles are skipped, like the other money scripts.
The ledger is a record only: it sends no mail, opens no issue and takes no
money.

Arrears are earlier months that count as unpaid for a customer. A month counts
when it is before the reference month, the customer folder was active that
month (its README `Start date` is that month or earlier), a non-empty monthly
report `reports/<YYYY-MM>.md` exists, and no valid ledger record exists for that
customer and month. The reference month itself is never counted as late while
its cycle is in progress. The total owed is the count of those months times the
one `MONTHLY_PRICE` constant.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from decimal import Decimal, InvalidOperation

import customer_cancel
import customer_status
import owner_dues

LEDGER_DIR = "payments"
SCHEMA_VERSION = 1
MONTH_RE = re.compile(r"^(?!0000)\d{4}-(?:0[1-9]|1[0-2])$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
AMOUNT_RE = re.compile(r"^\d+\.\d{2}$")
FIELDS = ("schema_version", "customer", "month", "amount", "date", "note")
START_DATE_LINE = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?Start date\s*:\s*(\S+)"
)
REPORT_MONTH_FILE = re.compile(
    r"^(?!0000)(\d{4}-(?:0[1-9]|1[0-2]))\.md$"
)


def _one_line(value):
    return " ".join(str(value or "").split())


def _short(value, limit=300):
    text = _one_line(value)
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _reason(error):
    return _short(error) or type(error).__name__


def amount_text():
    """Return the monthly price as a two-decimal dollar string, without `$`."""
    return str(owner_dues.monthly_amount().quantize(Decimal("0.01")))


def format_amount(value):
    """Return a Decimal dollar amount as `$0.00`."""
    return owner_dues.format_amount(value)


def parse_month(value):
    """Return a checked `YYYY-MM` month."""
    text = str(value or "").strip()
    if not MONTH_RE.match(text):
        raise ValueError("month must be YYYY-MM: %s" % _short(value))
    return text


def parse_date(value):
    """Return a checked `YYYY-MM-DD` date, normalizing compact dates too."""
    text = str(value or "").strip()
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError as error:
        raise ValueError("date must be YYYY-MM-DD: %s" % _short(value)) from error


def normalize_note(value):
    """Return a free-text note as one trimmed line."""
    return _one_line(value)


def ledger_path(customers_dir, folder, month):
    """Path of the one ledger file for a customer and month."""
    return os.path.join(customers_dir, folder, LEDGER_DIR, month + ".json")


def record_document(folder, month, amount, date, note):
    """Build the one documented ledger JSON object."""
    return {
        "schema_version": SCHEMA_VERSION,
        "customer": folder,
        "month": month,
        "amount": amount,
        "date": date,
        "note": note,
    }


def validate_record(data, folder, filename_month=None):
    """Return a list of plain shape reasons for one ledger object."""
    if not isinstance(data, dict):
        return ["ledger file must be a JSON object"]
    reasons = []
    for field in FIELDS:
        if field not in data:
            reasons.append("missing field `%s`" % field)
    for field in sorted(data):
        if field not in FIELDS:
            reasons.append("unexpected field `%s`" % field)

    if "schema_version" in data:
        value = data.get("schema_version")
        if isinstance(value, bool) or not isinstance(value, int) or value != SCHEMA_VERSION:
            reasons.append("schema_version must be %d" % SCHEMA_VERSION)
    if "customer" in data:
        value = data.get("customer")
        if not isinstance(value, str) or value != folder:
            reasons.append("customer must be `%s`" % folder)
    if "month" in data:
        value = data.get("month")
        if not isinstance(value, str) or not MONTH_RE.match(value):
            reasons.append("month must be YYYY-MM")
        elif filename_month and value != filename_month:
            reasons.append(
                "month `%s` does not match file name month `%s`"
                % (value, filename_month)
            )
    if "amount" in data:
        value = data.get("amount")
        if not isinstance(value, str) or not AMOUNT_RE.match(value):
            reasons.append(
                'amount must be a two-decimal dollar string like "%s"'
                % amount_text()
            )
        else:
            try:
                paid = Decimal(value)
            except InvalidOperation:
                paid = None
            if paid != owner_dues.monthly_amount():
                reasons.append(
                    "amount %s is not the monthly price %s"
                    % (value, amount_text())
                )
    if "date" in data:
        value = data.get("date")
        if not isinstance(value, str) or not DATE_RE.match(value):
            reasons.append("date must be YYYY-MM-DD")
        else:
            try:
                dt.date.fromisoformat(value)
            except ValueError:
                reasons.append("date is not a real calendar date")
    if "note" in data:
        value = data.get("note")
        if not isinstance(value, str):
            reasons.append("note must be text")
        elif not value.strip():
            reasons.append("note must not be empty")
    return reasons


def _month_hint(data, filename_month):
    if isinstance(data, dict):
        value = data.get("month")
        if isinstance(value, str) and MONTH_RE.match(value):
            return value
    return filename_month


def _payments_entries(path):
    """Yield (name, full_path) for non-dot entries in one folder."""
    try:
        names = sorted(os.listdir(path))
    except OSError:
        return
    for name in names:
        if name.startswith("."):
            continue
        yield name, os.path.join(path, name)


def _misplaced_under_unknown(path, prefix):
    findings = []
    if not os.path.isdir(path):
        return findings
    for name, full in _payments_entries(path):
        rel = prefix + "/" + name
        if os.path.isdir(full):
            findings.append("Ledger file is misplaced: %s." % rel)
        else:
            findings.append("Ledger file is misplaced: %s." % rel)
    return findings


def scan_ledgers(customers_dir, customers=None, require_folder=True):
    """Read every ledger file and return (records, findings).

    `records` maps a real customer folder to {month: record} for valid records.
    `findings` holds one plain line for each corrupt, misplaced or invalid file
    and for duplicate months.
    """
    if customers is None:
        try:
            customers = owner_dues.list_customers(customers_dir)
        except OSError as error:
            if require_folder:
                return {}, ["Cannot read customer folder: %s." % _reason(error)]
            customers = []
    real = set(customers)
    records = {}
    findings = []
    if not os.path.isdir(customers_dir):
        return records, findings
    try:
        names = sorted(os.listdir(customers_dir))
    except OSError as error:
        return records, ["Cannot read customer folder: %s." % _reason(error)]
    skipped = set(owner_dues.skipped_folders(customers_dir))

    for name in names:
        if name.startswith("."):
            continue
        top = os.path.join(customers_dir, name)
        if os.path.islink(top) or customer_status.customer_name_problem(name):
            continue
        if not os.path.isdir(top):
            continue
        if name in skipped:
            continue
        if name == LEDGER_DIR:
            findings.extend(
                _misplaced_under_unknown(top, "customers/%s" % LEDGER_DIR)
            )
            continue
        if name not in real:
            payments_dir = os.path.join(top, LEDGER_DIR)
            if os.path.isdir(payments_dir):
                findings.extend(
                    _misplaced_under_unknown(
                        payments_dir, "customers/%s/%s" % (name, LEDGER_DIR)
                    )
                )
            continue

        payments_dir = os.path.join(top, LEDGER_DIR)
        if not os.path.lexists(payments_dir):
            continue
        if os.path.islink(payments_dir) or not os.path.isdir(payments_dir):
            findings.append(
                "Ledger path is not a folder: customers/%s/%s."
                % (name, LEDGER_DIR)
            )
            continue
        try:
            os.listdir(payments_dir)
        except OSError as error:
            findings.append(
                "Ledger folder cannot be read: customers/%s/%s: %s."
                % (name, LEDGER_DIR, _reason(error))
            )
            continue

        seen_months = {}
        duplicated_months = set()
        for entry_name, full in _payments_entries(payments_dir):
            rel = "customers/%s/%s/%s" % (name, LEDGER_DIR, entry_name)
            filename_month = None
            if entry_name.endswith(".json"):
                candidate = entry_name[:-5]
                if MONTH_RE.match(candidate):
                    filename_month = candidate
            if os.path.islink(full) or not os.path.isfile(full):
                findings.append("Ledger file is misplaced: %s." % rel)
                continue
            misplaced = filename_month is None
            if misplaced:
                findings.append(
                    "Ledger file is misplaced: %s must be named YYYY-MM.json."
                    % rel
                )
            if not entry_name.endswith(".json"):
                continue
            try:
                with open(full, encoding="utf-8") as handle:
                    data = json.load(handle)
            except OSError as error:
                findings.append(
                    "Ledger file cannot be read: %s: %s."
                    % (rel, _reason(error))
                )
                continue
            except ValueError as error:
                findings.append(
                    "Ledger file is corrupt: %s: %s."
                    % (rel, _reason(error))
                )
                continue
            reasons = validate_record(data, name, filename_month)
            if not misplaced:
                for reason in reasons:
                    findings.append("Ledger file %s: %s." % (rel, reason))
            hint = _month_hint(data, filename_month)
            if hint:
                if hint in seen_months:
                    findings.append(
                        "Duplicate ledger month %s for customer %s: %s and %s."
                        % (hint, name, seen_months[hint], rel)
                    )
                    duplicated_months.add(hint)
                    records.get(name, {}).pop(hint, None)
                else:
                    seen_months[hint] = rel
            if (
                not misplaced
                and not reasons
                and filename_month not in duplicated_months
            ):
                records.setdefault(name, {})[filename_month] = data
    return records, findings


def customer_start_date(customers_dir, folder):
    """Return the customer's README start date as YYYY-MM-DD, or None."""
    path = os.path.join(customers_dir, folder, "README.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return None
    match = START_DATE_LINE.search(text)
    if not match:
        return None
    try:
        return parse_date(match.group(1))
    except ValueError:
        return None


def customer_start_month(customers_dir, folder):
    """Return the customer's active start month from its README, or None."""
    started = customer_start_date(customers_dir, folder)
    return started[:7] if started else None


def report_months(customers_dir, folder):
    """Return sorted months that have a non-empty monthly report file."""
    reports_dir = os.path.join(customers_dir, folder, "reports")
    try:
        names = sorted(os.listdir(reports_dir))
    except OSError:
        return []
    months = []
    for name in names:
        match = REPORT_MONTH_FILE.match(name)
        if not match:
            continue
        path = os.path.join(reports_dir, name)
        try:
            if not os.path.isfile(path) or os.path.getsize(path) <= 0:
                continue
        except OSError:
            continue
        months.append(match.group(1))
    return sorted(set(months))


def customer_arrears(
    customers_dir, folder, reference_month, records=None, cancels=None
):
    """Return earlier unpaid months and total owed for one customer.

    A month counts when it is earlier than `reference_month`, falls in or after
    the customer's active start month, has a non-empty monthly report, and has
    no ledger record for that customer and month. The reference month itself is
    never counted as late. A customer cancelled for the reference month or an
    earlier stop month has no arrears to collect.
    """
    reference_month = parse_month(reference_month)
    if records is None:
        records, _findings = scan_ledgers(customers_dir)
    if cancels is None:
        cancels, _findings = customer_cancel.scan_cancels(
            customers_dir, records=records
        )
    start_month = customer_start_month(customers_dir, folder)
    stop_month = (cancels.get(folder) or {}).get("month")
    if stop_month and reference_month >= stop_month:
        months = []
    else:
        paid = records.get(folder) or {}
        months = [
            month
            for month in report_months(customers_dir, folder)
            if month < reference_month
            and (start_month is None or month >= start_month)
            and month not in paid
        ]
    total = owner_dues.monthly_amount() * len(months)
    return {
        "folder": folder,
        "month": reference_month,
        "months": months,
        "count": len(months),
        "total": total,
        "total_text": format_amount(total),
        "start_month": start_month,
        "stop_month": stop_month,
    }


def arrears_state(
    customers_dir, reference_month, customers=None, scanned=None, cancels=None
):
    """Return earlier unpaid months and total owed for active customers."""
    reference_month = parse_month(reference_month)
    if customers is None:
        customers = owner_dues.list_customers(customers_dir)
    if scanned is None:
        records, findings = scan_ledgers(customers_dir, customers)
    else:
        records, findings = scanned
    if cancels is None:
        cancels, _cancel_findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=records
        )
    active = customer_cancel.active_customers(cancels, customers, reference_month)
    rows = [
        customer_arrears(
            customers_dir,
            folder,
            reference_month,
            records=records,
            cancels=cancels,
        )
        for folder in active
    ]
    debtors = [row for row in rows if row["months"]]
    total = sum((row["total"] for row in rows), owner_dues.monthly_amount() * 0)
    return {
        "month": reference_month,
        "customers": rows,
        "debtors": debtors,
        "total": total,
        "total_text": format_amount(total),
        "total_months": sum(row["count"] for row in rows),
        "records": records,
        "findings": findings,
    }


def month_state(customers_dir, month, customers, scanned=None, cancels=None):
    """Return paid and unpaid facts for one month from the ledger."""
    month = parse_month(month)
    if scanned is None:
        records, findings = scan_ledgers(customers_dir, customers)
    else:
        records, findings = scanned
    if cancels is None:
        cancels, _cancel_findings = customer_cancel.scan_cancels(
            customers_dir, customers, records=records
        )
    active = customer_cancel.active_customers(cancels, customers, month)
    price = owner_dues.monthly_amount()
    rows = []
    paid = []
    unpaid = []
    for folder in active:
        record = records.get(folder, {}).get(month)
        if record is not None:
            paid.append(folder)
            rows.append({"folder": folder, "paid": True, "record": record})
        else:
            unpaid.append(folder)
            rows.append({"folder": folder, "paid": False, "record": None})
    collected = price * len(paid)
    still_due = price * len(unpaid)
    return {
        "month": month,
        "customers": rows,
        "paid": paid,
        "unpaid": unpaid,
        "collected": collected,
        "still_due": still_due,
        "collected_text": format_amount(collected),
        "still_due_text": format_amount(still_due),
        "records": records,
        "findings": findings,
    }
