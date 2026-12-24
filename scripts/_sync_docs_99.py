#!/usr/bin/env python3
"""One-time sync for the alert guard docs on the PR branch (temporary)."""

import hashlib
import os
import subprocess
import sys

CAUSE = r"""
## 2026-12-24 - open security alerts could return with nobody watching (K-99) - pre-push-audit

Seen: 2026-12-24.

Symptom: the 2026-12-24 cleanup drove open code scanning alerts from 37 to 0 and open Dependabot alerts from 5 to 0, but no weekly job watched either count. A new CodeQL finding or a new Dependabot alert could sit open with no red run and no notice.

Status: closed.

Cause (K-99): the alert counts were checked by hand during the cleanup. The 16 code scanning dismissals and the merged fixes were one-time work, and this repository had no scheduled workflow that read the two open alert lists. Nothing compared either count with 0 each week, so drift back above zero had no signal.

Evidence: GitHub alert lists on 2026-12-24: open code scanning alerts 37 before the cleanup and 0 after 21 fixes and 16 dismissals; open Dependabot alerts 5 before and 0 after 5 fixes. A search of `.github/workflows` for `code-scanning/alerts` and `dependabot/alerts` found 0 files, and no listed workflow compared an alert count with 0. There is no red run for this gap because the missing check is the risk itself. GitHub reports open alerts on the repository page and in security notifications, but it does not fail a workflow or block a merge on main for a new open alert.

Fixed by: added `.github/workflows/alert-guard.yml` (cron `29 9 * * 1`, Monday at 09:29 UTC, plus `workflow_dispatch`), top-level `permissions: {}`, job scopes only `contents: read`, `security-events: read` and `vulnerability-alerts: read`, concurrency group `alert-guard-${{ github.ref }}` with `cancel-in-progress: false`, and a 10-minute job timeout. The workflow runs `scripts/alert_guard.py --repo "$GITHUB_REPOSITORY"` with `GH_TOKEN` from `github.token` and no new secret. The script reads both open lists with GET requests only and safe paging, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run. Added `tests/test_alert_guard.py` with fake-count and `--dry-run` tests that prove the comparison passes at 0 and 0 and fails when either count is above 0, plus paging, API error and workflow-shape tests. Added the P84 row and docs to `README.md`, added the row to `docs/OPERATIONS.md`, added P84 to `EXTERNAL_SCRIPT_RULES` in `scripts/knowledge_check.py`, and regenerated `docs/RUNBOOK.md`.

Did not work: waiting for a red CodeQL or Dependabot run did not help, because a new open alert does not fail a workflow on main. Checking the counts by hand did not prevent a silent return above zero, and a guard that could dismiss, close or write was refused because the cleanup needed human reasons and comments.

Guard: P84 - `scripts/alert_guard.py` runs in `.github/workflows/alert-guard.yml` every Monday at 09:29 UTC and by hand, and `tests/test_alert_guard.py` proves the comparison with fake counts and checks the read-only workflow shape. P27 treats P84 as an external script rule enforced by the workflow and its tests. The workflow still passes P25, P37, P73, P78, P79 and P83.

Prevention (K-99): keep the weekly read-only alert guard on Monday at 09:29 UTC with `workflow_dispatch`, a concurrency group that includes the ref key, and only the read scopes `contents`, `security-events` and `vulnerability-alerts`; never add a write scope, a dismissal, a comment or an auto-close to the guard. When a run is red, open each alert number printed in the error line and fix or dismiss it in the same way as the 2026-12-24 cleanup. Run `python3 scripts/alert_guard.py --dry-run --code-count 2 --dependabot-count 1 --code-numbers 14,15 --dependabot-numbers 7`, `python3 -m unittest tests.test_alert_guard`, `python3 scripts/knowledge_check.py`, `python3 scripts/operations_check.py` and `python3 scripts/runbook_check.py` after changing the guard, its workflow or this entry. The guard reads only this repository because the built-in `GITHUB_TOKEN` cannot read another repository's alert lists; copy the same workflow and script to the other repositories when the owner wants this check on each one.
"""

EDITS = {
    "README.md": [
        (
            "| `scripts/check_workflow_arguments.py` | Workflow argument guard",
            "| `scripts/alert_guard.py` | Security alert guard — rule P84: reads the open code scanning and Dependabot alert lists for this repository with GET requests only, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run; `--dry-run --code-count N --dependabot-count M` proves the comparison with fake counts and makes no network call, and `.github/workflows/alert-guard.yml` runs it weekly on Monday at 09:29 UTC and by hand (K-99). |\n| `scripts/check_workflow_arguments.py` | Workflow argument guard",
        ),
        (
            "| `.github/workflows/red-runs.yml` | Weekly red-runs audit",
            "| `.github/workflows/alert-guard.yml` | Weekly read-only security alert guard every Monday at 09:29 UTC and by hand; lists the open code scanning alerts and open Dependabot alerts for this repository with `GH_TOKEN` from `github.token`, prints both counts and the alert numbers, fails red when either count is above 0, exits 2 when the check itself cannot run, and changes no alert, comment, setting or file; uses only `contents: read`, `security-events: read` and `vulnerability-alerts: read` (`scripts/alert_guard.py`, K-99). |\n| `.github/workflows/red-runs.yml` | Weekly red-runs audit",
        ),
        (
            "python3 scripts/check_workflow_timeouts.py <repo-root> --repo-name KingVacua/<repo>\n```\n",
            "python3 scripts/check_workflow_timeouts.py <repo-root> --repo-name KingVacua/<repo>\n```\n\nP84 is in `scripts/alert_guard.py` and runs in `.github/workflows/alert-guard.yml`. It reads the open code scanning alert list and the open Dependabot alert list for this repository with GET requests only, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run. `--dry-run --code-count N --dependabot-count M` compares fake counts with 0 without a network call and fails the same way; `tests/test_alert_guard.py` proves the zero, code-only, Dependabot-only and both-nonzero cases, paging, API errors and the workflow shape. The workflow is read-only, uses only `contents: read`, `security-events: read` and `vulnerability-alerts: read` with top-level `permissions: {}`, has a concurrency group with the ref key, and runs every Monday at 09:29 UTC and by hand. Run it with:\n\n```bash\npython3 scripts/alert_guard.py --dry-run --code-count 2 --dependabot-count 1 --code-numbers 14,15 --dependabot-numbers 7\n```\n",
        ),
        (
            "runs it as its own step and for every repository). |\n\n## Payment ledger",
            "runs it as its own step and for every repository). |\n| P84 | A weekly read-only security alert guard in `.github/workflows/alert-guard.yml` runs every Monday at 09:29 UTC and by hand, with top-level `permissions: {}` and job scopes only `contents: read`, `security-events: read` and `vulnerability-alerts: read`, a concurrency group that includes `github.ref`, `cancel-in-progress: false`, and a job timeout of 60 minutes or less; it calls `scripts/alert_guard.py`, which reads both open alert lists with GET requests only, prints both counts and the alert numbers, exits 1 when either count is above 0 and exits 2 when the check itself cannot run; `--dry-run` with fake counts and fake alert numbers must fail the same way; findings name K-99 (`scripts/alert_guard.py`; `.github/workflows/alert-guard.yml` runs it weekly and by hand, and `tests/test_alert_guard.py` proves the comparison with fake counts). |\n\n## Payment ledger",
        ),
    ],
    "docs/OPERATIONS.md": [
        (
            "The table lists 52 scheduled triggers across 43 scheduled workflow files,",
            "The table lists 53 scheduled triggers across 44 scheduled workflow files,",
        ),
        (
            "it is not counted in the 52 scheduled triggers or 43 scheduled workflow files.",
            "it is not counted in the 53 scheduled triggers or 44 scheduled workflow files.",
        ),
        (
            "| `KingVacua/pre-push-audit` | weekly-audit (`.github/workflows/weekly-audit.yml`) | Monday at 03:11 | Run reports and `status/contract-state.json` in the run; updates one issue named `Weekly workflow audit`. | Weekly issue and reports stay old; open needs are not refreshed. |",
            "| `KingVacua/pre-push-audit` | weekly-audit (`.github/workflows/weekly-audit.yml`) | Monday at 03:11 | Run reports and `status/contract-state.json` in the run; updates one issue named `Weekly workflow audit`. | Weekly issue and reports stay old; open needs are not refreshed. |\n| `KingVacua/pre-push-audit` | security alert guard (`.github/workflows/alert-guard.yml`, `scripts/alert_guard.py`) | Monday at 03:29 (09:29 UTC) | Run summary only; no commit. Lists the open code scanning alerts and open Dependabot alerts for this repository, prints both counts and the alert numbers, fails the run when either count is above 0, exits 2 when the check itself cannot run, and changes no alert, comment, setting or file; read-only with `contents: read`, `security-events: read` and `vulnerability-alerts: read`, a concurrency group that includes the ref key and no push. | Open security alerts are not reported each week; run `python3 scripts/alert_guard.py --repo KingVacua/pre-push-audit` with `GH_TOKEN` set by hand. |",
        ),
    ],
    "scripts/knowledge_check.py": [
        (
            "EXTERNAL_SCRIPT_RULES = {10, 21, 22, 23, 24, 30, 35, 40, 57, 65, 81}",
            "EXTERNAL_SCRIPT_RULES = {10, 21, 22, 23, 24, 30, 35, 40, 57, 65, 81, 84}",
        ),
    ],
    "reports/guard-breaks-2026-12-17.md": [
        (
            "| P78 | `scripts/check_scheduled_concurrency.py` |",
            "| P84 | `scripts/alert_guard.py` | `tests/test_alert_guard.py::DryRunTest.test_fake_code_count_fails_and_prints_its_fake_number`; `tests/test_alert_guard.py::DryRunTest.test_fake_counts_with_numbers_fail`; `tests/test_alert_guard.py::CompareTest.test_code_count_above_zero_fails_with_count_and_numbers`; `tests/test_alert_guard.py::CompareTest.test_dependabot_count_above_zero_fails_with_count_and_numbers`; `tests/test_alert_guard.py::WorkflowShapeTest.test_read_only_permissions` | The guard passes at 0 and 0, fails when either fake count is above 0 and prints the count and alert numbers, fails the check itself on bad input, and the workflow keeps read-only permissions only | pass |\n| P78 | `scripts/check_scheduled_concurrency.py` |",
        ),
    ],
    "tests/test_money_cycle.py": [
        (
            '"52 scheduled triggers across 43 scheduled workflow files", operations',
            '"53 scheduled triggers across 44 scheduled workflow files", operations',
        ),
    ],
    "tests/test_money_summary.py": [
        (
            '"52 scheduled triggers across 43 scheduled workflow files", operations',
            '"53 scheduled triggers across 44 scheduled workflow files", operations',
        ),
    ],
}

CAUSES_TAIL = "and `python3 scripts/knowledge_check.py` after changing a status writer or `scripts/uptime.py`.\n"
EXPECTED = {
    "README.md": "ec8848a735c8150af75abcef04c061e446a16b01d9f0b61ef32d44583febdd4d",
    "docs/OPERATIONS.md": "fe71ae3e30afcc57672b0db307c4017f8ca5153b9e02131f96547e4d53a5df90",
    "docs/RUNBOOK.md": "361073408029037806d2e6fc45bff0a7e1d9dfb2bd07276237ea0190c43affc2",
    "plans/knowledge/ci-causes.md": "29c81d7f2c3df0572fd7870a4388e08ffcbf783b551aa29d85f48bf6e6f0b26b",
    "scripts/knowledge_check.py": "edf71e6046d158bfc43bc2d029d897b7310d042ac029286afdca69a7e28f6a31",
    "reports/guard-breaks-2026-12-17.md": "b94edfd8ed7631300e0c29bdba9dd855d833e4e5d58a65cfa3f2cb9f7abfc35b",
    "tests/test_money_cycle.py": "5ef2575b042a891c0ce2a79e96bbaa09b4f031ebe3057fbb479bc858fc088b4f",
    "tests/test_money_summary.py": "8fd1308e29f1fb8f4e2720cbae83978c6fafe09b3ebf5e64dc1ce35ccbdfed36",
    "scripts/alert_guard.py": "b4b4aa96c902761e0d7dd0a2f11344f54e5929b83099184de7e0547859d48487",
    "tests/test_alert_guard.py": "c70273ad707b44f17e65ec2e3fa10ff67c60d8b08d6dcff15a819171f5e4ccbb",
    ".github/workflows/alert-guard.yml": "26773d8dcfeaff0c9d2729a6053a36b3353dc535ff9f817224a6d082a05514a7",
}


def replace_once(rel, old, new):
    with open(rel, encoding="utf-8") as handle:
        text = handle.read()
    count = text.count(old)
    if count != 1:
        raise SystemExit("%s: expected 1 match, found %d for %r" % (rel, count, old[:60]))
    with open(rel, "w", encoding="utf-8", newline="") as handle:
        handle.write(text.replace(old, new, 1))


def main():
    root = os.getcwd()
    if not os.path.isfile(".github/workflows/docs-sync.yml"):
        raise SystemExit("run from the PR branch checkout")
    for rel, edits in EDITS.items():
        for old, new in edits:
            replace_once(rel, old, new)
    replace_once(
        "plans/knowledge/ci-causes.md",
        CAUSES_TAIL,
        CAUSES_TAIL + CAUSE,
    )
    subprocess.run([sys.executable, "scripts/make_runbook.py"], check=True)
    for rel, expected in EXPECTED.items():
        with open(rel, "rb") as handle:
            actual = hashlib.sha256(handle.read()).hexdigest()
        if actual != expected:
            raise SystemExit("%s: sha256 %s != expected %s" % (rel, actual, expected))
    for temp in ("scripts/_sync_docs_99.py", ".github/workflows/docs-sync.yml"):
        if os.path.exists(temp):
            os.remove(temp)
    print("SYNC_OK %s" % root)


if __name__ == "__main__":
    main()
