#!/usr/bin/env python3
"""Print one plain line per day from the free run record stream.

Counts allowed runs, refusals by short reason code, and accounts with more
than 3 refusals on that Minneapolis day. The summary reads only the
hash-chained record file and never reads repository code.

Usage:
    python3 scripts/free_run_summary.py [--store PATH]
"""

from __future__ import annotations

import argparse
import sys

import free_owner_run

DEFAULT_STORE = free_owner_run.DEFAULT_STORE_PATH
OVER_REFUSALS = 3


def _day_for(record):
    try:
        return free_owner_run._local_date(free_owner_run._record_time(record))
    except (TypeError, ValueError):
        day = str(record.get("date") or "").strip()
        return day or "unknown"


def _is_refused(record):
    return record.get("refused") is True or str(record.get("result") or "") == "refused"


def format_summary(records):
    """Return one summary line for each day in the records."""
    days = {}
    selected_allowed = {
        id(record) for record in free_owner_run._unique_allowed(records)
    }
    for record in records:
        refused = _is_refused(record)
        if not refused and id(record) not in selected_allowed:
            continue
        day = _day_for(record)
        entry = days.setdefault(
            day,
            {
                "allowed": 0,
                "refused": 0,
                "reasons": {},
                "refusals_by_account": {},
            },
        )
        if refused:
            entry["refused"] += 1
            reason = str(record.get("reason_code") or "unknown")
            entry["reasons"][reason] = entry["reasons"].get(reason, 0) + 1
            account = free_owner_run._record_account(record) or "unknown"
            entry["refusals_by_account"][account] = (
                entry["refusals_by_account"].get(account, 0) + 1
            )
        else:
            entry["allowed"] += 1
    lines = []
    for day in sorted(days):
        entry = days[day]
        reason_text = ", ".join(
            "%s=%d" % (reason, count)
            for reason, count in sorted(entry["reasons"].items())
        )
        if not reason_text:
            reason_text = "none"
        over = sorted(
            (account, count)
            for account, count in entry["refusals_by_account"].items()
            if count > OVER_REFUSALS
        )
        over_text = ", ".join("%s=%d" % (account, count) for account, count in over)
        if not over_text:
            over_text = "none"
        lines.append(
            "%s: allowed=%d; refused_by_reason=%d (%s); accounts_over_%d=%d (%s)"
            % (
                day,
                entry["allowed"],
                entry["refused"],
                reason_text,
                OVER_REFUSALS,
                len(over),
                over_text,
            )
        )
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Summarize the free run record stream by Minneapolis day."
    )
    parser.add_argument(
        "--store",
        default=DEFAULT_STORE,
        help="append-only free run record stream (default: free-runs/audit.jsonl)",
    )
    args = parser.parse_args(argv)
    try:
        records = free_owner_run.verify_free_run_stream(args.store)
    except free_owner_run.FreeRunStoreError as error:
        print("free run summary failed: %s" % error, file=sys.stderr)
        return 2
    lines = format_summary(records)
    if lines:
        for line in lines:
            print(line)
    else:
        print("No free run records.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
