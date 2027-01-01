#!/usr/bin/env python3
"""Record one payment that arrived for a real customer and month.

Usage:
    python3 scripts/record_payment.py --customer acme-widgets --month 2026-12 --amount 19.77 --date 2026-12-05 --note "payment link reference"
    python3 scripts/record_payment.py --customer acme-widgets --month 2026-12 --amount 19.77 --date 20261205 --note "paid by link" --replace --dry-run

The script writes `customers/<owner>-<repo>/payments/<YYYY-MM>.json` with the
shape documented in `scripts/payment_ledger.py`: schema_version, customer,
month, amount as a two-decimal dollar string, date as YYYY-MM-DD, and note as
free text. It refuses an unknown or `EXAMPLE-` customer, a bad month or date,
an amount that is not exactly the monthly price from `MONTHLY_PRICE`, a missing
required field, a month before the customer start month, a date before the
customer start date, a corrupt or invalid cancel record, a month at or after a
cancelled customer stop month, and a duplicate record for the same customer
and month unless `--replace` is given. `--dry-run` validates and prints the
line without writing.

The note is free text only. The ledger has no field for a card number, a bank
number or any other payment credential, and the script sends no mail, opens no
issue, never calls GitHub and never charges money.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal, InvalidOperation

import customer_cancel
import customer_status
import owner_dues
import payment_ledger

DEFAULT_CUSTOMERS_DIR = "customers"
USAGE_ERROR = 2


def _refuse(message):
    print("record payment: refused: %s" % message, file=sys.stderr)
    return USAGE_ERROR


def _missing(field):
    return "--%s" % field


def _check_required(args):
    for field in ("customer", "month", "amount", "date", "note"):
        value = getattr(args, field)
        if value is None or (field != "note" and not str(value).strip()):
            return _missing(field)
    if not str(args.note).strip():
        return _missing("note")
    return None


def _parse_amount(value):
    text = str(value or "").strip()
    if text.startswith("$"):
        text = text[1:]
    if not payment_ledger.AMOUNT_RE.match(text):
        raise ValueError(
            "amount must be a dollar amount with two decimals, like %s"
            % payment_ledger.amount_text()
        )
    try:
        amount = Decimal(text)
    except InvalidOperation as error:
        raise ValueError("amount is not a number: %s" % value) from error
    expected = owner_dues.monthly_amount()
    if amount != expected or text != payment_ledger.amount_text():
        raise ValueError(
            "amount must be exactly %s, the monthly price; got %s"
            % (payment_ledger.amount_text(), text)
        )
    return text


def record_payment(
    customers_dir,
    customer,
    month,
    amount,
    date,
    note,
    replace=False,
    dry_run=False,
):
    """Validate one payment and return (line, document, path, written)."""
    if not os.path.isdir(customers_dir):
        raise ValueError("customer folder does not exist or is not a directory")
    customer = str(customer or "").strip()
    if owner_dues.is_skipped_folder(customers_dir, customer):
        raise ValueError(
            "folder is not a real customer or is demo/own-repo: %s" % customer
        )
    real = owner_dues.list_customers(customers_dir)
    if customer not in real:
        raise ValueError("unknown customer: %s" % customer)
    month = payment_ledger.parse_month(month)
    date = payment_ledger.parse_date(date)
    amount = _parse_amount(amount)
    note = payment_ledger.normalize_note(note)
    if not note:
        raise ValueError("missing required field --note")
    start_date = payment_ledger.customer_start_date(customers_dir, customer)
    if start_date:
        start_month = start_date[:7]
        if month < start_month:
            raise ValueError(
                "month %s is before the customer's start month %s"
                % (month, start_month)
            )
        if date < start_date:
            raise ValueError(
                "date %s is before the customer's start date %s"
                % (date, start_date)
            )
    cancels, cancel_findings = customer_cancel.scan_cancels(
        customers_dir, [customer]
    )
    if cancel_findings:
        raise ValueError("; ".join(cancel_findings))
    stop_month = (cancels.get(customer) or {}).get("month")
    if stop_month and month >= stop_month:
        raise ValueError(
            "customer %s is cancelled from %s; cannot record a payment for %s"
            % (customer, stop_month, month)
        )
    path = payment_ledger.ledger_path(customers_dir, customer, month)
    exists = os.path.exists(path)
    if exists and not replace:
        raise ValueError(
            "duplicate payment record for %s for %s; use --replace to replace it"
            % (customer, month)
        )
    document = payment_ledger.record_document(
        customer, month, amount, date, note
    )
    if dry_run:
        line = "Dry run: would record payment of %s for %s for %s (date %s)." % (
            owner_dues.format_amount(Decimal(amount)),
            customer,
            month,
            date,
        )
        return line, document, path, False
    payments_dir = os.path.dirname(path)
    os.makedirs(payments_dir, exist_ok=True)
    temp = os.path.join(payments_dir, ".%s.json.tmp" % month)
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
    verb = "Replaced" if exists else "Recorded"
    line = "%s payment of %s for %s for %s (date %s)." % (
        verb,
        owner_dues.format_amount(Decimal(amount)),
        customer,
        month,
        date,
    )
    return line, document, path, True


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Record one payment that arrived for a real customer and month."
    )
    parser.add_argument(
        "--customers-dir",
        default=DEFAULT_CUSTOMERS_DIR,
        help="customer folder root (default: customers)",
    )
    parser.add_argument("--customer", default=None, help="customer folder name")
    parser.add_argument("--month", default=None, help="month as YYYY-MM")
    parser.add_argument("--amount", default=None, help="amount paid in dollars, two decimals")
    parser.add_argument("--date", default=None, help="date paid as YYYY-MM-DD")
    parser.add_argument("--note", default=None, help="short free-text note or reference")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="replace an existing record for the same customer and month",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print the result without writing the ledger file",
    )
    args = parser.parse_args(argv)

    missing = _check_required(args)
    if missing:
        return _refuse("missing required field %s" % missing)
    try:
        line, _document, _path, _written = record_payment(
            args.customers_dir,
            args.customer,
            args.month,
            args.amount,
            args.date,
            args.note,
            replace=args.replace,
            dry_run=args.dry_run,
        )
    except ValueError as error:
        return _refuse(str(error))
    except OSError as error:
        print(
            "record payment: cannot write ledger: %s"
            % payment_ledger._reason(error),
            file=sys.stderr,
        )
        return 1
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
