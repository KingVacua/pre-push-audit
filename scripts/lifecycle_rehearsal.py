#!/usr/bin/env python3
"""Walk one fake customer through the whole self-run money lifecycle.

Usage:
    python3 scripts/lifecycle_rehearsal.py --month 2026-12
    python3 scripts/lifecycle_rehearsal.py --month 2026-12 --keep

The rehearsal runs offline in one temporary folder with fake GitHub clients.
It reads the pinned site fixture, builds the exact service-request payload
shape, and runs the real scripts in order: add_customer_from_request,
first_report, new_customer_issue, the repeat request, customers_watch,
owner_dues, money_summary, record_payment, the month rollover and
cancel_customer. It checks the customer folder, state, first report, one
new-customer issue, the no-op repeat, the monthly report and mail body, the
dues and summary facts, the payment ledger and its duplicate refusal, the next
month due again with earlier months kept, and the cancellation stop.

Each stage prints one plain line with pass or the exact gap. It sends no mail,
opens no real issue, takes no payment, calls no GitHub API and writes nothing
outside the temporary folder.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True

import add_customer_from_request
import cancel_customer
import check_money_cycle
import check_site_payload
import customer_cancel
import customer_rehearsal
import customer_status
import customers_watch
import first_report
import intake_rehearsal
import money_summary
import new_customer_issue
import owner_dues
import payment_ledger
import record_payment
import rehearsal_safety

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SITE_FILE = os.path.join(
    ROOT, "tests", "fixtures", "site_payload", "app_intake.py"
)
CONTRACT_NAME = "service-request"
REPO = "KingVacua/pre-push-audit"
OWNER = "KingVacua"
CUSTOMER = customer_rehearsal.CUSTOMER
CUSTOMER_FOLDER = customer_rehearsal.CUSTOMER_FOLDER
TEMP_PREFIX = "lifecycle-rehearsal-"
NOTE = "lifecycle rehearsal payment ref"
CANCEL_NOTE = "lifecycle rehearsal cancel"


class RehearsalError(Exception):
    """A rehearsal stage failed."""

    def __init__(self, step, message):
        self.step = step
        self.message = message
        super().__init__("%s: %s" % (step, message))


def _one_line(value):
    return " ".join(str(value or "").split())


def _reason(error):
    return rehearsal_safety.error_text(error)


def _call_main(function, args, **kwargs):
    """Run one real script entry point with a timeout and capture output."""
    out = io.StringIO()
    err = io.StringIO()
    saved_output = os.environ.pop("GITHUB_OUTPUT", None)
    label = "%s.%s" % (
        getattr(function, "__module__", "step"),
        getattr(function, "__name__", "main"),
    )

    def run():
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return function(list(args), **kwargs)
        finally:
            if saved_output is not None:
                os.environ["GITHUB_OUTPUT"] = saved_output

    code = rehearsal_safety.call_with_timeout(
        run, rehearsal_safety.current_step_timeout(), label
    )
    if code == 0:
        rehearsal_safety.validate_current_store()
    return code, out.getvalue().strip(), err.getvalue().strip()


def _sub(substep, function):
    """Run one substep and name it when it breaks."""
    try:
        return function()
    except Exception as error:  # noqa: BLE001 - every break becomes a gap line
        raise AssertionError("%s: %s" % (substep, _reason(error))) from error


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _load_json(path, label):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise AssertionError(
            "%s cannot be read: %s" % (label, _reason(error))
        ) from error
    return data


def _require(code, out, err, label):
    if code != 0:
        raise AssertionError(
            "%s exit code %s: %s"
            % (label, code, err or out or "no output")
        )


def _snapshot_tree(root):
    found = {}
    if not os.path.isdir(root):
        return found
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            found[rel] = _read_bytes(path)
    return found


def _current_month(now=None):
    return rehearsal_safety.month_from_moment(now)


def next_month(month):
    """Return the calendar month after a checked YYYY-MM month."""
    month = check_money_cycle.parse_month(month)
    year = int(month[:4])
    number = int(month[5:7])
    if number == 12:
        return "%04d-01" % (year + 1)
    return "%04d-%02d" % (year, number + 1)


def default_month(now=None):
    """Return the next calendar month in UTC when --month is absent."""
    return next_month(_current_month(now))


def _listed_once(body, folder, section_title, marker):
    """True when one customer appears once inside one Markdown section."""
    in_section = False
    count = 0
    for line in str(body or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_section = stripped == section_title
            continue
        if in_section and marker in line:
            count += 1
    if count != 1:
        raise AssertionError(
            "customer %s is listed %d times in %s, expected once"
            % (folder, count, section_title)
        )


def _status_json(customers_dir, month):
    code, out, err = _call_main(
        customer_status.main,
        ["--customers-dir", customers_dir, "--month", month, "--json"],
    )
    _require(code, out, err, "customer_status")
    data = _load_json_text(out, "customer_status JSON")
    rows = data.get("customers")
    if not isinstance(rows, list) or len(rows) != 1:
        raise AssertionError(
            "customer_status returned %r customers, expected one"
            % (len(rows) if isinstance(rows, list) else rows)
        )
    row = rows[0]
    if row.get("folder") != CUSTOMER_FOLDER:
        raise AssertionError(
            "customer_status folder is %r, expected %r"
            % (row.get("folder"), CUSTOMER_FOLDER)
        )
    return data, row


def _load_json_text(text, label):
    try:
        return json.loads(text)
    except ValueError as error:
        raise AssertionError("%s is not valid JSON: %s" % (label, error)) from error


def _new_issues(client, before_numbers):
    return [
        issue
        for issue in client.issues
        if isinstance(issue, dict) and issue.get("number") not in before_numbers
    ]


def _issue_numbers(client):
    return {
        issue.get("number")
        for issue in client.issues
        if isinstance(issue, dict)
    }


def _issue_bodies(client, marker):
    for issue in client.issues:
        if not isinstance(issue, dict):
            continue
        body = str(issue.get("body") or "")
        if owner_dues.body_has_marker(body, marker):
            return body
    raise AssertionError("issue with marker %s is missing" % marker)


def _monthly_paths(folder, month):
    reports = os.path.join(folder, "reports")
    return (
        os.path.join(reports, month + ".md"),
        os.path.join(reports, month + ".json"),
        os.path.join(reports, month + "-mail.txt"),
    )


def _fake_repo_client():
    return customer_rehearsal.FakeRepoClient(
        {
            CUSTOMER: {
                "workflows": {
                    ".github/workflows/ci.yml": customer_rehearsal.CLEAN_WORKFLOW
                },
                "tests": ["tests/test_app.py"],
            }
        }
    )


def rehearse(
    month=None,
    keep=False,
    site_file=None,
    now=None,
    temp_dir=None,
    step_timeout=rehearsal_safety.DEFAULT_STEP_TIMEOUT,
):
    """Run the lifecycle rehearsal and return its outcome."""
    chosen = (
        default_month(now)
        if month is None
        else check_money_cycle.parse_month(month)
    )
    following = next_month(chosen)
    cancelled_month = next_month(following)
    chosen_date = chosen + "-01"
    following_date = following + "-01"
    cancelled_date = cancelled_month + "-01"
    payment_date = chosen + "-05"
    cancel_date = cancelled_month + "-05"
    site_file = rehearsal_safety.validate_input_file(
        site_file or DEFAULT_SITE_FILE, "site source"
    )
    rehearsal_safety.validate_step_timeout(step_timeout)

    temp_dir = rehearsal_safety.make_temp_dir(TEMP_PREFIX, ROOT, temp_dir)
    timeout_token = rehearsal_safety.push_step_timeout(step_timeout)
    store_token = rehearsal_safety.push_store_dir(
        os.path.join(temp_dir, "customers")
    )
    lines = []
    issue_client = customer_rehearsal.FakeIssueClient()
    repo_client = _fake_repo_client()
    passed = True
    failed_step = None
    message = (
        "lifecycle rehearsal passed for %s: %s, %s, %s"
        % (CUSTOMER, chosen, following, cancelled_month)
    )
    try:
        customers_dir = os.path.join(temp_dir, "customers")
        request_path = os.path.join(temp_dir, "request.json")
        folder = os.path.join(customers_dir, CUSTOMER_FOLDER)
        report_path = os.path.join(folder, first_report.REPORT_FILE)

        step = "site_payload"
        try:
            def stage_payload():
                contract = intake_rehearsal._contract(CONTRACT_NAME)
                site_keys = intake_rehearsal.load_site_keys(contract, site_file)
                intake_fields = intake_rehearsal.load_intake_fields(contract)
                missing, extra = check_site_payload.compare_keys(
                    site_keys, intake_fields
                )
                if missing or extra:
                    parts = []
                    for key in missing:
                        parts.append("missing key: %s" % key)
                    for key in extra:
                        parts.append("extra key: %s" % key)
                    raise AssertionError(
                        "site payload does not match customer intake: %s"
                        % "; ".join(parts)
                    )
                sample = intake_rehearsal.build_sample_payload(site_keys)
                if list(sample) != list(site_keys):
                    raise AssertionError(
                        "sample payload keys do not match the site shape"
                    )
                return contract, site_keys, sample

            contract, site_keys, sample = stage_payload()
            if sample.get("repository") != CUSTOMER:
                raise AssertionError(
                    "sample payload repository is %r, expected %r"
                    % (sample.get("repository"), CUSTOMER)
                )
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "site_payload: pass - read pinned %s %s at %s with keys %s"
            % (
                contract["site_repo"],
                contract["site_path"],
                contract["site_ref"],
                ", ".join(site_keys),
            )
        )

        step = "intake"
        try:
            def stage_add():
                expected_request = intake_rehearsal.write_request_file(
                    sample, request_path
                )
                code, out, err = _call_main(
                    add_customer_from_request.main,
                    [
                        "--request",
                        request_path,
                        "--customers-dir",
                        customers_dir,
                        "--date",
                        chosen_date,
                        "--refuse-existing",
                    ],
                )
                _require(code, out, err, "add_customer_from_request")
                if (
                    "State: %s" % add_customer_from_request.WAITING
                ) not in out:
                    raise AssertionError(
                        "output did not say the customer waits for a first report: %s"
                        % out
                    )
                intake_rehearsal._validate_added_customer(
                    customers_dir,
                    CUSTOMER,
                    chosen_date,
                    request_path,
                    expected_request,
                )
                return expected_request

            _sub("add_customer_from_request", stage_add)

            def stage_first_report():
                code, out, err = _call_main(
                    first_report.main,
                    [
                        "--repository",
                        CUSTOMER,
                        "--customers-dir",
                        customers_dir,
                        "--date",
                        chosen_date,
                    ],
                    client=repo_client,
                )
                _require(code, out, err, "first_report")
                if "State: %s" % add_customer_from_request.READY not in out:
                    raise AssertionError(
                        "first report output did not say ready to send: %s"
                        % out
                    )
                intake_rehearsal._validate_first_report(
                    customers_dir, CUSTOMER, chosen_date
                )

            _sub("first_report", stage_first_report)

            def stage_issue():
                code, out, err = _call_main(
                    new_customer_issue.main,
                    [
                        "--request",
                        request_path,
                        "--repository",
                        CUSTOMER,
                        "--folder",
                        CUSTOMER_FOLDER,
                        "--report-path",
                        report_path,
                        "--repo",
                        REPO,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "new_customer_issue")
                issue = intake_rehearsal._validate_issue(
                    issue_client, CUSTOMER, CUSTOMER_FOLDER
                )
                if not intake_rehearsal._is_plain_line(out):
                    raise AssertionError(
                        "new-customer issue summary is not one plain line: %r"
                        % out
                    )
                return issue, out

            issue, issue_line = _sub("new_customer_issue", stage_issue)
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "intake: pass - add_customer_from_request, first_report and "
            "new_customer_issue wrote folder %s, state %s, FIRST-REPORT.md and "
            "issue #%s with plain line %s"
            % (
                CUSTOMER_FOLDER,
                add_customer_from_request.READY,
                issue.get("number"),
                issue_line,
            )
        )

        step = "repeat"
        try:
            customers_before = _snapshot_tree(customers_dir)
            code, out, err = _call_main(
                add_customer_from_request.main,
                [
                    "--request",
                    request_path,
                    "--customers-dir",
                    customers_dir,
                    "--date",
                    chosen_date,
                    "--refuse-existing",
                ],
            )
            already_line = intake_rehearsal._already_onboarded_line(
                code, out, err
            )
            if _snapshot_tree(customers_dir) != customers_before:
                raise AssertionError("repeat request changed the customer folder")
            folders = [
                name
                for name in sorted(os.listdir(customers_dir))
                if os.path.isdir(os.path.join(customers_dir, name))
            ]
            if folders != [CUSTOMER_FOLDER]:
                raise AssertionError(
                    "customer folders are %r, expected %r"
                    % (folders, [CUSTOMER_FOLDER])
                )
            if len(issue_client.issues) != 1:
                raise AssertionError(
                    "repeat request left %d issues, expected one"
                    % len(issue_client.issues)
                )
            index = _load_json(
                os.path.join(
                    customers_dir, add_customer_from_request.INDEX_FILE
                ),
                "customer index",
            )
            entries = index.get("customers")
            if not isinstance(entries, list) or len(entries) != 1:
                raise AssertionError("repeat request duplicated the index entry")
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append("repeat: pass - %s" % already_line)

        chosen_md, chosen_json, chosen_mail = _monthly_paths(folder, chosen)
        step = "monthly_watch"
        try:
            code, out, err = _call_main(
                customers_watch.main,
                ["--customers-dir", customers_dir, "--date", chosen_date],
                client=repo_client,
            )
            _require(code, out, err, "customers_watch")
            customer_rehearsal._validate_monthly_output(
                chosen_md,
                chosen_json,
                CUSTOMER,
                chosen,
                chosen_date,
                previous_month=None,
            )
            customer_rehearsal._validate_mail(
                chosen_mail,
                CUSTOMER,
                chosen,
                customers_watch.MONTHLY_PRICE,
                "customers/%s/reports/%s.md" % (CUSTOMER_FOLDER, chosen),
            )
            if not out:
                raise AssertionError("customers_watch printed no plain summary line")
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "monthly_watch: pass - wrote report, JSON and mail body for %s for %s"
            % (CUSTOMER, chosen)
        )

        step = "dues_and_summary"
        try:
            def stage_dues():
                before = _issue_numbers(issue_client)
                code, out, err = _call_main(
                    owner_dues.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--owner",
                        OWNER,
                        "--date",
                        chosen_date,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "owner_dues")
                dues_issue = customer_rehearsal._validate_owner_dues_issue(
                    chosen,
                    _new_issues(issue_client, before),
                    CUSTOMER_FOLDER,
                )
                body = str(dues_issue.get("body") or "")
                if "Customers: 1." not in body:
                    raise AssertionError(
                        "owner_dues did not list one customer for %s" % chosen
                    )
                _listed_once(body, CUSTOMER_FOLDER, "## Customers", "customers/%s/" % CUSTOMER_FOLDER)
                if (
                    "Amount due: %s per customer."
                    % customers_watch.MONTHLY_PRICE
                ) not in body:
                    raise AssertionError(
                        "owner_dues amount does not use MONTHLY_PRICE"
                    )
                return dues_issue

            dues_issue = _sub("owner_dues", stage_dues)

            def stage_summary():
                before = _issue_numbers(issue_client)
                code, out, err = _call_main(
                    money_summary.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        chosen,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "money_summary")
                if "Opened issue" not in out:
                    raise AssertionError(
                        "money_summary did not open the first issue: %s" % out
                    )
                summary_issue = customer_rehearsal._validate_money_summary_issue(
                    chosen,
                    _new_issues(issue_client, before),
                    CUSTOMER_FOLDER,
                    paid=False,
                )
                body = str(summary_issue.get("body") or "")
                if "Customers: 1." not in body:
                    raise AssertionError(
                        "money_summary did not list one customer for %s" % chosen
                    )
                _listed_once(body, CUSTOMER_FOLDER, "## Customers", "`%s`" % CUSTOMER_FOLDER)
                return summary_issue

            summary_issue = _sub("money_summary", stage_summary)

            def stage_status_before_payment():
                data, row = _status_json(customers_dir, chosen)
                if row.get("standing") != "due this month":
                    raise AssertionError(
                        "standing before payment is %r, expected due this month"
                        % row.get("standing")
                    )
                expected_amount = owner_dues.format_amount(
                    owner_dues.monthly_amount()
                )
                if row.get("month_now_due") != chosen:
                    raise AssertionError(
                        "month now due is %r, expected %r"
                        % (row.get("month_now_due"), chosen)
                    )
                if row.get("amount_due") != expected_amount:
                    raise AssertionError(
                        "amount due is %r, expected %r"
                        % (row.get("amount_due"), expected_amount)
                    )
                if row.get("last_month_paid") is not None:
                    raise AssertionError(
                        "customer is already marked paid before payment"
                    )
                return data, row

            _sub("customer_status_before", stage_status_before_payment)
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "dues_and_summary: pass - owner_dues and money_summary list %s once "
            "at %s for %s and customer_status says due before payment"
            % (CUSTOMER, customers_watch.MONTHLY_PRICE, chosen)
        )

        step = "payment"
        ledger_path = payment_ledger.ledger_path(
            customers_dir, CUSTOMER_FOLDER, chosen
        )
        try:
            def stage_record_payment():
                code, out, err = _call_main(
                    record_payment.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--customer",
                        CUSTOMER_FOLDER,
                        "--month",
                        chosen,
                        "--amount",
                        payment_ledger.amount_text(),
                        "--date",
                        payment_date,
                        "--note",
                        NOTE,
                    ],
                )
                _require(code, out, err, "record_payment")
                if "Recorded payment" not in out:
                    raise AssertionError(
                        "record_payment did not say it recorded the payment: %s"
                        % out
                    )
                if not os.path.isfile(ledger_path):
                    raise AssertionError(
                        "payment ledger file was not written: %s" % ledger_path
                    )
                document = _load_json(ledger_path, "payment ledger")
                expected = payment_ledger.record_document(
                    CUSTOMER_FOLDER,
                    chosen,
                    payment_ledger.amount_text(),
                    payment_date,
                    NOTE,
                )
                if document != expected:
                    raise AssertionError(
                        "payment ledger is %r, expected %r"
                        % (document, expected)
                    )
                return out

            _sub("record_payment", stage_record_payment)

            def stage_summary_paid():
                before = _issue_numbers(issue_client)
                code, out, err = _call_main(
                    money_summary.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        chosen,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "money_summary")
                if "Updated issue" not in out:
                    raise AssertionError(
                        "money_summary did not update for the paid month: %s"
                        % out
                    )
                if _new_issues(issue_client, before):
                    raise AssertionError(
                        "paid month opened a second summary issue"
                    )
                updated = check_money_cycle.find_marker_issue(
                    issue_client.issues, money_summary.issue_marker(chosen)
                )
                if updated is None:
                    raise AssertionError("paid money summary issue is missing")
                customer_rehearsal._validate_money_summary_issue(
                    chosen,
                    [updated],
                    CUSTOMER_FOLDER,
                    paid=True,
                )
                data, row = _status_json(customers_dir, chosen)
                if row.get("standing") != "paid up":
                    raise AssertionError(
                        "standing after payment is %r, expected paid up"
                        % row.get("standing")
                    )
                if row.get("last_month_paid") != chosen:
                    raise AssertionError(
                        "last month paid is %r, expected %r"
                        % (row.get("last_month_paid"), chosen)
                    )
                totals = data.get("totals") or {}
                body = str(updated.get("body") or "")
                collected = totals.get("collected_current_month")
                still_due = totals.get("due_current_month")
                if collected != owner_dues.format_amount(
                    owner_dues.monthly_amount()
                ):
                    raise AssertionError(
                        "customer_status collected total is %r" % collected
                    )
                if still_due != "$0.00":
                    raise AssertionError(
                        "customer_status due total is %r, expected $0.00"
                        % still_due
                    )
                if (
                    "Total collected for %s: %s." % (chosen, collected)
                ) not in body:
                    raise AssertionError(
                        "money_summary collected total does not match customer_status"
                    )
                if (
                    "Total still due for %s: %s." % (chosen, still_due)
                ) not in body:
                    raise AssertionError(
                        "money_summary still due total does not match customer_status"
                    )
                return updated

            _sub("money_summary_paid", stage_summary_paid)

            def stage_duplicate_refusal():
                before = _read_bytes(ledger_path)
                code, out, err = _call_main(
                    record_payment.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--customer",
                        CUSTOMER_FOLDER,
                        "--month",
                        chosen,
                        "--amount",
                        payment_ledger.amount_text(),
                        "--date",
                        payment_date,
                        "--note",
                        NOTE,
                    ],
                )
                if code == 0:
                    raise AssertionError(
                        "a second payment record for %s was accepted" % chosen
                    )
                if code != 2:
                    raise AssertionError(
                        "second payment exit code is %s, expected 2: %s"
                        % (code, err or out or "no output")
                    )
                if "duplicate payment record" not in err:
                    raise AssertionError(
                        "second payment refusal has no clear duplicate line: %s"
                        % (err or out or "no output")
                    )
                if _read_bytes(ledger_path) != before:
                    raise AssertionError(
                        "second payment refusal changed the ledger file"
                    )

            _sub("duplicate_payment", stage_duplicate_refusal)

            def stage_cycle_paid():
                code, out, err = _call_main(
                    check_money_cycle.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        chosen,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "check_money_cycle")
                if "is complete. No issue opened." not in out:
                    raise AssertionError(
                        "paid month did not pass the money cycle: %s" % out
                    )

            _sub("check_money_cycle", stage_cycle_paid)
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "payment: pass - recorded %s for %s on %s; money_summary and "
            "customer_status say paid with matching totals; duplicate payment "
            "refused"
            % (
                owner_dues.format_amount(owner_dues.monthly_amount()),
                chosen,
                payment_date,
            )
        )

        chosen_artifacts = {
            "report": _read_bytes(chosen_md),
            "json": _read_bytes(chosen_json),
            "mail": _read_bytes(chosen_mail),
            "ledger": _read_bytes(ledger_path),
        }
        chosen_dues_body = _issue_bodies(
            issue_client, owner_dues.MARKER % chosen
        )
        chosen_summary_body = _issue_bodies(
            issue_client, money_summary.issue_marker(chosen)
        )

        following_md, following_json, following_mail = _monthly_paths(
            folder, following
        )
        step = "month_rollover"
        try:
            def stage_watch_next():
                code, out, err = _call_main(
                    customers_watch.main,
                    ["--customers-dir", customers_dir, "--date", following_date],
                    client=repo_client,
                )
                _require(code, out, err, "customers_watch")
                customer_rehearsal._validate_monthly_output(
                    following_md,
                    following_json,
                    CUSTOMER,
                    following,
                    following_date,
                    previous_month=chosen,
                )
                customer_rehearsal._validate_mail(
                    following_mail,
                    CUSTOMER,
                    following,
                    customers_watch.MONTHLY_PRICE,
                    "customers/%s/reports/%s.md" % (CUSTOMER_FOLDER, following),
                )

            _sub("customers_watch_next", stage_watch_next)

            def stage_dues_next():
                before = _issue_numbers(issue_client)
                code, out, err = _call_main(
                    owner_dues.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--owner",
                        OWNER,
                        "--date",
                        following_date,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "owner_dues")
                dues_next = customer_rehearsal._validate_owner_dues_issue(
                    following,
                    _new_issues(issue_client, before),
                    CUSTOMER_FOLDER,
                )
                body = str(dues_next.get("body") or "")
                if "Customers: 1." not in body:
                    raise AssertionError(
                        "owner_dues did not list the customer due again for %s"
                        % following
                    )
                _listed_once(body, CUSTOMER_FOLDER, "## Customers", "customers/%s/" % CUSTOMER_FOLDER)
                if "owes for earlier months" in body:
                    raise AssertionError(
                        "paid earlier month %s is still listed as owed" % chosen
                    )
                return dues_next

            _sub("owner_dues_next", stage_dues_next)

            def stage_summary_next():
                before = _issue_numbers(issue_client)
                code, out, err = _call_main(
                    money_summary.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        following,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "money_summary")
                if "Opened issue" not in out:
                    raise AssertionError(
                        "money_summary did not open the issue for %s: %s"
                        % (following, out)
                    )
                summary_next = customer_rehearsal._validate_money_summary_issue(
                    following,
                    _new_issues(issue_client, before),
                    CUSTOMER_FOLDER,
                    paid=False,
                )
                body = str(summary_next.get("body") or "")
                if "Customers: 1." not in body:
                    raise AssertionError(
                        "money_summary did not list the customer due again for %s"
                        % following
                    )
                _listed_once(body, CUSTOMER_FOLDER, "## Customers", "`%s`" % CUSTOMER_FOLDER)
                return summary_next

            _sub("money_summary_next", stage_summary_next)

            def stage_status_next():
                data, row = _status_json(customers_dir, following)
                if row.get("standing") != "due this month":
                    raise AssertionError(
                        "standing for %s is %r, expected due this month"
                        % (following, row.get("standing"))
                    )
                if row.get("last_month_paid") != chosen:
                    raise AssertionError(
                        "last month paid is %r, expected %r"
                        % (row.get("last_month_paid"), chosen)
                    )
                if row.get("amount_due") != owner_dues.format_amount(
                    owner_dues.monthly_amount()
                ):
                    raise AssertionError(
                        "amount due for %s is %r" % (following, row.get("amount_due"))
                    )
                totals = data.get("totals") or {}
                if totals.get("behind_earlier_months") != "$0.00":
                    raise AssertionError(
                        "paid earlier month %s is behind: %r"
                        % (chosen, totals.get("behind_earlier_months"))
                    )

            _sub("customer_status_next", stage_status_next)

            def stage_check_cycle_next():
                code, out, err = _call_main(
                    check_money_cycle.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        following,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "check_money_cycle")
                if "is complete. No issue opened." not in out:
                    raise AssertionError(
                        "next month did not pass the money cycle: %s" % out
                    )

            _sub("check_money_cycle_next", stage_check_cycle_next)

            if _read_bytes(chosen_md) != chosen_artifacts["report"]:
                raise AssertionError("rollover changed the earlier report")
            if _read_bytes(chosen_json) != chosen_artifacts["json"]:
                raise AssertionError("rollover changed the earlier report JSON")
            if _read_bytes(chosen_mail) != chosen_artifacts["mail"]:
                raise AssertionError("rollover changed the earlier mail body")
            if _read_bytes(ledger_path) != chosen_artifacts["ledger"]:
                raise AssertionError("rollover changed the earlier payment ledger")
            if (
                _issue_bodies(issue_client, owner_dues.MARKER % chosen)
                != chosen_dues_body
            ):
                raise AssertionError("rollover changed the earlier dues issue")
            if (
                _issue_bodies(
                    issue_client, money_summary.issue_marker(chosen)
                )
                != chosen_summary_body
            ):
                raise AssertionError("rollover changed the earlier summary issue")
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "month_rollover: pass - %s lists the customer due again and keeps "
            "earlier month %s reports, payment and issues"
            % (following, chosen)
        )

        earlier_artifacts = {
            "chosen_report": _read_bytes(chosen_md),
            "chosen_mail": _read_bytes(chosen_mail),
            "chosen_ledger": _read_bytes(ledger_path),
            "following_report": _read_bytes(following_md),
            "following_json": _read_bytes(following_json),
            "following_mail": _read_bytes(following_mail),
            "chosen_dues": chosen_dues_body,
            "chosen_summary": chosen_summary_body,
            "following_dues": _issue_bodies(
                issue_client, owner_dues.MARKER % following
            ),
            "following_summary": _issue_bodies(
                issue_client, money_summary.issue_marker(following)
            ),
        }
        cancel_path = os.path.join(folder, customer_cancel.CANCEL_FILE)
        cancelled_md, cancelled_json, cancelled_mail = _monthly_paths(
            folder, cancelled_month
        )
        step = "cancel"
        try:
            def stage_cancel():
                code, out, err = _call_main(
                    cancel_customer.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--customer",
                        CUSTOMER_FOLDER,
                        "--month",
                        cancelled_month,
                        "--date",
                        cancel_date,
                        "--note",
                        CANCEL_NOTE,
                    ],
                )
                _require(code, out, err, "cancel_customer")
                if CUSTOMER_FOLDER not in out or cancelled_month not in out:
                    raise AssertionError(
                        "cancel line did not name customer and month: %s" % out
                    )
                if not os.path.isfile(cancel_path):
                    raise AssertionError(
                        "cancel file was not written: %s" % cancel_path
                    )
                document = _load_json(cancel_path, "cancel file")
                expected = customer_cancel.record_document(
                    CUSTOMER_FOLDER,
                    cancelled_month,
                    cancel_date,
                    CANCEL_NOTE,
                )
                if document != expected:
                    raise AssertionError(
                        "cancel file is %r, expected %r"
                        % (document, expected)
                    )
                return out

            _sub("cancel_customer", stage_cancel)

            def stage_watch_stops():
                scans_before = list(repo_client.calls)
                code, out, err = _call_main(
                    customers_watch.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--date",
                        cancelled_date,
                    ],
                    client=repo_client,
                )
                _require(code, out, err, "customers_watch")
                expected = (
                    "%s: cancelled from %s. No report written for %s."
                    % (CUSTOMER_FOLDER, cancelled_month, cancelled_month)
                )
                if expected not in out:
                    raise AssertionError(
                        "customers_watch did not stop the cancelled report: %s"
                        % out
                    )
                for path in (cancelled_md, cancelled_json, cancelled_mail):
                    if os.path.exists(path):
                        raise AssertionError(
                            "customers_watch wrote a cancelled report file: %s"
                            % path
                        )
                if repo_client.calls != scans_before:
                    raise AssertionError(
                        "customers_watch scanned the cancelled customer"
                    )

            _sub("customers_watch_stopped", stage_watch_stops)

            def stage_dues_stops():
                before = len(issue_client.issues)
                code, out, err = _call_main(
                    owner_dues.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--owner",
                        OWNER,
                        "--date",
                        cancelled_date,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "owner_dues")
                if "All customers are cancelled. No issue opened." not in out:
                    raise AssertionError(
                        "owner_dues did not stop listing the cancelled customer: %s"
                        % out
                    )
                if len(issue_client.issues) != before:
                    raise AssertionError(
                        "owner_dues opened an issue for the cancelled month"
                    )
                marker = owner_dues.MARKER % cancelled_month
                if check_money_cycle.find_marker_issue(
                    issue_client.issues, marker
                ) is not None:
                    raise AssertionError(
                        "owner_dues issue for %s still lists the customer"
                        % cancelled_month
                    )

            _sub("owner_dues_stopped", stage_dues_stops)

            def stage_summary_stops():
                before = len(issue_client.issues)
                code, out, err = _call_main(
                    money_summary.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        cancelled_month,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "money_summary")
                if "Opened issue" not in out:
                    raise AssertionError(
                        "money_summary did not open the cancelled-month issue: %s"
                        % out
                    )
                if len(issue_client.issues) != before + 1:
                    raise AssertionError(
                        "money_summary opened %d issues, expected one"
                        % (len(issue_client.issues) - before)
                    )
                summary = check_money_cycle.find_marker_issue(
                    issue_client.issues,
                    money_summary.issue_marker(cancelled_month),
                )
                if summary is None:
                    raise AssertionError(
                        "cancelled-month money summary issue is missing"
                    )
                body = str(summary.get("body") or "")
                if "Customers: 0." not in body:
                    raise AssertionError(
                        "cancelled-month summary count is not zero: %s" % body
                    )
                if CUSTOMER_FOLDER in body:
                    raise AssertionError(
                        "cancelled-month summary still lists the customer"
                    )
                if (
                    "Total due for %s: $0.00." % cancelled_month
                ) not in body:
                    raise AssertionError(
                        "cancelled-month total due is not zero"
                    )
                if (
                    "Total still due for %s: $0.00." % cancelled_month
                ) not in body:
                    raise AssertionError(
                        "cancelled-month still due is not zero"
                    )

            _sub("money_summary_stopped", stage_summary_stops)

            def stage_status_stopped():
                data, row = _status_json(customers_dir, cancelled_month)
                if row.get("standing") != "cancelled from %s" % cancelled_month:
                    raise AssertionError(
                        "standing for %s is %r, expected cancelled from %s"
                        % (cancelled_month, row.get("standing"), cancelled_month)
                    )
                if row.get("amount_due") != "$0.00":
                    raise AssertionError(
                        "cancelled-month amount due is %r, expected $0.00"
                        % row.get("amount_due")
                    )
                totals = data.get("totals") or {}
                if totals.get("active") != 0 or totals.get("cancelled") != 1:
                    raise AssertionError(
                        "cancelled-month totals are %r" % totals
                    )

            _sub("customer_status_stopped", stage_status_stopped)

            def stage_cycle_stopped():
                code, out, err = _call_main(
                    check_money_cycle.main,
                    [
                        "--customers-dir",
                        customers_dir,
                        "--repo",
                        REPO,
                        "--month",
                        cancelled_month,
                    ],
                    client=issue_client,
                )
                _require(code, out, err, "check_money_cycle")
                if "is complete. No issue opened." not in out:
                    raise AssertionError(
                        "cancelled month did not pass the money cycle: %s" % out
                    )

            _sub("check_money_cycle_stopped", stage_cycle_stopped)

            if not os.path.isdir(folder):
                raise AssertionError("cancellation deleted the customer folder")
            if _read_bytes(chosen_md) != earlier_artifacts["chosen_report"]:
                raise AssertionError("cancellation changed the earlier report")
            if _read_bytes(chosen_mail) != earlier_artifacts["chosen_mail"]:
                raise AssertionError("cancellation changed the earlier mail body")
            if _read_bytes(ledger_path) != earlier_artifacts["chosen_ledger"]:
                raise AssertionError("cancellation changed the payment ledger")
            if (
                _read_bytes(following_md) != earlier_artifacts["following_report"]
                or _read_bytes(following_json)
                != earlier_artifacts["following_json"]
                or _read_bytes(following_mail) != earlier_artifacts["following_mail"]
            ):
                raise AssertionError("cancellation changed the following month reports")
            if (
                _issue_bodies(issue_client, owner_dues.MARKER % chosen)
                != earlier_artifacts["chosen_dues"]
            ):
                raise AssertionError("cancellation changed the earlier dues issue")
            if (
                _issue_bodies(
                    issue_client, money_summary.issue_marker(chosen)
                )
                != earlier_artifacts["chosen_summary"]
            ):
                raise AssertionError("cancellation changed the earlier summary issue")
            if (
                _issue_bodies(issue_client, owner_dues.MARKER % following)
                != earlier_artifacts["following_dues"]
            ):
                raise AssertionError("cancellation changed the following dues issue")
            if (
                _issue_bodies(
                    issue_client, money_summary.issue_marker(following)
                )
                != earlier_artifacts["following_summary"]
            ):
                raise AssertionError(
                    "cancellation changed the following summary issue"
                )
        except Exception as error:
            reason = _reason(error)
            lines.append("%s: gap - %s" % (step, reason))
            raise RehearsalError(step, reason) from error
        lines.append(
            "cancel: pass - cancelled %s from %s on %s; dues and summary stop "
            "listing it from that month, watch stops reports and earlier "
            "months %s and %s stay"
            % (
                CUSTOMER_FOLDER,
                cancelled_month,
                cancel_date,
                chosen,
                following,
            )
        )
    except RehearsalError as error:
        passed = False
        failed_step = error.step
        message = "lifecycle rehearsal failed at step %s: %s" % (
            error.step,
            error.message,
        )
    except Exception as error:  # noqa: BLE001 - one plain failed line
        reason = _reason(error)
        lines.append("rehearsal: gap - %s" % reason)
        passed = False
        failed_step = "rehearsal"
        message = "lifecycle rehearsal failed at step rehearsal: %s" % reason
    finally:
        rehearsal_safety.reset_store_dir(store_token)
        rehearsal_safety.reset_step_timeout(timeout_token)
        if not keep:
            rehearsal_safety.cleanup_temp_dir(temp_dir, ROOT)
    return {
        "month": chosen,
        "following_month": following,
        "cancel_month": cancelled_month,
        "passed": passed,
        "failed_step": failed_step,
        "message": message,
        "lines": lines,
        "temp_dir": temp_dir,
        "kept": bool(keep),
        "issue_client": issue_client,
    }


def main(argv=None):
    parser = rehearsal_safety.report_safety.PlainArgumentParser(
        description="Walk one fake customer through the whole self-run money lifecycle in a temp folder."
    )
    parser.add_argument(
        "--month",
        required=True,
        help="first month as YYYY-MM (required; never read from the host clock)",
    )
    parser.add_argument(
        "--site-file",
        default=None,
        help="read this site source file instead of the pinned fixture",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the temporary folder for inspection and print its path",
    )
    parser.add_argument(
        "--temp-dir",
        default=None,
        help="use this empty temp folder target instead of a new random one",
    )
    parser.add_argument(
        "--step-timeout",
        type=float,
        default=rehearsal_safety.DEFAULT_STEP_TIMEOUT,
        help="seconds allowed for each child step",
    )
    try:
        args = parser.parse_args(argv)
        chosen = check_money_cycle.parse_month(args.month)
        outcome = rehearse(
            month=chosen,
            keep=args.keep,
            site_file=args.site_file,
            temp_dir=args.temp_dir,
            step_timeout=args.step_timeout,
        )
    except ValueError as error:
        return rehearsal_safety.refuse(error)
    for line in outcome["lines"]:
        print(line)
    if outcome["kept"]:
        print("rehearsal folder: %s" % outcome["temp_dir"])
    print(outcome["message"])
    if not outcome["passed"]:
        print("Error: %s" % outcome["message"], file=sys.stderr)
    return 0 if outcome["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
