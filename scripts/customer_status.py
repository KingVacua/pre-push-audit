#!/usr/bin/env python3
"""Read every customer folder and show who is overdue for a monthly report.

Usage:
    python3 scripts/customer_status.py
    python3 scripts/customer_status.py --strict
    python3 scripts/customer_status.py --customers-dir customers --today 2026-12-16

Each customer folder is `customers/<owner>-<repo>/` with a `README.md`.
The README holds the repository address, start date, price, day 1 findings,
the fixed items, and the date of the last monthly report.

The command prints one line per customer: start date, number of fixes, and
last report date. The made-up `EXAMPLE-` folder is skipped in status output
and counts. A customer with no report, or with a last report more than
32 days old, is marked `OVERDUE`. Without `--strict` the command exits 0 even
when a customer is overdue. With `--strict` it exits 1 when any customer is
overdue. A folder with a missing or invalid field exits 2 and names the folder.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys

CUSTOMERS_DIR = "customers"
OVERDUE_DAYS = 32
EXAMPLE_PREFIX = "EXAMPLE-"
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
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as error:
        return None, [
            {
                "folder": folder,
                "field": "README.md",
                "message": "cannot read README.md: %s" % error,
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
    return (
        {
            "folder": folder,
            "repository": fields["Repository"],
            "start_date": fields["Start date"],
            "price": fields["Price"],
            "day_1_findings": fields["Day 1 findings"],
            "fixes": fixes,
            "last_report": fields["Last monthly report"],
        },
        [],
    )


def load_customers(customers_dir=CUSTOMERS_DIR):
    """Read every customer folder. Return (records, errors)."""
    records = []
    errors = []
    if not os.path.isdir(customers_dir):
        return records, errors
    for name in sorted(os.listdir(customers_dir)):
        if name.startswith("."):
            continue
        folder_path = os.path.join(customers_dir, name)
        if not os.path.isdir(folder_path):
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


def format_line(record, today):
    """One line for one customer, with an OVERDUE flag when needed."""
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
    return line


def main(argv=None, today=None):
    parser = argparse.ArgumentParser(
        description="Show every customer and flag overdue monthly reports."
    )
    parser.add_argument(
        "--customers-dir",
        default=CUSTOMERS_DIR,
        help="customer folder root (default: %s)" % CUSTOMERS_DIR,
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when any customer is overdue",
    )
    parser.add_argument(
        "--today",
        default=None,
        help="date to compare reports with, as YYYY-MM-DD (default: today in UTC)",
    )
    args = parser.parse_args(argv)

    if today is None:
        if args.today is not None:
            try:
                today = dt.date.fromisoformat(args.today)
            except ValueError as error:
                print("customer status: %s" % error, file=sys.stderr)
                return 2
        else:
            today = dt.datetime.now(dt.timezone.utc).date()

    records, errors = load_customers(args.customers_dir)
    records = [record for record in records if not is_example_folder(record["folder"])]
    errors = [error for error in errors if not is_example_folder(error["folder"])]
    for record in records:
        print(format_line(record, today))
    for error in errors:
        print(
            "customer status: %s: %s" % (error["folder"], error["message"]),
            file=sys.stderr,
        )
    if errors:
        return 2
    if not records:
        print("No customer folders.")
        return 0
    overdue = [record for record in records if is_overdue(record, today)]
    if args.strict and overdue:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
