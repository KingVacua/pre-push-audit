#!/usr/bin/env python3
"""Record or remove a service cancellation for a real customer.

Usage:
    python3 scripts/cancel_customer.py --customer acme-widgets --month 2026-12 --date 2026-12-05 --note "customer asked to stop"
    python3 scripts/cancel_customer.py --customer acme-widgets --undo
    python3 scripts/cancel_customer.py --customer acme-widgets --month 2026-12 --date 20261205 --note "asked to stop" --dry-run

The script writes `customers/<owner>-<repo>/cancel.json` with shape:
schema_version 1, customer, month as YYYY-MM (the stop month), date as
YYYY-MM-DD, and note as free text. It refuses an unknown or `EXAMPLE-`
customer, a bad month or date, a missing required field, a date before the
customer start date, a stop month before the customer's first recorded month,
and an existing cancellation unless `--undo` is given. `--undo` removes only the cancellation file and says so.

The script never deletes the customer folder, its reports, payments or
issues. It sends no mail, opens no issue, calls no GitHub API and stores no
card or bank data. `--dry-run` validates and prints the result without writing.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True

import customer_cancel
import customer_status
import owner_dues
import rehearsal_safety

DEFAULT_CUSTOMERS_DIR = "customers"
USAGE_ERROR = 1


def _refuse(message):
    return rehearsal_safety.refuse(message)


def _missing(field):
    return "--%s" % field


def _existing_month(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        value = data.get("month")
        if isinstance(value, str) and customer_cancel.MONTH_RE.match(value):
            return value
    return None


def cancel_customer(
    customers_dir,
    customer,
    month=None,
    date=None,
    note=None,
    dry_run=False,
    undo=False,
):
    """Validate one cancellation and return (line, document, path, written)."""
    if not os.path.isdir(customers_dir):
        raise ValueError("customer folder does not exist or is not a directory")
    customer = str(customer or "").strip()
    if not customer:
        raise ValueError("missing required field --customer")
    name_problem = customer_status.customer_name_problem(customer)
    if name_problem:
        raise ValueError("invalid customer folder name: %s" % name_problem)
    if owner_dues.is_skipped_folder(customers_dir, customer):
        raise ValueError(
            "folder is not a real customer or is demo/own-repo: %s" % customer
        )
    if os.path.islink(os.path.join(customers_dir, customer)):
        raise ValueError("customer folder is a symlink: %s" % customer)
    real = owner_dues.list_customers(customers_dir)
    if customer not in real:
        raise ValueError("unknown customer: %s" % customer)
    path = customer_cancel.cancel_path(customers_dir, customer)

    if undo:
        if not os.path.exists(path):
            raise ValueError("no cancellation record for %s" % customer)
        if not os.path.isfile(path):
            raise ValueError(
                "cancel path is not a file: customers/%s/%s"
                % (customer, customer_cancel.CANCEL_FILE)
            )
        month_text = _existing_month(path)
        if dry_run:
            if month_text:
                line = "Dry run: would remove the cancellation for %s (stop month %s)." % (
                    customer,
                    month_text,
                )
            else:
                line = "Dry run: would remove the cancellation for %s." % customer
            return line, None, path, False
        try:
            os.remove(path)
        except OSError as error:
            raise OSError("cannot remove cancellation: %s" % error) from error
        if month_text:
            line = "Removed cancellation for %s (stop month %s)." % (
                customer,
                month_text,
            )
        else:
            line = "Removed cancellation for %s." % customer
        return line, None, path, True

    for field, value in (("month", month), ("date", date), ("note", note)):
        if value is None or not str(value).strip():
            raise ValueError("missing required field %s" % _missing(field))
    month = customer_cancel.parse_month(month)
    date = customer_cancel.parse_date(date)
    note = customer_cancel.normalize_note(note)
    if not note:
        raise ValueError("missing required field %s" % _missing("note"))
    if len(note) > customer_cancel.MAX_NOTE_LENGTH:
        raise ValueError(
            "note is too long; the limit is %d characters"
            % customer_cancel.MAX_NOTE_LENGTH
        )
    start_date = customer_cancel.customer_start_date(customers_dir, customer)
    if start_date and date < start_date:
        raise ValueError(
            "date %s is before the customer's start date %s"
            % (date, start_date)
        )
    first = customer_cancel.first_recorded_month(customers_dir, customer)
    if first and month < first:
        raise ValueError(
            "month %s is before the customer's first recorded month %s"
            % (month, first)
        )
    payment_months = customer_cancel._payment_months(customers_dir, customer)
    if payment_months and month < payment_months[0]:
        raise ValueError(
            "month %s is before the customer's first payment month %s"
            % (month, payment_months[0])
        )
    if os.path.exists(path):
        month_text = _existing_month(path)
        if month_text:
            raise ValueError(
                "customer %s is already cancelled for %s; use --undo to remove it first"
                % (customer, month_text)
            )
        raise ValueError(
            "a cancellation record already exists for %s; use --undo to remove it first"
            % customer
        )
    document = customer_cancel.record_document(customer, month, date, note)
    if dry_run:
        line = "Dry run: would cancel service for %s from %s (date %s)." % (
            customer,
            month,
            date,
        )
        return line, document, path, False
    temp = os.path.join(os.path.dirname(path), ".cancel.json.tmp")
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2)
            handle.write("\n")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            try:
                os.remove(temp)
            except OSError:
                pass
    line = "Cancelled service for %s from %s." % (customer, month)
    return line, document, path, True


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(customer_cancel._one_line(message))


def main(argv=None):
    parser = _ArgumentParser(
        description="Record or remove a service cancellation for a real customer."
    )
    parser.add_argument(
        "--customers-dir",
        default=DEFAULT_CUSTOMERS_DIR,
        help="customer folder root (default: customers)",
    )
    parser.add_argument("--customer", default=None, help="customer folder name")
    parser.add_argument("--month", default=None, help="stop month as YYYY-MM")
    parser.add_argument("--date", default=None, help="date as YYYY-MM-DD")
    parser.add_argument("--note", default=None, help="short plain note")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print the result without writing or removing the file",
    )
    parser.add_argument(
        "--undo",
        action="store_true",
        help="remove the cancellation record for the customer",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError as error:
        return _refuse(str(error))

    required = ("customer",) if args.undo else ("customer", "month", "date", "note")
    for field in required:
        value = getattr(args, field)
        if value is None or not str(value).strip():
            return _refuse("missing required field %s" % _missing(field))
    try:
        line, _document, _path, _written = cancel_customer(
            args.customers_dir,
            args.customer,
            month=args.month,
            date=args.date,
            note=args.note,
            dry_run=args.dry_run,
            undo=args.undo,
        )
    except ValueError as error:
        return _refuse(str(error))
    except OSError as error:
        return rehearsal_safety.refuse(
            "cannot change cancellation: %s" % customer_cancel._reason(error)
        )
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
