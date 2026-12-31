# Workflow inventory

Checked on 2026-12-20 against `main` (`cef117f1cb7d6aeccf7fa74a146f35a7a7b02474`) with the new `pr-preflight.yml`, `schedule-health.yml` and `heal-schedules.yml` added.
This file lists every file in `.github/workflows/`. It does not delete anything.

## Summary

| Group | Count | Meaning |
| --- | ---: | --- |
| (a) Live jobs that must stay | 25 | Current default-branch workflow files with a live job, a live manual/service purpose, or both. |
| (b) Helpers still used | 0 | No current workflow is a reusable or helper-only workflow called by another workflow. |
| (c) Spent one-off apply/import workflows with no reference and no run in 14 days | 0 | No file on `main` is a spent apply/import workflow. |
| (d) Uncertain | 0 | No current file has an unclear owner or trigger. |
| **Total files in `.github/workflows/`** | **25** | `git ls-tree -r --name-only HEAD .github/workflows` returns 25 files. |

### Safe to delete today

**Exact list: empty.** No file in `.github/workflows/` on `main` is safe to
delete: all 25 files are live, 22 of 25 were run on 2026-12-16 or 2026-12-19,
and the newest workflows have their first scheduled or manual run pending
(the two customer manual jobs have never run and are still the live service
buttons documented in the runbook).

Evidence:

- `git ls-tree -r --name-only HEAD .github/workflows`   lists the same 25 files
  as the tables below; none starts with `apply-`, `__apply-`, `import-` or
  `__red_runs_import`.
- Every current file is named by at least one doc, script, test, status file or
  fixture, except `self-check-template.yml`, which is live through its own
  `push`/`pull_request` trigger and was last run on 2026-12-19; its purpose
  comment names the template files it checks, and historical red-run reports
  and fixtures name it.
- GitHub Actions API reported **106** workflow entries before `heal-schedules.yml`
  landed: 24 current files, one Dependabot dynamic workflow
  (`dynamic/dependabot/dependabot-updates`), and 81 retired workflow
  registrations that are absent from `main`. `git log --all`
  finds 47 of those retired names in this clone's history; the others are old
  branch or API registrations. None is a file on `main`, and no file deletion
  can remove an Actions history registration.
- A raw request for an old path (for example
  `.github/workflows/apply-audit-patch.yml` on `main`) returns 404.

No contract entry or checker rule names any workflow file by exact filename;
checker rules scan `.github/workflows/` as a directory. The only current
exception list that names workflow files is
`.github/workflow-state-exemptions.txt`, which names the four manual-only
customer jobs (`customer-scan.yml`, `customer-monthly.yml`,
`customer-onboard.yml`, `customer-sandbox.yml`). `.github/workflow-name-allowlist.txt` has no entries
today because no current filename needs a P56 exception.

## Group (a): live jobs that must stay

Each row gives the one-line purpose from the workflow header, the newest
GitHub Actions run on `main` (UTC), the other tracked files that name the file,
and why it stays.

| File | What it does | Last run (UTC) | Named by (other files, docs, scripts, tests) | Why it stays |
| --- | --- | --- | --- | --- |
| `check-workflows.yml` | Nightly, push and manual workflow checker: tests rules P1-P57, hook/template/contract/runbook checks, clones contract repos and runs `check_all.py`. | 2026-12-19 15:38 | `README.md`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `plans/knowledge/ci-causes.md`, `reports/*`, `status/ecosystem-report.*`, `uptime/health-table.json`, many `tests/test_*.py` | Live nightly and every main push; the checker itself. |
| `customer-intake.yml` | Service-request dispatch and manual intake: validates payload, writes customer folder, first report, index and state, opens new-customer issue. | never (event/manual) | `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `docs/audits/intake-input-hardening.md`, `plans/knowledge/ci-causes.md`, `tests/test_customer_intake.py`, `tests/test_new_customer_issue.py` | Live manual/event entry point for customer service. |
| `customer-monthly.yml` | Manual scan of every real customer folder, writes monthly reports, updates customer READMEs and commits. | never (manual) | `.github/workflow-state-exemptions.txt`, `reports/samples/OWN-HOUSE.md` | Live manual monthly report button; exempt from P25 because manual-only. |
| `customer-onboard.yml` | Manual onboarding of one repository: folder, state, first report and new-customer issue. | 2026-12-16 12:05 | `.github/workflow-state-exemptions.txt`, `docs/OPERATIONS.md`, `tests/test_customer_intake.py`, `tests/test_new_customer_issue.py` | Live manual onboarding button; exempt from P25 because manual-only. |
| `customer-scan.yml` | Manual scan of one public customer repository; report-only artifact or report-and-commit mode. | 2026-12-16 09:27 | `.github/workflow-state-exemptions.txt`, `reports/samples/OWN-HOUSE.md` | Live manual scan button; exempt from P25 because manual-only. |
| `customer-sandbox.yml` | Manual customer code sandbox room for one public repository at a pinned commit; ordered checks, fixed scenarios and two reports as an artifact. | never (manual) | `.github/workflow-state-exemptions.txt`, `docs/customer-sandbox.md`, `scripts/customer_sandbox.py`, `tests/test_customer_sandbox.py` | Live manual sandbox button; exempt from P25 because manual-only. |
| `customer-trial.yml` | Monthly customer scan trial for outside and own repositories; fails when a High or Medium finding worsens over the accepted baseline. | 2026-12-19 01:24 | `docs/OPERATIONS.md`, `status/ecosystem-report.json`, `status/health-report.json`, `status/health.json` | Live monthly regression check. |
| `customers-watch.yml` | Day-1 monthly report for every active customer, with previous-month comparison and mail text, committed to main. | 2026-12-19 01:24 | `README.md`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `docs/SERVICE-RUNBOOK.md`, `plans/knowledge/ci-causes.md`, `scripts/operations_check.py`, `status/ecosystem-report.json`, `status/health-report.json`, `status/health.json`, `tests/test_customers_watch.py`, `tests/test_operations.py` | Live monthly customer reporting job. |
| `ecosystem-report.yml` | Tuesday weekly report of newest main runs, failed runs, P24/P25 findings, Dependabot PRs and late schedules; opens issues for repeat failures. | 2026-12-19 01:24 | `docs/OPERATIONS.md`, `status/ecosystem-report.json`, `status/health-report.json`, `status/health.json` | Live weekly cross-repo report and issue job. |
| `flake-ledger.yml` | Tuesday weekly flake ledger: records same-commit red-then-green runs in `plans/knowledge/flakes.json` and keeps one flake issue when a test flakes twice or more in 30 days. | never (new) | `README.md`, `docs/OPERATIONS.md`, `plans/knowledge/ci-causes.md`, `scripts/flake_ledger.py`, `tests/test_flake_ledger.py` | Live weekly flake ledger and issue job. |
| `heartbeat.yml` | Every 15 minutes reads each repo status file and commits one combined uptime report. | 2026-12-19 15:36 | `README.md`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `plans/knowledge/ci-causes.md`, historical `reports/*`, `status/ecosystem-report.json`, `status/heal.json`, `tests/test_heal_missed_schedules.py`, `tests/test_keeper_hardening.py`, `tests/test_schedule_freshness.py`, `tests/test_self_check.py`, `tests/test_uptime.py`, `tests/test_workflow_git.py`, `uptime/health-table.json` | Live uptime heartbeat. |
| `heal-schedules.yml` | Shared every-30-minute healer at :01 and :31 UTC and by hand with `dry_run`: runs `.github/self-check/heal_missed_schedules.py --own-repo`, reads the local schedule map, dispatches this repo's workflows older than their expected gap, refuses any other repository, keeps a 60-minute cooldown, and updates one summary issue in place. | never (new) | `README.md`, `docs/OPERATIONS.md`, `plans/knowledge/ci-causes.md`, `scripts/heal_missed_schedules.py`, `scripts/check_heal_workflow.py`, `tests/test_heal_own_schedules.py`, shared-files table `heal-workflow` | Live shared own-repo schedule healer; P63 requires it beside `self-check.yml` and checks its cron minutes. |
| `learn-causes.yml` | Day-2 monthly repeated-cause learning report. | 2026-12-19 01:24 | `docs/OPERATIONS.md`, `status/ecosystem-report.json` | Live monthly learning report. |
| `live-breaks.yml` | Every 30 minutes sweeps live breaks and updates one issue. | 2026-12-19 12:42 | `README.md`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `docs/SERVICE-RUNBOOK.md`, `plans/knowledge/ci-causes.md`, `scripts/operations_check.py`, `status/ecosystem-report.json`, `status/heal.json`, `tests/test_live_breaks.py`, `tests/test_operations.py` | Live live-break sweep. |
| `money-summary.yml` | Day-1 monthly money summary issue with paid/unpaid totals and arrears. | 2026-12-19 01:24 | `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `scripts/operations_check.py`, `status/ecosystem-report.json`, `tests/test_money_summary.py`, `tests/test_operations.py` | Live monthly money summary. |
| `money-watchdog.yml` | Day-1 twice-monthly money cycle watchdog for missing reports, mail bodies, dues and ledger findings. | 2026-12-19 01:24 | `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `scripts/operations_check.py`, `status/ecosystem-report.json`, `tests/test_money_cycle.py`, `tests/test_operations.py` | Live money watchdog. |
| `owner-dues.yml` | Day-1 owner dues issue. | 2026-12-19 06:32 | `README.md`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `docs/SERVICE-RUNBOOK.md`, `plans/knowledge/ci-causes.md`, `status/ecosystem-report.json`, `tests/test_owner_dues.py` | Live monthly dues issue. |
| `pr-preflight.yml` | Every 6 hours at 01:56, 07:56, 13:56 and 19:56 UTC and by hand checks every open PR in all 18 contract repos before merge, updates one owner issue, and never pushes or comments on another repo. | never (new) | `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `plans/knowledge/ci-causes.md`, `scripts/pr_preflight.py`, `tests/test_pr_preflight.py` | Live scheduled pre-merge check and issue ledger. |
| `pre-push-audit.yml` | Runs the pre-push audit gate on push and pull request, and runs shared-file drift check P65 every Wednesday at 10:33 UTC and by hand. | 2026-12-21 14:30 | `README.md`, `docs/RUNBOOK.md`, `docs/audits/shared-drift-check.md`, `plans/knowledge/ci-causes.md`, `reports/samples/*`, red-run fixtures, `tests/test_check_action_pin_agreement.py`, `tests/test_check_ci_audit_drift.py`, `tests/test_shared_drift_p65.py` | Live push/PR gate and weekly P65 drift check. |
| `red-runs.yml` | Weekly Sunday red-runs audit; comments on tracked causes and opens one audit issue for new groups. | 2026-12-19 06:32 | `README.md`, `docs/OPERATIONS.md`, `docs/SERVICE-RUNBOOK.md`, `status/ecosystem-report.json`, `tests/test_red_runs.py` | Live weekly red-run audit. |
| `schedule-health.yml` | Daily at 16:41 UTC and by hand checks run health of every scheduled workflow in the 18 contract repos with grace and allow-list handling and exits nonzero on visible STALE, FAILING, NEVER RAN, UNKNOWN, allow-list or other errors. | never (new) | `README.md`, `docs/OPERATIONS.md`, `docs/SCHEDULE-HEALTH.md`, `plans/knowledge/ci-causes.md`, `scripts/schedule_health.py`, `tests/test_schedule_health.py` | Live daily schedule health scan with the built-in token. |
| `schedule-reliability.yml` | Day-1 scheduler reliability table and issue. | 2026-12-19 06:32 | `docs/OPERATIONS.md`, `status/ecosystem-report.json` | Live schedule reliability report. |
| `self-check-template.yml` | On push/PR (and manual) renders the self-check template from the committed cron lines and fails if `self-check.yml` differs. | 2026-12-19 15:38 | `tests/fixtures/red_runs/causes_closeout/runs/KingVacua__example-repo.json`, historical `reports/red-runs-*.md`; the workflow header names the template files | Live template drift check on every push/PR. |
| `self-check.yml` | Every 15 minutes heals this repo's scheduled workflows; monthly keepalive line prevents GitHub disabling schedules. | 2026-12-19 12:42 | `.github/self-check/check_template.py`, `.github/self-check/self_check.py`, `README.md`, `achievements/catalog.json`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `docs/SERVICE-RUNBOOK.md`, `docs/audits/keeper-scripts-hardening.md`, `plans/knowledge/ci-causes.md`, historical `reports/*`, `scripts/achievements.py`, `scripts/check_self_check_drift.py`, `scripts/check_self_check_guard.py`, `scripts/check_workflow_git.py`, `scripts/self_check.py`, `scripts/uptime.py`, `status/ecosystem-report.json`, many `tests/test_*.py`, `uptime/health-table.json` | Live self-heal and keepalive. |
| `site-payload-drift.yml` | Daily, push and manual live site payload drift check; opens or updates one issue and closes it on a pass. | 2026-12-19 15:38 | `README.md`, `docs/OPERATIONS.md`, `docs/RUNBOOK.md`, `docs/SERVICE-RUNBOOK.md`, `plans/knowledge/ci-causes.md`, `status/ecosystem-report.json`, `tests/test_site_payload.py`, `tests/test_site_payload_drift_issue.py` | Live site payload drift check. |
| `weekly-audit.yml` | Monday weekly audit: workflow checks, contract needs, achievement scoreboard, reports and one weekly issue. | 2026-12-19 06:32 | `README.md`, `docs/OPERATIONS.md`, `plans/knowledge/ci-causes.md`, historical `reports/*`, `status/ecosystem-report.json`, `tests/test_check_all.py`, `uptime/health-table.json` | Live Monday audit. |

## Group (b): helpers still used

| File | Reason |
| --- | --- |
| _none_ | No current workflow is a reusable (`workflow_call`) or helper-only workflow. |

## Group (c): spent one-off apply/import workflows with no reference and no run in 14 days

| File | Reason |
| --- | --- |
| _none_ | No file on `main` has an `apply-`, `__apply-`, `import-` or `__red_runs_import` name. The retired names shown by Actions are absent from `main` and are not files to delete. |

The retired files found in this clone's git history (all absent from `main` on
2026-12-19; evidence: `git log --all --name-only -- .github/workflows` compared
with `git ls-tree -r --name-only HEAD .github/workflows`) are:
`__apply-red-runs-timeout.yml`, `apply-arrears-temp.yml`,
`apply-audit-patch-now.yml`, `apply-audit-patch.yml`,
`apply-branch-patch.yml`, `apply-customer-rehearsal-patch.yml`,
`apply-gate-tools-patch.yml`, `apply-hook-canonical.yml`,
`apply-intake-audit.yml`, `apply-intake-guard.yml`,
`apply-intake-rehearsal.yml`, `apply-intake-temp.yml`, `apply-k46.yml`,
`apply-keeper.yml`, `apply-ledger-docs-temp.yml`, `apply-live-breaks-patch.yml`,
`apply-p50.yml`, `apply-p51.yml`, `apply-p52.yml`, `apply-p52c.yml`,
`apply-p53.yml`, `apply-payment-ledger-temp.yml`,
`apply-rehearsal-patch-r2-raw.yml`, `apply-rehearsal-patch-r2-run.yml`,
`apply-self-check-report-fix.yml`, `apply-site-payload-issue-files.yml`,
`apply-site-payload-issue.yml`, `apply-site-payload-patch.yml`,
`apply-todo-live.yml`, `apply-workflow-text-p21.yml`,
`hook-convergence-apply-tmp.yml`, `kh-helper.yml`, `p38-apply-tmp.yml`,
`red-runs-apply-tmp.yml`, `red-runs-followup-tmp.yml`,
`rehearsal-apply-tmp.yml`, `temp-apply-red-runs-leftovers.yml`,
`temp-apply-todo-reconcile.yml`, `temp-red-runs-evidence.yml`,
`temp-shape-apply.yml`, `temp-template-sync.yml`,
`tmp-apply-new-customer-issue.yml`, `tmp-apply-runbook.yml`,
`tmp-apply-site-payload.yml`, `tmp-fetch-workflow-hardening.yml`,
`tmp-fix-apply.yml`, `tmp-p22-apply.yml`. These are history, not current
files. Do not re-add any of them.

## Group (d): uncertain

| File | Reason |
| --- | --- |
| _none_ | Every current file has a clear purpose comment, a live trigger or documented manual purpose, and a recent run or documented service entry point. |


## Shared schedule healer

Every self-check repository carries the same `.github/workflows/heal-schedules.yml`
and `.github/self-check/heal_missed_schedules.py` copy from
`config/shared-files.json`. The workflow runs at :01 and :31 UTC, minutes that no
other scheduled workflow uses in the seven self-check repositories, and calls
`heal_missed_schedules.py --own-repo`. It heals only its own repository, never
dispatches itself, skips jobs inside their expected gap, skips a workflow whose
newest main run is `queued`, `in_progress` or another active status, keeps the
60-minute cooldown in `status/heal.json`, supports `workflow_dispatch` with
`dry_run`, and updates one `Missed schedule healing` issue in place. Rule P63
fails a repository that carries `self-check.yml` without `heal-schedules.yml`,
or whose healer cron shares a UTC minute with any other workflow in that
repository. Rule P64 fails a self-check workflow with a cancelling
`cancel-in-progress` value or two jobs that can both run on `workflow_dispatch`
sharing a job concurrency group; the `keepalive` job runs only on its monthly
schedule so a healer dispatch runs only `check`. The old
cross-repo self-check mode of `heal_missed_schedules.py` stays in place for the
step inside `self-check.yml`.
