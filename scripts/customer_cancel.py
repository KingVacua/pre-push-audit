#!/usr/bin/env python3
"""Read and check the small cancellation record under a customer folder.

Each real customer folder may hold one JSON file at
`customers/<owner>-<repo>/cancel.json`. The shape is:

    {
      "schema_version": 1,
      "customer": "<customer-folder>",
      "month": "YYYY-MM",
      "date": "YYYY-MM-DD",
      "note": "plain reason"
    }

`month` is the first month service stops (the stop month). `date` is the day the
cancellation was recorded. `note` is free text that Jermont types. The shape
has no field for a card number, a bank number or any other payment credential.

A cancellation applies to its stop month and later months. It does not remove
the customer folder, reports, payments or issues. `EXAMPLE-` folders and
dotfiles are skipped, like the other money scripts.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re

import customer_status

CANCEL_FILE = "cancel.json"
SCHEMA_VERSION = 1
FIELDS = ("schema_version", "customer", "month", "date", "note")
MONTH_RE = re.compile(r"^(?!0000)\d{4}-(?:0[1-9]|1[0-2])$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
START_DATE_LINE = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?Start date\s*:\s*(\S+)"
)
REPORT_MONTH_FILE = re.compile(
    r"^(?!0000)(\d{4}-(?:0[1-9]|1[0-2]))\.md$"
)
MAX_NOTE_LENGTH = 500
PAYMENTS_DIR = "payments"


def _one_line(value):
    return " ".join(str(value or "").split())


def _short(value, limit=300):
    text = _one_line(value)
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _reason(error):
    return _short(error) or type(error).__name__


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


def cancel_path(customers_dir, folder):
    """Path of the one cancellation file for a customer."""
    return os.path.join(customers_dir, folder, CANCEL_FILE)


def record_document(folder, month, date, note):
    """Build the one documented cancellation JSON object."""
    return {
        "schema_version": SCHEMA_VERSION,
        "customer": folder,
        "month": month,
        "date": date,
        "note": note,
    }


def validate_record(data, folder):
    """Return a list of plain shape reasons for one cancellation object."""
    if not isinstance(data, dict):
        return ["cancel file must be a JSON object"]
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


def _report_months(customers_dir, folder):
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


def _payment_months(customers_dir, folder, records=None):
    if records is not None:
        return sorted((records.get(folder) or {}).keys())
    payments_dir = os.path.join(customers_dir, folder, PAYMENTS_DIR)
    if os.path.islink(payments_dir):
        return []
    try:
        names = sorted(os.listdir(payments_dir))
    except OSError:
        return []
    months = []
    for name in names:
        if name.startswith(".") or not name.endswith(".json"):
            continue
        month = name[:-5]
        if MONTH_RE.match(month):
            months.append(month)
    return sorted(set(months))


def customer_start_date(customers_dir, folder):
    """Return the customer's README start date as YYYY-MM-DD, or None."""
    readme_path = os.path.join(customers_dir, folder, "README.md")
    try:
        with open(readme_path, encoding="utf-8") as handle:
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


def first_recorded_month(customers_dir, folder, records=None):
    """Return the earliest month recorded for a real customer, or None.

    The first recorded month is the earliest of the README `Start date`
    month, a non-empty monthly report month, and a payment ledger month.
    """
    candidates = []
    readme_path = os.path.join(customers_dir, folder, "README.md")
    try:
        with open(readme_path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        text = ""
    match = START_DATE_LINE.search(text)
    if match:
        try:
            candidates.append(parse_date(match.group(1))[:7])
        except ValueError:
            pass
    candidates.extend(_report_months(customers_dir, folder))
    candidates.extend(_payment_months(customers_dir, folder, records=records))
    if not candidates:
        return None
    return min(candidates)


def _real_customers(customers_dir):
    if not os.path.isdir(customers_dir):
        return []
    names = []
    for name in sorted(os.listdir(customers_dir)):
        if name.startswith("."):
            continue
        path = os.path.join(customers_dir, name)
        if os.path.islink(path) or customer_status.customer_name_problem(name):
            continue
        if not os.path.isdir(path):
            continue
        if customer_status.is_example_folder(name):
            continue
        names.append(name)
    return names


def _other_cancel_files(top, folder, expected=None):
    """Yield relative cancel.json paths under one folder, except expected."""
    found = []
    for base, dirs, files in os.walk(top):
        dirs[:] = sorted(name for name in dirs if not name.startswith("."))
        for name in sorted(files):
            if name != CANCEL_FILE:
                continue
            full = os.path.join(base, name)
            rel = os.path.relpath(full, top).replace(os.sep, "/")
            if expected is not None and rel == expected:
                continue
            found.append(rel)
    return found


def scan_cancels(customers_dir, customers=None, records=None):
    """Read every cancellation file and return (cancels, findings).

    `cancels` maps a real customer folder to its valid cancellation record.
    `findings` holds one plain line for each corrupt, misplaced, unknown or
    invalid cancellation file, including a stop month before the customer's
    first recorded month.
    """
    if customers is None:
        customers = _real_customers(customers_dir)
    real = set(customers)
    cancels = {}
    findings = []
    if not os.path.isdir(customers_dir):
        return cancels, findings
    try:
        names = sorted(os.listdir(customers_dir))
    except OSError as error:
        return cancels, ["Cannot read customer folder: %s." % _reason(error)]

    for name in names:
        if name.startswith("."):
            continue
        top = os.path.join(customers_dir, name)
        if name == CANCEL_FILE:
            findings.append("Cancel file is misplaced: customers/%s." % name)
            continue
        if os.path.islink(top) or customer_status.customer_name_problem(name):
            continue
        if not os.path.isdir(top):
            continue
        if customer_status.is_example_folder(name):
            for rel in _other_cancel_files(top, name):
                if rel == CANCEL_FILE:
                    findings.append(
                        "Cancel file is in an EXAMPLE- folder: customers/%s/%s."
                        % (name, rel)
                    )
                else:
                    findings.append(
                        "Cancel file is misplaced: customers/%s/%s." % (name, rel)
                    )
            continue
        real_folder = name in real and any(
            os.path.exists(os.path.join(top, item))
            for item in ("README.md", "reports", PAYMENTS_DIR)
        )
        if not real_folder:
            if os.path.exists(os.path.join(top, CANCEL_FILE)):
                findings.append(
                    "Cancel file belongs to unknown customer: customers/%s/%s."
                    % (name, CANCEL_FILE)
                )
            for rel in _other_cancel_files(top, name):
                if rel != CANCEL_FILE:
                    findings.append(
                        "Cancel file is misplaced: customers/%s/%s." % (name, rel)
                    )
            continue

        for rel in _other_cancel_files(top, name, expected=CANCEL_FILE):
            findings.append(
                "Cancel file is misplaced: customers/%s/%s." % (name, rel)
            )
        path = os.path.join(top, CANCEL_FILE)
        rel = "customers/%s/%s" % (name, CANCEL_FILE)
        if not os.path.exists(path):
            continue
        if not os.path.isfile(path):
            findings.append("Cancel path is not a file: %s." % rel)
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except OSError as error:
            findings.append(
                "Cancel file cannot be read: %s: %s." % (rel, _reason(error))
            )
            continue
        except ValueError as error:
            findings.append("Cancel file is corrupt: %s: %s." % (rel, _reason(error)))
            continue
        reasons = validate_record(data, name)
        if reasons:
            for reason in reasons:
                findings.append("Cancel file %s: %s." % (rel, reason))
            continue
        first = first_recorded_month(customers_dir, name, records=records)
        if first and data["month"] < first:
            findings.append(
                "Cancel file %s: stop month %s is before the first recorded month %s."
                % (rel, data["month"], first)
            )
            continue
        cancels[name] = data
    return cancels, findings


def is_cancelled(cancels, folder, month):
    """True when the customer is cancelled for the given month or earlier stop."""
    cancel = (cancels or {}).get(folder)
    if not cancel:
        return False
    return str(month) >= str(cancel.get("month") or "")


def active_customers(cancels, customers, month):
    """Return the customer folders still active for a month."""
    return [
        folder
        for folder in customers
        if not is_cancelled(cancels, folder, month)
    ]
