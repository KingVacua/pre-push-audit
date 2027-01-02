#!/usr/bin/env python3
"""Run every workflow rule on one repository checkout.

P1 to P9 live in `check_workflows.py`, P11 to P19 in `hardening_rules.py`,
P20 in `collect_rules.py`, P25 in `check_workflow_state.py`, P26 in
`check_schedule_freshness.py`, P27 in `knowledge_check.py` (when the
checkout has `plans/knowledge/ci-causes.md` and a P rule table), P28 in
`check_test_customers.py`, P36 in `check_workflow_commands.py`, P37 in
`check_workflow_permissions.py`, P38 in `check_workflow_arguments.py`,
P39 in `check_workflow_secrets.py`, P41 in `check_gate_tools.py`, P42 in
`check_doc_commands.py`, P43 in `check_workflow_yaml.py`, P44 in
`check_workflow_shell.py`, P45 in `check_workflow_git.py`, P46 in
`check_self_check_guard.py`, P47 in `check_vacuainterval_registry.py`, P48 in
`check_privileged_writers.py`, P49 in `check_roles_bot.py`, P50 in
`check_playwright_runner.py`, P51 in `check_dependabot_manifest.py`, P52 in
`check_unittest_discover.py`, P53 in `check_workflow_paths.py`, P54, P55 and P64 in
`check_workflow_shape.py`, P56 in `check_workflow_names.py`, P60 in
`schedule_map.py`, P61 in `schedule_health.py`, P62 in `heal_missed_schedules.py`, P63 in
`check_heal_workflow.py`, P66 in `check_gate_timeout.py`, P67 in `check_preflight_guard.py`, P68 in `check_flake_guard.py`, P69 in `check_rehearsal_guard.py`, P70 in `check_report_guard.py`, P71 in `check_site_payload_guard.py`, P72 in `check_gdscript_gate.py`, P73 in `check_job_permissions.py`, P74 in `check_run_cancellation.py`, P78 in `check_scheduled_concurrency.py`, P79 in `check_workflow_permissions.py`, P83 in `check_workflow_timeouts.py`, P106 in `check_test_requirements.py`, P107 in `check_organizer_commit_guard.py`, P108 in
`check_launch_gate.py`, P109 in `check_redirected_log_guard.py`, P110 in `check_bundle_guard.py`, P111 in `check_scheduled_retry_guard.py`, P112 in `check_bridge_ready_guard.py`, P113 in `check_godot_pytest_skip_guard.py`, P114 in `check_timing_failure_guard.py`, P116 in `check_scheduled_dispatch.py`, P117 in `check_caps_drift.py`, P118 in `check_workflow_liveness.py`, P119 in `check_generated_drift.py`, P120 in `check_date_rollover_guard.py`, P121 in `check_money_filter_guard.py`, P122 in `check_owner_dues_issue_guard.py`, P123 in `check_owner_dues_billing_guard.py`, P124 in `check_customer_yaml_guard.py`, and P125 in `check_payment_link_guard.py`. It also runs scripts/intake_rehearsal.py offline with the pinned site fixture on
a checkout that carries the intake files, so a broken payload key fails the
run. This file runs all of them and prints one
list.

Usage:
    python3 scripts/check_all.py <repo-checkout> [--repo-name owner/name]
        [--skip-p25] [--skip-p26] [--skip-p73] [--skip P25|P26|P73]
        [--scripts-dir DIR]

Output: one line per finding, `repo/file.yml:line: P<n> what is wrong and how to
fix it`, then a count. P26 also prints a plain line for each unknown schedule
when it is not a finding. Exit 1 when there are findings or the check itself
fails, 0 when clean. An unknown skip name exits 2 with one plain line.

`--scripts-dir DIR` runs the rule scripts in DIR as separate processes instead
of the built-in rule modules. Each script gets `<checkout> --repo-name <name>`
and runs against a temporary copy of the checkout, so a script cannot change
the checkout or another rule's result. This is used to test the runner with
fake rule scripts.

A finding line is `<label>:<line>: P<n> <message>` (or `P<n>-P<m>`). Leading
or trailing spaces and CRLF endings are accepted. A line that only contains
`P1` inside a file name is not a finding. A rule that fails, times out, prints
garbage or returns no usable result gets a plain finding naming its rule; a
rule that fails does not stop the other rules.

Plain Python 3, no third-party packages.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import traceback

DEFAULT_RULE_TIMEOUT = 300.0
RULE_SCRIPTS = (
    ("P1-P9", "check_workflows.py"),
    ("P11-P19", "hardening_rules.py"),
    ("P20", "collect_rules.py"),
    ("P28", "check_test_customers.py"),
    ("P36", "check_workflow_commands.py"),
    ("P38", "check_workflow_arguments.py"),
    ("P37", "check_workflow_permissions.py"),
    ("P39", "check_workflow_secrets.py"),
    ("P41", "check_gate_tools.py"),
    ("P42", "check_doc_commands.py"),
    ("P43", "check_workflow_yaml.py"),
    ("P44", "check_workflow_shell.py"),
    ("P45", "check_workflow_git.py"),
    ("P46", "check_self_check_guard.py"),
    ("P47", "check_vacuainterval_registry.py"),
    ("P48", "check_privileged_writers.py"),
    ("P49", "check_roles_bot.py"),
    ("P50", "check_playwright_runner.py"),
    ("P51", "check_dependabot_manifest.py"),
    ("P52", "check_unittest_discover.py"),
    ("P53", "check_workflow_paths.py"),
    ("P54-P55, P64", "check_workflow_shape.py"),
    ("P56", "check_workflow_names.py"),
    ("P25", "check_workflow_state.py"),
    ("P26", "check_schedule_freshness.py"),
    ("P27", "knowledge_check.py"),
    ("P60", "schedule_map.py"),
    ("P61", "schedule_health.py"),
    ("P62", "heal_missed_schedules.py"),
    ("P63", "check_heal_workflow.py"),
    ("P66", "check_gate_timeout.py"),
    ("P67", "check_preflight_guard.py"),
    ("P68", "check_flake_guard.py"),
    ("P69", "check_rehearsal_guard.py"),
    ("P70", "check_report_guard.py"),
    ("P71", "check_site_payload_guard.py"),
    ("P72", "check_gdscript_gate.py"),
    ("P73", "check_job_permissions.py"),
    ("P74", "check_run_cancellation.py"),
    ("P78", "check_scheduled_concurrency.py"),
    ("P79", "check_workflow_permissions.py"),
    ("P83", "check_workflow_timeouts.py"),
    ("P106", "check_test_requirements.py"),
    ("P107", "check_organizer_commit_guard.py"),
    ("P108", "check_launch_gate.py"),
    ("P109", "check_redirected_log_guard.py"),
    ("P110", "check_bundle_guard.py"),
    ("P111", "check_scheduled_retry_guard.py"),
    ("P112", "check_bridge_ready_guard.py"),
    ("P113", "check_godot_pytest_skip_guard.py"),
    ("P114", "check_timing_failure_guard.py"),
    ("P116", "check_scheduled_dispatch.py"),
    ("P117", "check_caps_drift.py"),
    ("P118", "check_workflow_liveness.py"),
    ("P119", "check_generated_drift.py"),
    ("P120", "check_date_rollover_guard.py"),
    ("P121", "check_money_filter_guard.py"),
    ("P122", "check_owner_dues_issue_guard.py"),
    ("P123", "check_owner_dues_billing_guard.py"),
    ("P124", "check_customer_yaml_guard.py"),
    ("P125", "check_payment_link_guard.py"),
)

_IMPORT_ERRORS = {}


def _import_failed(module_name, rules, script, error):
    _IMPORT_ERRORS[module_name] = (rules, script, error)
    return None


try:
    import check_doc_commands
except (Exception, SystemExit) as error:  # noqa: BLE001 - keep the runner alive
    check_doc_commands = _import_failed(
        "check_doc_commands", "P42", "check_doc_commands.py", error
    )
try:
    import check_privileged_writers
except (Exception, SystemExit) as error:
    check_privileged_writers = _import_failed(
        "check_privileged_writers", "P48", "check_privileged_writers.py", error
    )
try:
    import check_self_check_guard
except (Exception, SystemExit) as error:
    check_self_check_guard = _import_failed(
        "check_self_check_guard", "P46", "check_self_check_guard.py", error
    )
try:
    import check_gate_tools
except (Exception, SystemExit) as error:
    check_gate_tools = _import_failed(
        "check_gate_tools", "P41", "check_gate_tools.py", error
    )
try:
    import check_playwright_runner
except (Exception, SystemExit) as error:
    check_playwright_runner = _import_failed(
        "check_playwright_runner", "P50", "check_playwright_runner.py", error
    )
try:
    import check_dependabot_manifest
except (Exception, SystemExit) as error:
    check_dependabot_manifest = _import_failed(
        "check_dependabot_manifest", "P51", "check_dependabot_manifest.py", error
    )
try:
    import check_unittest_discover
except (Exception, SystemExit) as error:
    check_unittest_discover = _import_failed(
        "check_unittest_discover", "P52", "check_unittest_discover.py", error
    )
try:
    import check_workflow_paths
except (Exception, SystemExit) as error:
    check_workflow_paths = _import_failed(
        "check_workflow_paths", "P53", "check_workflow_paths.py", error
    )
try:
    import check_workflow_shape
except (Exception, SystemExit) as error:
    check_workflow_shape = _import_failed(
        "check_workflow_shape", "P54-P55, P64", "check_workflow_shape.py", error
    )
try:
    import check_workflow_names
except (Exception, SystemExit) as error:
    check_workflow_names = _import_failed(
        "check_workflow_names", "P56", "check_workflow_names.py", error
    )
try:
    import check_roles_bot
except (Exception, SystemExit) as error:
    check_roles_bot = _import_failed(
        "check_roles_bot", "P49", "check_roles_bot.py", error
    )
try:
    import check_schedule_freshness
except (Exception, SystemExit) as error:
    check_schedule_freshness = _import_failed(
        "check_schedule_freshness", "P26", "check_schedule_freshness.py", error
    )
try:
    import check_test_customers
except (Exception, SystemExit) as error:
    check_test_customers = _import_failed(
        "check_test_customers", "P28", "check_test_customers.py", error
    )
try:
    import check_workflow_arguments
except (Exception, SystemExit) as error:
    check_workflow_arguments = _import_failed(
        "check_workflow_arguments", "P38", "check_workflow_arguments.py", error
    )
try:
    import check_workflow_commands
except (Exception, SystemExit) as error:
    check_workflow_commands = _import_failed(
        "check_workflow_commands", "P36", "check_workflow_commands.py", error
    )
try:
    import check_workflow_git
except (Exception, SystemExit) as error:
    check_workflow_git = _import_failed(
        "check_workflow_git", "P45", "check_workflow_git.py", error
    )
try:
    import check_workflow_permissions
except (Exception, SystemExit) as error:
    check_workflow_permissions = _import_failed(
        "check_workflow_permissions", "P37", "check_workflow_permissions.py", error
    )
try:
    import check_workflow_secrets
except (Exception, SystemExit) as error:
    check_workflow_secrets = _import_failed(
        "check_workflow_secrets", "P39", "check_workflow_secrets.py", error
    )
try:
    import check_workflow_shell
except (Exception, SystemExit) as error:
    check_workflow_shell = _import_failed(
        "check_workflow_shell", "P44", "check_workflow_shell.py", error
    )
try:
    import check_workflow_state
except (Exception, SystemExit) as error:
    check_workflow_state = _import_failed(
        "check_workflow_state", "P25", "check_workflow_state.py", error
    )
try:
    import check_workflow_yaml
except (Exception, SystemExit) as error:
    check_workflow_yaml = _import_failed(
        "check_workflow_yaml", "P43", "check_workflow_yaml.py", error
    )
try:
    import check_vacuainterval_registry
except (Exception, SystemExit) as error:
    check_vacuainterval_registry = _import_failed(
        "check_vacuainterval_registry", "P47", "check_vacuainterval_registry.py", error
    )
try:
    import check_workflows
except (Exception, SystemExit) as error:
    check_workflows = _import_failed(
        "check_workflows", "P1-P9", "check_workflows.py", error
    )
try:
    import collect_rules
except (Exception, SystemExit) as error:
    collect_rules = _import_failed("collect_rules", "P20", "collect_rules.py", error)
try:
    import hardening_rules
except (Exception, SystemExit) as error:
    hardening_rules = _import_failed(
        "hardening_rules", "P11-P19", "hardening_rules.py", error
    )
try:
    import knowledge_check
except (Exception, SystemExit) as error:
    knowledge_check = _import_failed(
        "knowledge_check", "P27", "knowledge_check.py", error
    )
try:
    import schedule_map
except (Exception, SystemExit) as error:
    schedule_map = _import_failed(
        "schedule_map", "P60", "schedule_map.py", error
    )
try:
    import schedule_health
except (Exception, SystemExit) as error:
    schedule_health = _import_failed(
        "schedule_health", "P61", "schedule_health.py", error
    )
try:
    import heal_missed_schedules
except (Exception, SystemExit) as error:
    heal_missed_schedules = _import_failed(
        "heal_missed_schedules", "P62", "heal_missed_schedules.py", error
    )
try:
    import check_heal_workflow
except (Exception, SystemExit) as error:
    check_heal_workflow = _import_failed(
        "check_heal_workflow", "P63", "check_heal_workflow.py", error
    )
try:
    import check_gate_timeout
except (Exception, SystemExit) as error:
    check_gate_timeout = _import_failed(
        "check_gate_timeout", "P66", "check_gate_timeout.py", error
    )
try:
    import check_preflight_guard
except (Exception, SystemExit) as error:
    check_preflight_guard = _import_failed(
        "check_preflight_guard", "P67", "check_preflight_guard.py", error
    )
try:
    import check_flake_guard
except (Exception, SystemExit) as error:
    check_flake_guard = _import_failed(
        "check_flake_guard", "P68", "check_flake_guard.py", error
    )
try:
    import check_rehearsal_guard
except (Exception, SystemExit) as error:
    check_rehearsal_guard = _import_failed(
        "check_rehearsal_guard", "P69", "check_rehearsal_guard.py", error
    )
try:
    import check_report_guard
except (Exception, SystemExit) as error:
    check_report_guard = _import_failed(
        "check_report_guard", "P70", "check_report_guard.py", error
    )
try:
    import check_site_payload_guard
except (Exception, SystemExit) as error:
    check_site_payload_guard = _import_failed(
        "check_site_payload_guard", "P71", "check_site_payload_guard.py", error
    )
try:
    import check_gdscript_gate
except (Exception, SystemExit) as error:
    check_gdscript_gate = _import_failed(
        "check_gdscript_gate", "P72", "check_gdscript_gate.py", error
    )
try:
    import check_job_permissions
except (Exception, SystemExit) as error:
    check_job_permissions = _import_failed(
        "check_job_permissions", "P73", "check_job_permissions.py", error
    )
try:
    import check_run_cancellation
except (Exception, SystemExit) as error:
    check_run_cancellation = _import_failed(
        "check_run_cancellation", "P74", "check_run_cancellation.py", error
    )
try:
    import check_scheduled_concurrency
except (Exception, SystemExit) as error:
    check_scheduled_concurrency = _import_failed(
        "check_scheduled_concurrency", "P78", "check_scheduled_concurrency.py", error
    )
try:
    import check_workflow_timeouts
except (Exception, SystemExit) as error:
    check_workflow_timeouts = _import_failed(
        "check_workflow_timeouts", "P83", "check_workflow_timeouts.py", error
    )
try:
    import check_test_requirements
except (Exception, SystemExit) as error:
    check_test_requirements = _import_failed(
        "check_test_requirements", "P106", "check_test_requirements.py", error
    )
try:
    import check_organizer_commit_guard
except (Exception, SystemExit) as error:
    check_organizer_commit_guard = _import_failed(
        "check_organizer_commit_guard", "P107", "check_organizer_commit_guard.py", error
    )
try:
    import check_launch_gate
except (Exception, SystemExit) as error:
    check_launch_gate = _import_failed(
        "check_launch_gate", "P108", "check_launch_gate.py", error
    )
try:
    import check_redirected_log_guard
except (Exception, SystemExit) as error:
    check_redirected_log_guard = _import_failed(
        "check_redirected_log_guard", "P109", "check_redirected_log_guard.py", error
    )
try:
    import check_bundle_guard
except (Exception, SystemExit) as error:
    check_bundle_guard = _import_failed(
        "check_bundle_guard", "P110", "check_bundle_guard.py", error
    )
try:
    import check_scheduled_retry_guard
except (Exception, SystemExit) as error:
    check_scheduled_retry_guard = _import_failed(
        "check_scheduled_retry_guard", "P111", "check_scheduled_retry_guard.py", error
    )
try:
    import check_bridge_ready_guard
except (Exception, SystemExit) as error:
    check_bridge_ready_guard = _import_failed(
        "check_bridge_ready_guard", "P112", "check_bridge_ready_guard.py", error
    )
try:
    import check_godot_pytest_skip_guard
except (Exception, SystemExit) as error:
    check_godot_pytest_skip_guard = _import_failed(
        "check_godot_pytest_skip_guard", "P113", "check_godot_pytest_skip_guard.py", error
    )
try:
    import check_timing_failure_guard
except (Exception, SystemExit) as error:
    check_timing_failure_guard = _import_failed(
        "check_timing_failure_guard", "P114", "check_timing_failure_guard.py", error
    )
try:
    import check_scheduled_dispatch
except (Exception, SystemExit) as error:
    check_scheduled_dispatch = _import_failed(
        "check_scheduled_dispatch", "P116", "check_scheduled_dispatch.py", error
    )
try:
    import check_caps_drift
except (Exception, SystemExit) as error:
    check_caps_drift = _import_failed(
        "check_caps_drift", "P117", "check_caps_drift.py", error
    )
try:
    import check_workflow_liveness
except (Exception, SystemExit) as error:
    check_workflow_liveness = _import_failed(
        "check_workflow_liveness", "P118", "check_workflow_liveness.py", error
    )
try:
    import check_generated_drift
except (Exception, SystemExit) as error:
    check_generated_drift = _import_failed(
        "check_generated_drift", "P119", "check_generated_drift.py", error
    )
try:
    import check_date_rollover_guard
except (Exception, SystemExit) as error:
    check_date_rollover_guard = _import_failed(
        "check_date_rollover_guard", "P120", "check_date_rollover_guard.py", error
    )
try:
    import check_money_filter_guard
except (Exception, SystemExit) as error:
    check_money_filter_guard = _import_failed(
        "check_money_filter_guard", "P121", "check_money_filter_guard.py", error
    )
try:
    import check_owner_dues_issue_guard
except (Exception, SystemExit) as error:
    check_owner_dues_issue_guard = _import_failed(
        "check_owner_dues_issue_guard", "P122", "check_owner_dues_issue_guard.py", error
    )
try:
    import check_owner_dues_billing_guard
except (Exception, SystemExit) as error:
    check_owner_dues_billing_guard = _import_failed(
        "check_owner_dues_billing_guard", "P123", "check_owner_dues_billing_guard.py", error
    )
try:
    import check_customer_yaml_guard
except (Exception, SystemExit) as error:
    check_customer_yaml_guard = _import_failed(
        "check_customer_yaml_guard", "P124", "check_customer_yaml_guard.py", error
    )
try:
    import check_payment_link_guard
except (Exception, SystemExit) as error:
    check_payment_link_guard = _import_failed(
        "check_payment_link_guard", "P125", "check_payment_link_guard.py", error
    )

INTAKE_REHEARSAL_FILES = (
    "scripts/intake_rehearsal.py",
    "scripts/add_customer_from_request.py",
    "scripts/new_customer_issue.py",
    "config/site_payload.json",
    "tests/fixtures/site_payload/app_intake.py",
)
INTAKE_REHEARSAL_HINT = (
    "Run python3 scripts/intake_rehearsal.py --date 2026-12-18 "
    "--site-file tests/fixtures/site_payload/app_intake.py by hand."
)
INTAKE_REHEARSAL_DATE = "2026-12-18"

FINDING_LINE_RE = re.compile(
    r"^(?P<label>.+?):(?P<line>\d+): (?P<rule>P\d+(?:-P\d+)?)(?P<sep>[ \t]|$)(?P<message>.*)$"
)
SUMMARY_LINE_RE = re.compile(
    r"^(?:\d+ findings?|\d+ knowledge finding\(s\)\.|P26 unknown .+: .+)$"
)


class _RuleTimeout(Exception):
    """Raised when one in-process rule runs beyond its time budget."""


def _rule_timeout(value=None):
    if value is not None:
        return float(value)
    raw = os.environ.get("CHECK_ALL_RULE_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_RULE_TIMEOUT
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_RULE_TIMEOUT


def _failure(rules, message):
    return ("checker", 1, rules, message)


def _import_error(module_name):
    if module_name not in _IMPORT_ERRORS:
        return None
    rules, script, error = _IMPORT_ERRORS[module_name]
    if isinstance(error, SyntaxError):
        detail = "SyntaxError: %s (line %s)" % (error.msg, error.lineno)
        message = "rule script %s cannot be imported because of %s." % (script, detail)
    else:
        message = "rule script %s cannot be imported (%s: %s)." % (
            script,
            type(error).__name__,
            error,
        )
    return _failure(rules, message)


def _parse_output_lines(text):
    """Parse finding lines from rule output.

    Leading and trailing spaces and CRLF endings are stripped. A finding needs
    `label:line: P<n> <message>` (or `P<n>-P<m>`), with the rule followed by
    space or end of line. A line that only mentions `P1` inside a file name is
    not a finding and is ignored here. Summary and notice lines are ignored.
    """
    findings = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or SUMMARY_LINE_RE.match(line):
            continue
        match = FINDING_LINE_RE.match(line)
        if not match:
            continue
        findings.append(
            (
                match.group("label"),
                int(match.group("line")),
                match.group("rule"),
                match.group("message").strip(),
            )
        )
    return findings


def _unexpected_lines(text):
    unexpected = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or SUMMARY_LINE_RE.match(line) or FINDING_LINE_RE.match(line):
            continue
        unexpected.append(line)
    return unexpected


def _garbage_finding(rules, script, lines):
    first = lines[0] if lines else "unexpected output"
    if len(first) > 160:
        first = first[:157] + "..."
    return _failure(
        rules,
        "rule script %s printed output that is not a finding: %s" % (script, first),
    )


def _script_failure(rules, script, code, stdout, stderr):
    detail = ""
    combined = [line.strip() for line in str(stderr or "").splitlines() if line.strip()]
    combined += [line.strip() for line in str(stdout or "").splitlines() if line.strip()]
    for line in reversed(combined):
        if line.startswith("Traceback"):
            continue
        detail = " ".join(line.split())
        if len(detail) > 180:
            detail = detail[:177] + "..."
        break
    if "SyntaxError" in str(stderr or "") or "SyntaxError" in str(stdout or ""):
        message = "rule script %s cannot be imported because of SyntaxError%s." % (
            script,
            (": " + detail) if detail else "",
        )
    elif detail:
        message = (
            "rule script %s did not run (exit %s: %s). A run that fails is not a clean run."
            % (script, code, detail)
        )
    else:
        message = (
            "rule script %s did not run (exit %s). A run that fails is not a clean run."
            % (script, code)
        )
    return _failure(rules, message)


def _parse_script_result(rules, script, code, stdout, stderr):
    """Turn one rule script result into findings."""
    findings = _parse_output_lines(stdout) + _parse_output_lines(stderr)
    if code == 0:
        if findings:
            return findings
        unexpected = _unexpected_lines(stdout) + _unexpected_lines(stderr)
        if unexpected:
            return [_garbage_finding(rules, script, unexpected)]
        return []
    if findings:
        # A finding line explains a nonzero exit; do not add a second finding.
        return findings
    # A failing script must not leak a traceback or pass as clean.
    return [_script_failure(rules, script, code, stdout, stderr)]


def _run_with_timeout(func, timeout):
    if not timeout or timeout <= 0 or not hasattr(signal, "SIGALRM"):
        return func()
    try:
        old_handler = signal.getsignal(signal.SIGALRM)

        def timed_out(_signum, _frame):
            raise _RuleTimeout()

        signal.signal(signal.SIGALRM, timed_out)
        old_timer = signal.setitimer(signal.ITIMER_REAL, timeout)
    except (ValueError, OSError):
        return func()
    try:
        return func()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
        if old_timer and old_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, max(0.001, old_timer[0]), old_timer[1])


def _invoke(func, rules, script, timeout):
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = _run_with_timeout(func, timeout)
    except _RuleTimeout:
        return (
            None,
            [
                _failure(
                    rules,
                    "rule script %s timed out after %s seconds. A run that fails is not a clean run."
                    % (script, timeout),
                )
            ],
            True,
        )
    except (Exception, SystemExit) as error:
        return (
            None,
            [
                _failure(
                    rules,
                    "rule script %s failed (%s: %s). A run that fails is not a clean run."
                    % (script, type(error).__name__, error),
                )
            ],
            True,
        )
    output_findings = _parse_output_lines(out.getvalue()) + _parse_output_lines(
        err.getvalue()
    )
    if not output_findings:
        unexpected = _unexpected_lines(out.getvalue()) + _unexpected_lines(
            err.getvalue()
        )
        if unexpected:
            output_findings = [_garbage_finding(rules, script, unexpected)]
    return result, output_findings, False


def _coerce_finding(item):
    if not isinstance(item, (tuple, list)) or len(item) != 4:
        return None
    label, line, rule, message = item
    try:
        return (str(label), int(line), str(rule), str(message))
    except (TypeError, ValueError):
        return None


def _call_checker(
    module_name,
    module_obj,
    attr,
    rules,
    script,
    args=(),
    kwargs=None,
    timeout=None,
):
    if module_obj is None:
        error = _import_error(module_name)
        return [error] if error else [_failure(rules, "rule script %s is not available." % script)]
    finder = getattr(module_obj, attr, None)
    if not callable(finder):
        return [
            _failure(rules, "rule script %s has no %s entry point." % (script, attr))
        ]
    result, output_findings, failed = _invoke(
        lambda: finder(*args, **(kwargs or {})), rules, script, timeout
    )
    if failed:
        return output_findings
    findings = list(output_findings)
    if not isinstance(result, (list, tuple)):
        findings.append(
            _failure(
                rules,
                "rule script %s returned a non-list result (%s)."
                % (script, type(result).__name__),
            )
        )
        return findings
    for item in result:
        finding = _coerce_finding(item)
        if finding is None:
            findings.append(
                _failure(
                    rules,
                    "rule script %s returned a malformed finding; a clean result must be a list of findings."
                    % script,
                )
            )
            return findings
        findings.append(finding)
    return findings


def _last_nonempty_line(text):
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def check_intake_rehearsal(root, repo_name):
    """Run the intake rehearsal offline on a checkout that carries its files."""
    root = os.path.abspath(root)
    present = [
        rel for rel in INTAKE_REHEARSAL_FILES if os.path.exists(os.path.join(root, rel))
    ]
    if not present:
        return []
    missing = [rel for rel in INTAKE_REHEARSAL_FILES if rel not in present]
    if missing:
        return [
            (
                "scripts/intake_rehearsal.py",
                1,
                "P1-P20",
                "intake rehearsal cannot run: missing %s. Restore the file and rerun the checker."
                % ", ".join(missing),
            )
        ]
    script = os.path.join(root, "scripts", "intake_rehearsal.py")
    site_file = os.path.join(root, "tests", "fixtures", "site_payload", "app_intake.py")
    try:
        result = subprocess.run(
            [sys.executable, script, "--date", INTAKE_REHEARSAL_DATE, "--site-file", site_file],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except Exception as error:  # noqa: BLE001 - a check crash must become a finding
        return [
            (
                "scripts/intake_rehearsal.py",
                1,
                "P1-P20",
                "intake rehearsal could not run (%s). %s"
                % (type(error).__name__, INTAKE_REHEARSAL_HINT),
            )
        ]
    if result.returncode == 0:
        return []
    detail = (
        _last_nonempty_line(result.stderr)
        or _last_nonempty_line(result.stdout)
        or "exit code %s with no message" % result.returncode
    )
    detail = " ".join(detail.split())
    return [
        (
            "scripts/intake_rehearsal.py",
            1,
            "P1-P20",
            "intake rehearsal failed: %s %s" % (detail, INTAKE_REHEARSAL_HINT),
        )
    ]


def _run_script_script(rules, script_name, scripts_dir, root, repo_name, timeout):
    """Run one fake or external rule script and turn its result into findings."""
    if not script_name:
        return [
            _failure(
                rules,
                "rule %s in the rule table has no matching script in the scripts folder."
                % rules,
            )
        ]
    script_path = os.path.join(scripts_dir, script_name)
    if not os.path.isfile(script_path):
        return [
            _failure(
                rules,
                "rule %s: script %s is missing from the scripts folder %s."
                % (rules, script_name, scripts_dir),
            )
        ]
    try:
        with open(script_path, encoding="utf-8") as handle:
            compile(handle.read(), script_path, "exec")
    except SyntaxError as error:
        return [
            _failure(
                rules,
                "rule script %s cannot be imported because of SyntaxError: %s (line %s)."
                % (script_name, error.msg, error.lineno),
            )
        ]
    except (OSError, UnicodeError) as error:
        return [
            _failure(
                rules,
                "rule script %s cannot be read (%s: %s)."
                % (script_name, type(error).__name__, error),
            )
        ]
    sandbox = tempfile.mkdtemp(prefix="check-all-sandbox-")
    try:
        copy_root = os.path.join(
            sandbox, os.path.basename(os.path.normpath(root)) or "repo"
        )
        shutil.copytree(root, copy_root, symlinks=True)
        try:
            result = subprocess.run(
                [sys.executable, script_path, copy_root, "--repo-name", repo_name],
                cwd=copy_root,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return [
                _failure(
                    rules,
                    "rule script %s timed out after %s seconds. A run that fails is not a clean run."
                    % (script_name, timeout),
                )
            ]
        except OSError as error:
            return [
                _failure(
                    rules,
                    "rule script %s could not start (%s: %s)."
                    % (script_name, type(error).__name__, error),
                )
            ]
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
    return _parse_script_result(
        rules, script_name, result.returncode, result.stdout, result.stderr
    )


def run_rule_scripts(
    table,
    scripts_dir,
    root,
    repo_name="",
    *,
    timeout=None,
    skip=(),
):
    """Run rule scripts from a table through the subprocess runner."""
    timeout = _rule_timeout(timeout)
    skipped = {str(name).strip().lower() for name in skip}
    findings = []
    for rules, script_name in table:
        if rules.lower() in skipped:
            continue
        findings.extend(
            _run_script_script(
                rules, script_name, scripts_dir, root, repo_name, timeout
            )
        )
    return findings


def _unique_sorted(findings):
    unique, seen = [], set()
    for finding in findings:
        if finding in seen:
            continue
        seen.add(finding)
        unique.append(finding)
    unique.sort(key=lambda f: (f[0], f[1], f[2]))
    return unique


def check_repo(
    root,
    repo_name,
    include_state=True,
    include_freshness=True,
    include_job_permissions=True,
    include_run_cancellation=True,
    now=None,
    token=None,
    client=None,
    notices=None,
    scripts_dir=None,
    skip_rules=(),
    rule_timeout=None,
):
    """Every finding in one checkout, from every rule set, in one sorted list.

    P26 plain lines for unknown results that are not findings are appended to
    `notices` when a list is given.
    """
    timeout = _rule_timeout(rule_timeout)
    skipped = {str(name).strip().lower() for name in skip_rules}
    if scripts_dir is not None:
        if not include_state:
            skipped.add("p25")
        if not include_freshness:
            skipped.add("p26")
        if not include_job_permissions:
            skipped.add("p73")
        if not include_run_cancellation:
            skipped.add("p74")
        findings = run_rule_scripts(
            RULE_SCRIPTS,
            scripts_dir,
            root,
            repo_name,
            timeout=timeout,
            skip=skipped,
        )
        return _unique_sorted(findings)

    findings = []
    findings += _call_checker(
        "check_workflows",
        check_workflows,
        "check_repo",
        "P1-P9",
        "check_workflows.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "hardening_rules",
        hardening_rules,
        "check_repo",
        "P11-P19",
        "hardening_rules.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "collect_rules",
        collect_rules,
        "check_repo",
        "P20",
        "collect_rules.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_test_customers",
        check_test_customers,
        "check_repo",
        "P28",
        "check_test_customers.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_commands",
        check_workflow_commands,
        "check_findings",
        "P36",
        "check_workflow_commands.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_arguments",
        check_workflow_arguments,
        "check_findings",
        "P38",
        "check_workflow_arguments.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_permissions",
        check_workflow_permissions,
        "check_findings",
        "P37",
        "check_workflow_permissions.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_secrets",
        check_workflow_secrets,
        "check_findings",
        "P39",
        "check_workflow_secrets.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_gate_tools",
        check_gate_tools,
        "check_findings",
        "P41",
        "check_gate_tools.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_doc_commands",
        check_doc_commands,
        "check_findings",
        "P42",
        "check_doc_commands.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_yaml",
        check_workflow_yaml,
        "check_findings",
        "P43",
        "check_workflow_yaml.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_shell",
        check_workflow_shell,
        "check_findings",
        "P44",
        "check_workflow_shell.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_git",
        check_workflow_git,
        "check_findings",
        "P45",
        "check_workflow_git.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_self_check_guard",
        check_self_check_guard,
        "check_findings",
        "P46",
        "check_self_check_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_vacuainterval_registry",
        check_vacuainterval_registry,
        "check_findings",
        "P47",
        "check_vacuainterval_registry.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_privileged_writers",
        check_privileged_writers,
        "check_findings",
        "P48",
        "check_privileged_writers.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_roles_bot",
        check_roles_bot,
        "check_findings",
        "P49",
        "check_roles_bot.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_playwright_runner",
        check_playwright_runner,
        "check_findings",
        "P50",
        "check_playwright_runner.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_dependabot_manifest",
        check_dependabot_manifest,
        "check_findings",
        "P51",
        "check_dependabot_manifest.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_unittest_discover",
        check_unittest_discover,
        "check_findings",
        "P52",
        "check_unittest_discover.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_paths",
        check_workflow_paths,
        "check_findings",
        "P53",
        "check_workflow_paths.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_shape",
        check_workflow_shape,
        "check_findings",
        "P54-P55, P64",
        "check_workflow_shape.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_names",
        check_workflow_names,
        "check_findings",
        "P56",
        "check_workflow_names.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "schedule_map",
        schedule_map,
        "check_repo",
        "P60",
        "schedule_map.py",
        (root, repo_name),
        timeout=timeout,
    )
    health_client = (
        client
        if client is not None and callable(getattr(client, "list_runs", None))
        else None
    )
    health_token = (
        token
        or os.environ.get("GH_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or ""
    )
    if health_client is not None or os.environ.get("GH_TOKEN") or os.environ.get(
        "GITHUB_TOKEN"
    ):
        findings += _call_checker(
            "schedule_health",
            schedule_health,
            "check_findings",
            "P61",
            "schedule_health.py",
            (root, repo_name),
            {"now": now, "token": health_token, "client": health_client},
            timeout=timeout,
        )
    findings += _call_checker(
        "heal_missed_schedules",
        heal_missed_schedules,
        "check_findings",
        "P62",
        "heal_missed_schedules.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_heal_workflow",
        check_heal_workflow,
        "check_findings",
        "P63",
        "check_heal_workflow.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_gate_timeout",
        check_gate_timeout,
        "check_findings",
        "P66",
        "check_gate_timeout.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_preflight_guard",
        check_preflight_guard,
        "check_findings",
        "P67",
        "check_preflight_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_flake_guard",
        check_flake_guard,
        "check_findings",
        "P68",
        "check_flake_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_rehearsal_guard",
        check_rehearsal_guard,
        "check_findings",
        "P69",
        "check_rehearsal_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_report_guard",
        check_report_guard,
        "check_findings",
        "P70",
        "check_report_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_site_payload_guard",
        check_site_payload_guard,
        "check_findings",
        "P71",
        "check_site_payload_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_gdscript_gate",
        check_gdscript_gate,
        "check_findings",
        "P72",
        "check_gdscript_gate.py",
        (root, repo_name),
        timeout=timeout,
    )
    if include_job_permissions and "p73" not in skipped:
        findings += _call_checker(
            "check_job_permissions",
            check_job_permissions,
            "check_findings",
            "P73",
            "check_job_permissions.py",
            (root, repo_name),
            timeout=timeout,
        )
    if include_run_cancellation and "p74" not in skipped:
        findings += _call_checker(
            "check_run_cancellation",
            check_run_cancellation,
            "check_findings",
            "P74",
            "check_run_cancellation.py",
            (root, repo_name),
            timeout=timeout,
        )
    findings += _call_checker(
        "check_scheduled_concurrency",
        check_scheduled_concurrency,
        "check_findings",
        "P78",
        "check_scheduled_concurrency.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_permissions",
        check_workflow_permissions,
        "check_p79_findings",
        "P79",
        "check_workflow_permissions.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_timeouts",
        check_workflow_timeouts,
        "check_findings",
        "P83",
        "check_workflow_timeouts.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_test_requirements",
        check_test_requirements,
        "check_findings",
        "P106",
        "check_test_requirements.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_organizer_commit_guard",
        check_organizer_commit_guard,
        "check_findings",
        "P107",
        "check_organizer_commit_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_launch_gate",
        check_launch_gate,
        "check_findings",
        "P108",
        "check_launch_gate.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_redirected_log_guard",
        check_redirected_log_guard,
        "check_findings",
        "P109",
        "check_redirected_log_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_bundle_guard",
        check_bundle_guard,
        "check_findings",
        "P110",
        "check_bundle_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_scheduled_retry_guard",
        check_scheduled_retry_guard,
        "check_findings",
        "P111",
        "check_scheduled_retry_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_bridge_ready_guard",
        check_bridge_ready_guard,
        "check_findings",
        "P112",
        "check_bridge_ready_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_godot_pytest_skip_guard",
        check_godot_pytest_skip_guard,
        "check_findings",
        "P113",
        "check_godot_pytest_skip_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_timing_failure_guard",
        check_timing_failure_guard,
        "check_findings",
        "P114",
        "check_timing_failure_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_scheduled_dispatch",
        check_scheduled_dispatch,
        "check_findings",
        "P116",
        "check_scheduled_dispatch.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_caps_drift",
        check_caps_drift,
        "check_findings",
        "P117",
        "check_caps_drift.py",
        (root, repo_name),
        {"require_config": None},
        timeout=timeout,
    )
    findings += _call_checker(
        "check_workflow_liveness",
        check_workflow_liveness,
        "check_findings",
        "P118",
        "check_workflow_liveness.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_generated_drift",
        check_generated_drift,
        "check_findings",
        "P119",
        "check_generated_drift.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_date_rollover_guard",
        check_date_rollover_guard,
        "check_findings",
        "P120",
        "check_date_rollover_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_money_filter_guard",
        check_money_filter_guard,
        "check_findings",
        "P121",
        "check_money_filter_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_owner_dues_issue_guard",
        check_owner_dues_issue_guard,
        "check_findings",
        "P122",
        "check_owner_dues_issue_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_owner_dues_billing_guard",
        check_owner_dues_billing_guard,
        "check_findings",
        "P123",
        "check_owner_dues_billing_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_customer_yaml_guard",
        check_customer_yaml_guard,
        "check_findings",
        "P124",
        "check_customer_yaml_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += _call_checker(
        "check_payment_link_guard",
        check_payment_link_guard,
        "check_findings",
        "P125",
        "check_payment_link_guard.py",
        (root, repo_name),
        timeout=timeout,
    )
    findings += check_intake_rehearsal(root, repo_name)
    if include_state and "p25" not in skipped:
        findings += _call_checker(
            "check_workflow_state",
            check_workflow_state,
            "check_findings",
            "P25",
            "check_workflow_state.py",
            (root, repo_name),
            timeout=timeout,
        )
    if include_freshness and "p26" not in skipped:
        if check_schedule_freshness is None:
            error = _import_error("check_schedule_freshness")
            findings.append(
                error
                if error
                else _failure("P26", "rule script check_schedule_freshness.py is not available.")
            )
        else:
            result, output_findings, failed = _invoke(
                lambda: check_schedule_freshness.evaluate(
                    root, repo_name, now=now, token=token, client=client
                ),
                "P26",
                "check_schedule_freshness.py",
                timeout,
            )
            findings += output_findings
            if not failed:
                if not isinstance(result, (list, tuple)):
                    findings.append(
                        _failure(
                            "P26",
                            "rule script check_schedule_freshness.py returned a non-list result.",
                        )
                    )
                else:
                    records = []
                    bad = False
                    for record in result:
                        if not isinstance(record, dict):
                            bad = True
                            break
                        value = record.get("finding")
                        if value is not None and _coerce_finding(value) is None:
                            bad = True
                            break
                        if value is not None:
                            record = dict(record)
                            record["finding"] = _coerce_finding(value)
                        records.append(record)
                    if bad:
                        findings.append(
                            _failure(
                                "P26",
                                "rule script check_schedule_freshness.py returned a malformed result.",
                            )
                        )
                    else:
                        findings += [
                            record["finding"]
                            for record in records
                            if record.get("finding")
                        ]
                        if notices is not None:
                            notices.extend(
                                check_schedule_freshness.notice_lines(records)
                            )
    causes_path = os.path.join(root, "plans", "knowledge", "ci-causes.md")
    rules_path = os.path.join(root, "README.md")
    if os.path.isfile(causes_path) and os.path.isfile(rules_path):
        if knowledge_check is None:
            error = _import_error("knowledge_check")
            findings.append(
                error
                if error
                else _failure("P27", "rule script knowledge_check.py is not available.")
            )
        else:
            try:
                with open(rules_path, encoding="utf-8") as handle:
                    rules_text = handle.read()
                rows, malformed = knowledge_check._scan_rules(rules_text)
            except Exception as error:  # noqa: BLE001
                findings.append(
                    _failure(
                        "P27",
                        "rule script knowledge_check.py failed (%s: %s)."
                        % (type(error).__name__, error),
                    )
                )
            else:
                if rows or malformed:
                    findings += _call_checker(
                        "knowledge_check",
                        knowledge_check,
                        "check_repo",
                        "P27",
                        "knowledge_check.py",
                        (root, repo_name),
                        timeout=timeout,
                    )
    return _unique_sorted(findings)


def failed(error):
    """Return one finding that says the check itself failed.

    A run that stops with an error must print a finding, so the nightly run
    fails instead of showing the same output as a clean run.
    """
    message = (
        "P1-P20 the check itself failed (%s: %s). A run that fails is not a clean run. "
        "Read the log and fix scripts/check_all.py." % (type(error).__name__, error)
    )
    return "checker:1: %s" % message


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    for index, arg in enumerate(raw):
        if arg == "--skip":
            if index + 1 >= len(raw) or raw[index + 1].startswith("-"):
                print(
                    "check_all.py: --skip needs a rule name; only P25, P26, P73 and P74 are supported.",
                    file=sys.stderr,
                )
                return 2
            continue
        if arg.startswith("--skip-") and arg not in (
            "--skip-p25",
            "--skip-p26",
            "--skip-p73",
            "--skip-p74",
        ):
            print(
                "check_all.py: unknown skip rule %s; only --skip-p25, --skip-p26, --skip-p73 and --skip-p74 are supported."
                % arg,
                file=sys.stderr,
            )
            return 2
    parser = argparse.ArgumentParser(description="Check GitHub workflows for CI mistakes.")
    parser.add_argument("repo", help="path to a repository checkout")
    parser.add_argument("--repo-name", default="", help="output prefix, for example owner/name")
    parser.add_argument(
        "--skip-p25",
        action="store_true",
        help="skip P25 when the caller runs it in its own step",
    )
    parser.add_argument(
        "--skip-p26",
        action="store_true",
        help="skip P26 schedule freshness check",
    )
    parser.add_argument(
        "--skip-p73",
        action="store_true",
        help="skip P73 job permissions when the caller stages it for other repos",
    )
    parser.add_argument(
        "--skip-p74",
        action="store_true",
        help="skip P74 run cancellation when the caller stages it for other repos",
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        metavar="P25|P26|P73|P74",
        help="skip one rule by name (P25, P26, P73 or P74)",
    )
    parser.add_argument(
        "--scripts-dir",
        default=None,
        help="run rule scripts from this folder instead of the built-in modules",
    )
    parser.add_argument(
        "--rule-timeout",
        type=float,
        default=None,
        help="seconds each rule may run before it fails",
    )
    args = parser.parse_args(raw)

    for value in args.skip:
        name = value.strip().lower()
        if name.startswith("--skip-"):
            name = name[7:]
        if name in ("p25", "p26", "p73", "p74"):
            if name == "p25":
                args.skip_p25 = True
            elif name == "p26":
                args.skip_p26 = True
            elif name == "p73":
                args.skip_p73 = True
            else:
                args.skip_p74 = True
        else:
            print(
                "check_all.py: unknown skip rule %s; only --skip-p25, --skip-p26, --skip-p73 and --skip-p74 are supported."
                % value,
                file=sys.stderr,
            )
            return 2

    root = os.path.abspath(args.repo)
    if not os.path.isdir(root):
        print("not a directory: %s" % root, file=sys.stderr)
        return 2
    scripts_dir = os.path.abspath(args.scripts_dir) if args.scripts_dir else None
    if scripts_dir is not None and not os.path.isdir(scripts_dir):
        print("not a scripts directory: %s" % scripts_dir, file=sys.stderr)
        return 2
    repo_name = args.repo_name or os.path.basename(os.path.normpath(root))
    notices = []
    try:
        findings = check_repo(
            root,
            repo_name,
            include_state=not args.skip_p25,
            include_freshness=not args.skip_p26,
            include_job_permissions=not args.skip_p73,
            include_run_cancellation=not args.skip_p74,
            notices=notices,
            scripts_dir=scripts_dir,
            rule_timeout=args.rule_timeout,
        )
    except Exception as error:  # noqa: BLE001 - a crash must fail the run, not pass it
        traceback.print_exc()
        print(failed(error))
        print("1 findings")
        return 1
    for label, line, rule, message in findings:
        print("%s:%d: %s %s" % (label, line, rule, message))
    for notice in notices:
        print(notice)
    print("%d findings" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
