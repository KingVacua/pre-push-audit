#!/usr/bin/env python3
"""Check docs/OPERATIONS.md against the repository.

Fails when:
- OPERATIONS.md names a workflow, a status file or a script that does not exist;
- a scheduled workflow in this repository is missing from OPERATIONS.md;
- the customers-watch, money-watchdog, money-summary or live-breaks workflow or
  script is missing from OPERATIONS.md or SERVICE-RUNBOOK.md, or the workflow
  does not call its script;
- the month or customer rehearsal script is missing from SERVICE-RUNBOOK.md;
- a customer monthly report has no matching `-mail.txt` body, or the body
  does not match the ready-to-send mail format with the price from
  `MONTHLY_PRICE` and no internal terms (K-26).

Usage:
    python3 scripts/operations_check.py [--root .] [--operations PATH]

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

try:
    import check_workflows
except ImportError:  # pragma: no cover - the script is normally run from scripts/
    check_workflows = None

DEFAULT_OPERATIONS = os.path.join("docs", "OPERATIONS.md")
SERVICE_RUNBOOK = os.path.join("docs", "SERVICE-RUNBOOK.md")
REPORT_MONTH = re.compile(r"^(\d{4}-\d{2})\.md$")
CUSTOMER_MAIL_MISSING = (
    "missing mail body for the %s report. Write "
    "`customers/%s/reports/%s-mail.txt` so the owner dues issue does not "
    "point at a missing file (K-26)."
)
CUSTOMERS_WATCH_WORKFLOW = ".github/workflows/customers-watch.yml"
CUSTOMERS_WATCH_SCRIPT = "scripts/customers_watch.py"
MONEY_WATCHDOG_WORKFLOW = ".github/workflows/money-watchdog.yml"
MONEY_WATCHDOG_SCRIPT = "scripts/check_money_cycle.py"
MONEY_SUMMARY_WORKFLOW = ".github/workflows/money-summary.yml"
MONEY_SUMMARY_SCRIPT = "scripts/money_summary.py"
LIVE_BREAKS_WORKFLOW = ".github/workflows/live-breaks.yml"
LIVE_BREAKS_SCRIPT = "scripts/find_live_breaks.py"
MONTH_REHEARSAL_SCRIPT = "scripts/month_rehearsal.py"
CUSTOMER_REHEARSAL_SCRIPT = "scripts/customer_rehearsal.py"
WORKFLOW_DIR = ".github/workflows"
BACKTICK = re.compile(r"`([^`\n]+)`")
WORKFLOW_PATH = re.compile(
    r"(?<![\w/.-])(\.github/workflows/[A-Za-z0-9_.-]+\.(?:yml|yaml))"
)
BARE_WORKFLOW = re.compile(r"(?<![\w/.-])([A-Za-z0-9_.-]+\.(?:yml|yaml))")
STATUS_PATH = re.compile(
    r"(?<![\w/.-])(status/[A-Za-z0-9_./-]+\.(?:json|md))"
)
# These snapshots live on the unprotected `status` branch, never on `main`.
STATUS_BRANCH_FILES = {
    "status/health.json",
    "status/heal.json",
    "status/health-report.json",
}
KEEPALIVE_PATH = re.compile(r"(?<![\w/.-])(\.github/keepalive\.md)")
SCRIPT_PATH = re.compile(
    r"(?<![\w/.-])((?:scripts|\.github/self-check)/[A-Za-z0-9_./-]+\.py)"
)


def _line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def _tokens(text):
    """Yield (token, line) for every backticked span in the page."""
    for match in BACKTICK.finditer(text):
        token = match.group(1).strip().rstrip(".,;:")
        if token.startswith("./"):
            token = token[2:]
        yield token, _line_of(text, match.start())


def _scheduled_workflows(root):
    """Return (file name, relative path) for every scheduled workflow."""
    folder = os.path.join(root, WORKFLOW_DIR)
    if not os.path.isdir(folder):
        return []
    found = []
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith((".yml", ".yaml")):
            continue
        path = os.path.join(folder, filename)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            continue
        scheduled = False
        if check_workflows is not None:
            try:
                doc = check_workflows.load_yaml(text)
                triggers = doc.data.get("on") if isinstance(doc.data, dict) else None
                if isinstance(triggers, dict):
                    scheduled = "schedule" in triggers
                elif isinstance(triggers, list):
                    scheduled = "schedule" in triggers
                elif isinstance(triggers, str):
                    scheduled = triggers.strip() == "schedule"
            except Exception:  # noqa: BLE001 - a bad file still gets a text check
                scheduled = bool(re.search(r"(?m)^\s*schedule:\s*(?:#.*)?$", text))
        else:
            scheduled = bool(re.search(r"(?m)^\s*schedule:\s*(?:#.*)?$", text))
        if scheduled:
            found.append((filename, WORKFLOW_DIR + "/" + filename))
    return found


def check(root, operations_text=None, operations_label=DEFAULT_OPERATIONS):
    """Return a list of findings for the given repository root and page text."""
    root = os.path.abspath(root)
    if operations_text is None:
        path = os.path.join(root, DEFAULT_OPERATIONS)
        try:
            with open(path, encoding="utf-8") as handle:
                operations_text = handle.read()
        except OSError as error:
            return ["%s: cannot read operations page: %s" % (operations_label, error)]

    findings = []
    seen = set()

    def add(line, message):
        key = (line, message)
        if key in seen:
            return
        seen.add(key)
        findings.append("%s:%d: %s" % (operations_label, line, message))

    required_runbook_paths = []
    for workflow_rel, script_rel in (
        (CUSTOMERS_WATCH_WORKFLOW, CUSTOMERS_WATCH_SCRIPT),
        (MONEY_WATCHDOG_WORKFLOW, MONEY_WATCHDOG_SCRIPT),
        (MONEY_SUMMARY_WORKFLOW, MONEY_SUMMARY_SCRIPT),
        (LIVE_BREAKS_WORKFLOW, LIVE_BREAKS_SCRIPT),
    ):
        if os.path.isfile(os.path.join(root, workflow_rel)) or os.path.isfile(
            os.path.join(root, script_rel)
        ):
            required_runbook_paths.extend((workflow_rel, script_rel))
    for script_rel in (MONTH_REHEARSAL_SCRIPT, CUSTOMER_REHEARSAL_SCRIPT):
        if os.path.isfile(os.path.join(root, script_rel)):
            required_runbook_paths.append(script_rel)
    if required_runbook_paths and not os.path.isfile(os.path.join(root, SERVICE_RUNBOOK)):
        runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
        findings.append(
            "%s:1: service runbook is missing; it must name %s."
            % (
                runbook_label,
                ", ".join("`%s`" % rel for rel in required_runbook_paths),
            )
        )

    for token, line in _tokens(operations_text):
        for match in WORKFLOW_PATH.finditer(token):
            rel = match.group(1)
            if not os.path.isfile(os.path.join(root, rel)):
                add(line, "workflow `%s` does not exist." % rel)
        for match in BARE_WORKFLOW.finditer(token):
            name = match.group(1)
            if os.path.isfile(os.path.join(root, WORKFLOW_DIR, name)):
                continue
            if os.path.isfile(os.path.join(root, name)):
                continue
            add(line, "workflow `%s` does not exist." % name)
        for match in STATUS_PATH.finditer(token):
            rel = match.group(1)
            if rel in STATUS_BRANCH_FILES:
                continue
            if not os.path.isfile(os.path.join(root, rel)):
                add(line, "status file `%s` does not exist." % rel)
        for match in KEEPALIVE_PATH.finditer(token):
            rel = match.group(1)
            if not os.path.isfile(os.path.join(root, rel)):
                add(line, "status file `%s` does not exist." % rel)
        for match in SCRIPT_PATH.finditer(token):
            rel = match.group(1)
            if not os.path.isfile(os.path.join(root, rel)):
                add(line, "script `%s` does not exist." % rel)

    for filename, rel in _scheduled_workflows(root):
        if rel not in operations_text and filename not in operations_text:
            add(1, "scheduled workflow `%s` is missing from the list." % rel)

    workflow_path = os.path.join(root, CUSTOMERS_WATCH_WORKFLOW)
    script_path = os.path.join(root, CUSTOMERS_WATCH_SCRIPT)
    if os.path.isfile(workflow_path) or os.path.isfile(script_path):
        for rel, path in (
            (CUSTOMERS_WATCH_WORKFLOW, workflow_path),
            (CUSTOMERS_WATCH_SCRIPT, script_path),
        ):
            if not os.path.isfile(path):
                add(1, "required customers-watch file `%s` does not exist." % rel)
            if rel not in operations_text:
                add(
                    1,
                    "required customers-watch path `%s` is missing from the operations page."
                    % rel,
                )
        if os.path.isfile(workflow_path):
            try:
                with open(workflow_path, encoding="utf-8") as handle:
                    workflow_text = handle.read()
            except OSError as error:
                add(1, "cannot read workflow `%s`: %s" % (CUSTOMERS_WATCH_WORKFLOW, error))
            else:
                if CUSTOMERS_WATCH_SCRIPT not in workflow_text:
                    add(
                        1,
                        "workflow `%s` does not call `%s`."
                        % (CUSTOMERS_WATCH_WORKFLOW, CUSTOMERS_WATCH_SCRIPT),
                    )
        runbook_path = os.path.join(root, SERVICE_RUNBOOK)
        if os.path.isfile(runbook_path):
            runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
            try:
                with open(runbook_path, encoding="utf-8") as handle:
                    runbook_text = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read service runbook: %s" % (runbook_label, error)
                )
            else:
                for rel in (CUSTOMERS_WATCH_WORKFLOW, CUSTOMERS_WATCH_SCRIPT):
                    if rel not in runbook_text:
                        findings.append(
                            "%s:1: required customers-watch path `%s` is missing from the service runbook."
                            % (runbook_label, rel)
                        )

    watchdog_workflow = os.path.join(root, MONEY_WATCHDOG_WORKFLOW)
    watchdog_script = os.path.join(root, MONEY_WATCHDOG_SCRIPT)
    if os.path.isfile(watchdog_workflow) or os.path.isfile(watchdog_script):
        for rel, path in (
            (MONEY_WATCHDOG_WORKFLOW, watchdog_workflow),
            (MONEY_WATCHDOG_SCRIPT, watchdog_script),
        ):
            if not os.path.isfile(path):
                add(1, "required money-watchdog file `%s` does not exist." % rel)
            if rel not in operations_text:
                add(
                    1,
                    "required money-watchdog path `%s` is missing from the operations page."
                    % rel,
                )
        if os.path.isfile(watchdog_workflow):
            try:
                with open(watchdog_workflow, encoding="utf-8") as handle:
                    watchdog_text = handle.read()
            except OSError as error:
                add(
                    1,
                    "cannot read workflow `%s`: %s"
                    % (MONEY_WATCHDOG_WORKFLOW, error),
                )
            else:
                if MONEY_WATCHDOG_SCRIPT not in watchdog_text:
                    add(
                        1,
                        "workflow `%s` does not call `%s`."
                        % (MONEY_WATCHDOG_WORKFLOW, MONEY_WATCHDOG_SCRIPT),
                    )
        runbook_path = os.path.join(root, SERVICE_RUNBOOK)
        if os.path.isfile(runbook_path):
            runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
            try:
                with open(runbook_path, encoding="utf-8") as handle:
                    watchdog_runbook = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read service runbook: %s" % (runbook_label, error)
                )
            else:
                for rel in (MONEY_WATCHDOG_WORKFLOW, MONEY_WATCHDOG_SCRIPT):
                    if rel not in watchdog_runbook:
                        findings.append(
                            "%s:1: required money-watchdog path `%s` is missing from the service runbook."
                            % (runbook_label, rel)
                        )

    summary_workflow = os.path.join(root, MONEY_SUMMARY_WORKFLOW)
    summary_script = os.path.join(root, MONEY_SUMMARY_SCRIPT)
    if os.path.isfile(summary_workflow) or os.path.isfile(summary_script):
        for rel, path in (
            (MONEY_SUMMARY_WORKFLOW, summary_workflow),
            (MONEY_SUMMARY_SCRIPT, summary_script),
        ):
            if not os.path.isfile(path):
                add(1, "required money-summary file `%s` does not exist." % rel)
            if rel not in operations_text:
                add(
                    1,
                    "required money-summary path `%s` is missing from the operations page."
                    % rel,
                )
        if os.path.isfile(summary_workflow):
            try:
                with open(summary_workflow, encoding="utf-8") as handle:
                    summary_text = handle.read()
            except OSError as error:
                add(
                    1,
                    "cannot read workflow `%s`: %s"
                    % (MONEY_SUMMARY_WORKFLOW, error),
                )
            else:
                if MONEY_SUMMARY_SCRIPT not in summary_text:
                    add(
                        1,
                        "workflow `%s` does not call `%s`."
                        % (MONEY_SUMMARY_WORKFLOW, MONEY_SUMMARY_SCRIPT),
                    )
        runbook_path = os.path.join(root, SERVICE_RUNBOOK)
        if os.path.isfile(runbook_path):
            runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
            try:
                with open(runbook_path, encoding="utf-8") as handle:
                    summary_runbook = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read service runbook: %s" % (runbook_label, error)
                )
            else:
                for rel in (MONEY_SUMMARY_WORKFLOW, MONEY_SUMMARY_SCRIPT):
                    if rel not in summary_runbook:
                        findings.append(
                            "%s:1: required money-summary path `%s` is missing from the service runbook."
                            % (runbook_label, rel)
                        )

    live_workflow = os.path.join(root, LIVE_BREAKS_WORKFLOW)
    live_script = os.path.join(root, LIVE_BREAKS_SCRIPT)
    if os.path.isfile(live_workflow) or os.path.isfile(live_script):
        for rel, path in (
            (LIVE_BREAKS_WORKFLOW, live_workflow),
            (LIVE_BREAKS_SCRIPT, live_script),
        ):
            if not os.path.isfile(path):
                add(1, "required live-breaks file `%s` does not exist." % rel)
            if rel not in operations_text:
                add(
                    1,
                    "required live-breaks path `%s` is missing from the operations page."
                    % rel,
                )
        if os.path.isfile(live_workflow):
            try:
                with open(live_workflow, encoding="utf-8") as handle:
                    live_text = handle.read()
            except OSError as error:
                add(
                    1,
                    "cannot read workflow `%s`: %s"
                    % (LIVE_BREAKS_WORKFLOW, error),
                )
            else:
                if LIVE_BREAKS_SCRIPT not in live_text:
                    add(
                        1,
                        "workflow `%s` does not call `%s`."
                        % (LIVE_BREAKS_WORKFLOW, LIVE_BREAKS_SCRIPT),
                    )
        runbook_path = os.path.join(root, SERVICE_RUNBOOK)
        if os.path.isfile(runbook_path):
            runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
            try:
                with open(runbook_path, encoding="utf-8") as handle:
                    live_runbook = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read service runbook: %s" % (runbook_label, error)
                )
            else:
                for rel in (LIVE_BREAKS_WORKFLOW, LIVE_BREAKS_SCRIPT):
                    if rel not in live_runbook:
                        findings.append(
                            "%s:1: required live-breaks path `%s` is missing from the service runbook."
                            % (runbook_label, rel)
                        )

    rehearsal_script = os.path.join(root, MONTH_REHEARSAL_SCRIPT)
    if os.path.isfile(rehearsal_script):
        runbook_path = os.path.join(root, SERVICE_RUNBOOK)
        if os.path.isfile(runbook_path):
            runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
            try:
                with open(runbook_path, encoding="utf-8") as handle:
                    rehearsal_runbook = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read service runbook: %s" % (runbook_label, error)
                )
            else:
                if MONTH_REHEARSAL_SCRIPT not in rehearsal_runbook:
                    findings.append(
                        "%s:1: required month rehearsal path `%s` is missing from the service runbook."
                        % (runbook_label, MONTH_REHEARSAL_SCRIPT)
                    )

    customer_rehearsal_script = os.path.join(root, CUSTOMER_REHEARSAL_SCRIPT)
    if os.path.isfile(customer_rehearsal_script):
        runbook_path = os.path.join(root, SERVICE_RUNBOOK)
        if os.path.isfile(runbook_path):
            runbook_label = SERVICE_RUNBOOK.replace(os.sep, "/")
            try:
                with open(runbook_path, encoding="utf-8") as handle:
                    customer_rehearsal_runbook = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read service runbook: %s" % (runbook_label, error)
                )
            else:
                if CUSTOMER_REHEARSAL_SCRIPT not in customer_rehearsal_runbook:
                    findings.append(
                        "%s:1: required customer rehearsal path `%s` is missing from the service runbook."
                        % (runbook_label, CUSTOMER_REHEARSAL_SCRIPT)
                    )

    findings.extend(check_customer_mail(root))
    return findings


def check_customer_mail(root):
    """Check that each customer report has a mail body with the amount due."""
    try:
        import customers_watch
        import owner_dues
    except ImportError:
        return []
    customers_dir = os.path.join(root, "customers")
    if not os.path.isdir(customers_dir):
        return []
    skipped = set(owner_dues.skipped_folders(customers_dir))
    findings = []
    for folder in sorted(os.listdir(customers_dir)):
        if folder.startswith(".") or folder in skipped:
            continue
        folder_path = os.path.join(customers_dir, folder)
        if not os.path.isdir(folder_path):
            continue
        reports_dir = os.path.join(folder_path, "reports")
        if not os.path.isdir(reports_dir):
            continue
        for name in sorted(os.listdir(reports_dir)):
            match = REPORT_MONTH.match(name)
            if not match:
                continue
            month = match.group(1)
            rel = "customers/%s/reports/%s-mail.txt" % (folder, month)
            mail_path = os.path.join(reports_dir, month + "-mail.txt")
            if not os.path.isfile(mail_path):
                findings.append(
                    "%s:1: " % rel
                    + CUSTOMER_MAIL_MISSING % (month, folder, month)
                )
                continue
            try:
                with open(mail_path, encoding="utf-8") as handle:
                    mail = handle.read()
            except OSError as error:
                findings.append(
                    "%s:1: cannot read mail body: %s (K-26)." % (rel, error)
                )
                continue
            for problem in customers_watch.mail_problems(month, mail):
                findings.append(
                    "%s:1: mail body %s (K-26)." % (rel, problem)
                )
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check docs/OPERATIONS.md against the repository."
    )
    parser.add_argument("root", nargs="?", default=None, help="repository root (default: .)")
    parser.add_argument("--root", dest="root_option", default=None, help="repository root (default: .)")
    parser.add_argument(
        "--operations",
        default=None,
        help="path to docs/OPERATIONS.md (default: docs/OPERATIONS.md)",
    )
    args = parser.parse_args(argv)
    root = args.root_option or args.root or "."
    operations = args.operations or os.path.join(root, DEFAULT_OPERATIONS)
    try:
        with open(operations, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        print("%s: cannot read operations page: %s" % (operations, error))
        return 1
    findings = check(root, text, operations)
    if not findings:
        print("Operations page matches the repository.")
        return 0
    for finding in findings:
        print(finding)
    print("%d operations finding(s)." % len(findings))
    return 1


if __name__ == "__main__":
    sys.exit(main())
