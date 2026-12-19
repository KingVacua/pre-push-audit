#!/usr/bin/env python3
"""Rehearse the self-run customer intake with the exact site payload shape.

Usage:
    python3 scripts/intake_rehearsal.py --date 2026-12-18
    python3 scripts/intake_rehearsal.py --date 2026-12-18 --keep
    python3 scripts/intake_rehearsal.py --date 2026-12-18 --site-file tests/fixtures/site_payload/app_intake.py

The script reads the public KingVacua/vacua-site app/intake.py at main with the
same fetch helper as scripts/check_site_payload.py, builds one sample payload
in that exact shape, and runs it through the same script entry point the
customer intake workflow uses: scripts/add_customer_from_request.py --request.
It then runs scripts/first_report.py and scripts/new_customer_issue.py with
fake clients in a temporary folder.

It checks that the customer folder, request file, state, first report and
new-customer issue are written, that the repeat request is a plain no-op
("Already onboarded"), and that a renamed key, an extra unknown key and a
missing required key each fail with a plain line naming the key and create no
folder. It never sends mail, fires a real dispatch, opens a real issue or
writes outside the temporary folder.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True

import add_customer_from_request
import check_site_payload
import first_report
import new_customer_issue
import rehearsal_safety

CONTRACT_NAME = "service-request"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "KingVacua/pre-push-audit"
OWNER = "KingVacua"
CUSTOMER = "acme/widgets"
CUSTOMER_FOLDER = "acme-widgets"
TEMP_PREFIX = "intake-rehearsal-"
SAMPLE_VALUES = {
    "name": "Sam Reader",
    "email": "sam@example.com",
    "repository": CUSTOMER,
    "note": "Please check my workflows.",
    "site_reference_id": "site-ref-123",
}
CLEAN_WORKFLOW = """# Purpose: Run the repository checks.
# State: live
name: ci
on:
  push:
permissions: {}
jobs:
  test:
    permissions:
      contents: read
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
      - run: echo ok
"""
ALREADY_REFUSED = re.compile(
    r"^Refused: .+ already has customer folder .+ in the index\.$"
)


class RehearsalError(Exception):
    """A rehearsal step failed."""

    def __init__(self, step, message):
        self.step = step
        self.message = message
        super().__init__("%s: %s" % (step, message))


class FakeRepoClient:
    """Fake GitHub client for first_report. It never calls the network."""

    def __init__(self, repository=CUSTOMER, workflow_text=CLEAN_WORKFLOW):
        self.repository = repository
        self.workflow_text = workflow_text
        self.calls = []

    def __call__(self, repository):
        self.calls.append(repository)
        if repository != self.repository:
            raise RuntimeError("unexpected repository: %s" % repository)
        return ([{"path": ".github/workflows/ci.yml", "text": self.workflow_text}], [])


class FakeIssueClient:
    """Small in-memory GitHub issue client. It never calls the network."""

    def __init__(self):
        self.issues = []
        self.comments = []
        self.calls = []
        self._next_number = 100

    def get(self, path):
        self.calls.append(("GET", path))
        if "/labels" in path:
            return []
        if "/issues" in path:
            return [dict(issue) for issue in self.issues]
        raise AssertionError("unexpected issue GET path: %s" % path)

    def post(self, path, payload):
        self.calls.append(("POST", path))
        if path.endswith("/issues"):
            issue = {
                "number": self._next_number,
                "title": payload.get("title") or "",
                "body": payload.get("body") or "",
                "state": "open",
                "assignees": list(payload.get("assignees") or []),
                "html_url": "https://github.com/%s/issues/%d"
                % (REPO, self._next_number),
            }
            self._next_number += 1
            self.issues.append(issue)
            return dict(issue)
        if path.endswith("/comments"):
            comment = {
                "id": len(self.comments) + 1,
                "body": payload.get("body") or "",
            }
            self.comments.append(comment)
            return dict(comment)
        raise AssertionError("unexpected issue POST path: %s" % path)

    def patch(self, path, payload):
        self.calls.append(("PATCH", path))
        number = int(path.rstrip("/").split("/")[-1])
        for issue in self.issues:
            if issue.get("number") == number:
                issue.update(payload)
                return dict(issue)
        raise AssertionError("no issue #%s to update" % number)


def _one_line(value):
    return " ".join(str(value or "").split())


def _reason(error):
    return rehearsal_safety.error_text(error)


def _is_plain_line(line):
    """True for one plain line with no Markdown or link syntax."""
    text = str(line or "")
    if not text or text != text.strip() or "\n" in text or "\r" in text:
        return False
    for char in "`[]()<>*|\\":
        if char in text:
            return False
    if text.startswith("#"):
        return False
    if "http://" in text or "https://" in text:
        return False
    return True


def _call_main(function, args, **kwargs):
    """Run one script entry point with a timeout and capture output."""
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


def _read_text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _load_json_object(path, label):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise AssertionError(
            "%s cannot be read: %s" % (label, _reason(error))
        ) from error
    if not isinstance(data, dict):
        raise AssertionError("%s is not a JSON object" % label)
    return data


def _snapshot_tree(root):
    found = {}
    if not os.path.isdir(root):
        return found
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, "rb") as handle:
                found[rel] = handle.read()
    return found


def _require(text, needle, label):
    if needle not in text:
        raise AssertionError("%s is missing %r" % (label, needle))


def _contract(contract_name):
    contracts = check_site_payload.load_manifest()
    for contract in contracts:
        if contract["name"] == contract_name:
            return contract
    raise AssertionError("manifest has no contract named %r" % contract_name)


def load_site_keys(contract, site_file=None):
    """Return the site payload keys from the public file or a local copy."""
    if site_file:
        try:
            site_file = rehearsal_safety.validate_input_file(
                site_file, "site source"
            )
        except rehearsal_safety.RehearsalInputError as error:
            raise check_site_payload.PayloadError(str(error)) from error
        try:
            text = _read_text(site_file)
        except OSError as error:
            raise check_site_payload.PayloadError(
                "cannot read site source %s: %s" % (site_file, error)
            ) from error
        return check_site_payload.parse_site_payload_keys(
            text, contract["event_type"], "site source %s" % site_file
        )
    url = check_site_payload.live_url(contract)
    data = check_site_payload.fetch_url(url)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise check_site_payload.PayloadError(
            "public site file %s is not UTF-8" % url
        ) from error
    return check_site_payload.parse_site_payload_keys(
        text, contract["event_type"], "public site file %s" % url
    )


def load_intake_fields(contract, intake_file=None):
    """Return the request fields the intake script accepts."""
    path = intake_file or contract["intake_path"]
    try:
        path = rehearsal_safety.validate_input_file(path, "intake script")
    except rehearsal_safety.RehearsalInputError as error:
        raise check_site_payload.PayloadError(str(error)) from error
    return check_site_payload.read_intake_fields(
        path,
        contract["required_fields"],
        contract["optional_fields"],
    )


def build_sample_payload(site_keys):
    """Build one sample payload with exactly the site payload keys."""
    return {
        key: SAMPLE_VALUES.get(key, "sample-%s" % key)
        for key in site_keys
    }


def write_request_file(payload, path):
    """Write request.json atomically in the same shape as the intake workflow."""
    request = {}
    for key in ("name", "email", "repository", "note", "site_reference_id"):
        if key in payload and payload[key] is not None:
            request[key] = payload[key]
    rehearsal_safety.report_safety.write_text_atomic(
        path, json.dumps(request), label=os.path.basename(path)
    )
    return request


def _write_json(path, data):
    rehearsal_safety.report_safety.write_text_atomic(
        path, json.dumps(data), label=os.path.basename(path)
    )


def _run_add_step(request_path, customers_dir, date):
    return _call_main(
        add_customer_from_request.main,
        [
            "--request",
            request_path,
            "--customers-dir",
            customers_dir,
            "--date",
            date,
            "--refuse-existing",
        ],
    )


def _validate_added_customer(customers_dir, repository, date, request_path, expected_request):
    folder = add_customer_from_request.customer_folder(customers_dir, repository)
    if not os.path.isdir(folder):
        raise AssertionError("customer folder is missing: %s" % folder)
    readme = _read_text(os.path.join(folder, "README.md"))
    for expected in (
        "- Repository: https://github.com/%s" % repository,
        "- Start date: %s" % date,
        "- Price: $19.77 per month",
        "- Day 1 findings: not measured yet",
        "- Last monthly report: none",
    ):
        _require(readme, expected, "customer README")
    state = _read_text(
        os.path.join(folder, add_customer_from_request.STATE_FILE)
    ).strip()
    if state != add_customer_from_request.WAITING:
        raise AssertionError(
            "customer state is %r, expected %r"
            % (state, add_customer_from_request.WAITING)
        )
    request = _load_json_object(request_path, "request file")
    if request != expected_request:
        raise AssertionError(
            "request file is %r, expected %r" % (request, expected_request)
        )
    index = _load_json_object(
        os.path.join(customers_dir, add_customer_from_request.INDEX_FILE),
        "customer index",
    )
    entries = index.get("customers")
    if not isinstance(entries, list) or len(entries) != 1:
        raise AssertionError(
            "customer index has %r entries, expected one"
            % (len(entries) if isinstance(entries, list) else entries)
        )
    entry = entries[0]
    if not isinstance(entry, dict):
        raise AssertionError("customer index entry is not an object")
    if entry.get("folder") != CUSTOMER_FOLDER:
        raise AssertionError(
            "customer index folder is %r, expected %r"
            % (entry.get("folder"), CUSTOMER_FOLDER)
        )
    if entry.get("repository") != repository:
        raise AssertionError(
            "customer index repository is %r, expected %r"
            % (entry.get("repository"), repository)
        )
    if entry.get("state") != add_customer_from_request.WAITING:
        raise AssertionError(
            "customer index state is %r, expected %r"
            % (entry.get("state"), add_customer_from_request.WAITING)
        )


def _validate_first_report(customers_dir, repository, date):
    folder = add_customer_from_request.customer_folder(customers_dir, repository)
    report_path = os.path.join(folder, first_report.REPORT_FILE)
    if not os.path.isfile(report_path) or os.path.getsize(report_path) <= 0:
        raise AssertionError("first report is missing or empty: %s" % report_path)
    report = _read_text(report_path)
    for expected in (
        "# First report for %s" % repository,
        "Repository: https://github.com/%s" % repository,
        "## What was checked",
        "## Counts by severity",
        "- High: 0",
        "- Medium: 0",
        "- Low: 0",
        "- Total: 0",
        "No findings were found.",
        "$19.77 per month",
    ):
        _require(report, expected, "first report")
    state = _read_text(
        os.path.join(folder, add_customer_from_request.STATE_FILE)
    ).strip()
    if state != add_customer_from_request.READY:
        raise AssertionError(
            "customer state is %r, expected %r"
            % (state, add_customer_from_request.READY)
        )
    readme = _read_text(os.path.join(folder, "README.md"))
    for expected in (
        "- Day 1 findings: 0 findings",
        "- Last monthly report: %s" % date,
    ):
        _require(readme, expected, "customer README after first report")
    index = _load_json_object(
        os.path.join(customers_dir, add_customer_from_request.INDEX_FILE),
        "customer index",
    )
    entries = index.get("customers")
    matches = [
        item
        for item in (entries if isinstance(entries, list) else [])
        if isinstance(item, dict) and item.get("folder") == CUSTOMER_FOLDER
    ]
    if len(matches) != 1:
        raise AssertionError("customer index has no single entry for %s" % CUSTOMER_FOLDER)
    if matches[0].get("state") != add_customer_from_request.READY:
        raise AssertionError(
            "customer index state is %r, expected %r"
            % (matches[0].get("state"), add_customer_from_request.READY)
        )
    return report_path


def _validate_issue(issue_client, repository, folder_name):
    if len(issue_client.issues) != 1:
        raise AssertionError(
            "expected one new-customer issue, got %d" % len(issue_client.issues)
        )
    issue = issue_client.issues[0]
    expected_title = new_customer_issue.issue_title(repository)
    if issue.get("title") != expected_title:
        raise AssertionError(
            "issue title is %r, expected %r"
            % (issue.get("title"), expected_title)
        )
    body = str(issue.get("body") or "")
    marker = new_customer_issue.issue_marker(folder_name)
    if not new_customer_issue.body_has_marker(body, marker):
        raise AssertionError("issue body is missing marker %s" % marker)
    if OWNER not in (issue.get("assignees") or []):
        raise AssertionError("issue is not assigned to %s" % OWNER)
    return issue


def _already_onboarded_line(code, out, err):
    if code == 0:
        raise AssertionError("repeat request was accepted instead of refused")
    if code != 2:
        raise AssertionError(
            "repeat request exit code is %s, expected 2: %s"
            % (code, err or out or "no output")
        )
    detail = err.strip()
    if not ALREADY_REFUSED.match(detail):
        raise AssertionError(
            "repeat refusal has no clear already-onboarded line: %s"
            % (detail or out or "no output")
        )
    line = "Already onboarded: %s Nothing to do." % detail[len("Refused: ") :]
    if not _is_plain_line(line):
        raise AssertionError("already-onboarded line is not plain: %r" % line)
    return line


def _drift_payloads(sample):
    renamed = dict(sample)
    renamed.pop("email", None)
    renamed["email_address"] = sample.get("email", "sam@example.com")
    extra = dict(sample)
    extra["phone"] = "555-0100"
    missing = dict(sample)
    missing.pop("repository", None)
    return (
        ("drift_renamed_key", renamed, ("email", "email_address")),
        ("drift_extra_key", extra, ("phone",)),
        ("drift_missing_key", missing, ("repository",)),
    )


def _run_drift_case(temp_dir, name, payload, expected_keys, date):
    request_path = os.path.join(temp_dir, name + ".json")
    customers_dir = os.path.join(temp_dir, name + "-customers")
    _write_json(request_path, payload)
    code, out, err = _run_add_step(request_path, customers_dir, date)
    if code == 0:
        raise AssertionError("%s was accepted instead of refused" % name)
    if code != 2:
        raise AssertionError(
            "%s exit code is %s, expected 2: %s"
            % (name, code, err or out or "no output")
        )
    line = err.strip()
    if not line or len(line.splitlines()) != 1:
        raise AssertionError(
            "%s refusal must be one plain line: %s"
            % (name, line or out or "no output")
        )
    if not _is_plain_line(line):
        raise AssertionError("%s refusal line is not plain: %r" % (name, line))
    for key in expected_keys:
        if key not in line:
            raise AssertionError(
                "%s refusal line does not name key %s: %s" % (name, key, line)
            )
    if os.path.isdir(customers_dir):
        folders = [
            item
            for item in os.listdir(customers_dir)
            if os.path.isdir(os.path.join(customers_dir, item))
        ]
        if folders:
            raise AssertionError(
                "%s created customer folders: %s" % (name, ", ".join(folders))
            )
    return line


def rehearse(
    contract_name=CONTRACT_NAME,
    site_file=None,
    intake_file=None,
    keep=False,
    date=None,
    now=None,
    temp_dir=None,
    step_timeout=rehearsal_safety.DEFAULT_STEP_TIMEOUT,
):
    """Run the intake rehearsal and return its outcome."""
    if date is None:
        date = rehearsal_safety.date_from_moment(now)
    else:
        date = rehearsal_safety.parse_date(date)
    try:
        contract = _contract(contract_name)
    except Exception as error:  # noqa: BLE001 - bad input is one plain line
        raise rehearsal_safety.RehearsalInputError(_reason(error)) from error
    if site_file is not None:
        site_file = rehearsal_safety.validate_input_file(
            site_file, "site source"
        )
    if intake_file is not None:
        intake_file = rehearsal_safety.validate_input_file(
            intake_file, "intake script"
        )
    else:
        rehearsal_safety.validate_input_file(
            contract["intake_path"], "intake script"
        )
    rehearsal_safety.validate_step_timeout(step_timeout)
    temp_dir = rehearsal_safety.make_temp_dir(TEMP_PREFIX, REPO_ROOT, temp_dir)
    timeout_token = rehearsal_safety.push_step_timeout(step_timeout)
    store_token = rehearsal_safety.push_store_dir(
        os.path.join(temp_dir, "customers")
    )
    lines = []
    issue_client = FakeIssueClient()
    repo_client = FakeRepoClient()
    passed = True
    failed_step = None
    message = "intake rehearsal passed for %s: %s." % (contract_name, CUSTOMER)
    try:
        step = "site_payload"
        try:
            site_keys = load_site_keys(contract, site_file)
            intake_fields = load_intake_fields(contract, intake_file)
            missing, extra = check_site_payload.compare_keys(site_keys, intake_fields)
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
            sample = build_sample_payload(site_keys)
            if list(sample) != list(site_keys):
                raise AssertionError("sample payload keys do not match the site shape")
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "site_payload: read %s %s at %s and built sample payload with keys %s"
            % (
                contract["site_repo"],
                contract["site_path"],
                contract["site_ref"],
                ", ".join(site_keys),
            )
        )

        customers_dir = os.path.join(temp_dir, "customers")
        request_path = os.path.join(temp_dir, "request.json")
        folder = os.path.join(customers_dir, CUSTOMER_FOLDER)
        report_path = os.path.join(folder, first_report.REPORT_FILE)

        step = "intake"
        try:
            expected_request = write_request_file(sample, request_path)
            code, out, err = _run_add_step(request_path, customers_dir, date)
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if ("State: %s" % add_customer_from_request.WAITING) not in out:
                raise AssertionError(
                    "output did not say the customer waits for a first report: %s"
                    % out
                )
            _validate_added_customer(
                customers_dir, CUSTOMER, date, request_path, expected_request
            )
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "intake: created customers/%s, request.json, README.md, state.txt, and index.json"
            % CUSTOMER_FOLDER
        )

        step = "first_report"
        try:
            code, out, err = _call_main(
                first_report.main,
                [
                    "--repository",
                    CUSTOMER,
                    "--customers-dir",
                    customers_dir,
                    "--date",
                    date,
                ],
                client=repo_client,
            )
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            if "State: %s" % add_customer_from_request.READY not in out:
                raise AssertionError(
                    "first report output did not say ready to send: %s"
                    % (err or out or "no output")
                )
            _validate_first_report(customers_dir, CUSTOMER, date)
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "first_report: wrote FIRST-REPORT.md and state ready to send for %s"
            % CUSTOMER
        )

        step = "new_customer_issue"
        try:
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
            if code != 0:
                raise AssertionError(
                    "exit code %s: %s" % (code, err or out or "no output")
                )
            issue = _validate_issue(issue_client, CUSTOMER, CUSTOMER_FOLDER)
            if not _is_plain_line(out):
                raise AssertionError("issue output is not plain: %r" % out)
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append(
            "new_customer_issue: opened issue #%s titled %s"
            % (issue.get("number"), issue.get("title"))
        )

        step = "repeat"
        try:
            before = _snapshot_tree(customers_dir)
            code, out, err = _run_add_step(request_path, customers_dir, date)
            already_line = _already_onboarded_line(code, out, err)
            if _snapshot_tree(customers_dir) != before:
                raise AssertionError("repeat request changed the customer folder")
            if len(issue_client.issues) != 1:
                raise AssertionError("repeat request opened another issue")
            index = _load_json_object(
                os.path.join(customers_dir, add_customer_from_request.INDEX_FILE),
                "customer index",
            )
            entries = index.get("customers")
            if not isinstance(entries, list) or len(entries) != 1:
                raise AssertionError("repeat request duplicated the index entry")
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
        lines.append("repeat: %s" % already_line)

        for name, payload, expected_keys in _drift_payloads(sample):
            step = name
            try:
                line = _run_drift_case(temp_dir, name, payload, expected_keys, date)
            except Exception as error:
                raise RehearsalError(step, _reason(error)) from error
            lines.append("%s: %s" % (name, line))

        step = "summary"
        try:
            if not _is_plain_line(message):
                raise AssertionError("summary line is not plain: %r" % message)
        except Exception as error:
            raise RehearsalError(step, _reason(error)) from error
    except RehearsalError as error:
        passed = False
        failed_step = error.step
        message = "intake rehearsal failed at step %s: %s" % (
            error.step,
            error.message,
        )
    except Exception as error:
        passed = False
        failed_step = "rehearsal"
        message = "intake rehearsal failed at step rehearsal: %s" % _reason(error)
    finally:
        rehearsal_safety.reset_store_dir(store_token)
        rehearsal_safety.reset_step_timeout(timeout_token)
        if not keep:
            rehearsal_safety.cleanup_temp_dir(temp_dir, REPO_ROOT)
    return {
        "contract": contract_name,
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
        description="Rehearse customer intake with the exact site payload shape in a temp folder."
    )
    parser.add_argument(
        "--contract",
        default=CONTRACT_NAME,
        help="manifest contract name (default: service-request)",
    )
    parser.add_argument(
        "--site-file",
        default=None,
        help="read this site source file instead of the public site file at main",
    )
    parser.add_argument(
        "--intake-file",
        default=None,
        help="read intake fields from this script instead of the manifest intake script",
    )
    parser.add_argument(
        "--date",
        required=True,
        help="start date as YYYY-MM-DD (required; never read from the host clock)",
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
        outcome = rehearse(
            contract_name=args.contract,
            site_file=args.site_file,
            intake_file=args.intake_file,
            keep=args.keep,
            date=args.date,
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
