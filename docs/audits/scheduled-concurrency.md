# Scheduled concurrency audit (P78, rule P78)

Date: 2026-12-23. Rule: `scripts/check_scheduled_concurrency.py` (P78, cause K-92).

The rule reads every `.github/workflows/*.yml` and `*.yaml` file in a checkout. For every workflow whose triggers include `schedule`, it reports each workflow-level `concurrency` group that has no ref key (`github.ref`, `github.ref_name`, `github.head_ref` or `github.base_ref`). A group with a ref key passes. A workflow with no `concurrency:` block is left to P13, and malformed YAML is left to P43. The exact group `status-writers-main` passes because P29 requires it for scheduled writers to `main`; `.github/workflows/self-check.yml` passes because P64 and the P22 template set its group.

Command run on fresh clones of all 18 contract repositories:

```
python3 scripts/check_scheduled_concurrency.py . --repo-name KingVacua/pre-push-audit --clones repos
```

Totals: the sweep found **53 scheduled workflows** in the contract repositories. **0** had no `concurrency:` block (P13 covers this). **50** had a workflow-level concurrency group with no ref in 9 repositories; **3** already had a ref key. Of the 50, **20** are governed by P29 (13 with group `status-writers-main`) or P64/P22 (7 `self-check.yml` copies) and pass P78. That leaves **30 P78 findings in 5 repositories**. **12 were fixed in `KingVacua/pre-push-audit`** in this change; **18 remain in 4 other repositories** and are listed below for their owner chats. No other repository was changed.

## Counts by repository

| Repo | Scheduled workflows with fixed/no-ref group | P29/P64 exempt | P78 findings | Fixed here | Left for owner chat |
| --- | ---: | ---: | ---: | ---: | ---: |
| `KingVacua/pre-push-audit` | 19 | 7 | 12 | 12 | 0 |
| `KingVacua/VacuaInterval` | 9 | 2 | 7 | 0 | 7 |
| `KingVacua/vacua-site` | 7 | 0 | 7 | 0 | 7 |
| `KingVacua/VacuaInterval-GraphicNovel` | 2 | 0 | 2 | 0 | 2 |
| `KingVacua/automations` | 4 | 2 | 2 | 0 | 2 |
| `KingVacua/Orca` | 3 | 3 | 0 | 0 | 0 |
| `KingVacua/Stocks-Financial` | 2 | 2 | 0 | 0 | 0 |
| `KingVacua/VacuaInterval-Canon` | 2 | 2 | 0 | 0 | 0 |
| `KingVacua/vacua-bridge` | 2 | 2 | 0 | 0 | 0 |
| **Total** | **50** | **20** | **30** | **12** | **18** |

## Findings in other repositories (18, not changed here)

Each finding is a scheduled workflow whose concurrency group has no ref. A branch `workflow_dispatch` or `push` run shares the group with the scheduled `main` run, so one run can wait behind the other and a newer pending run can replace an older pending scheduled run. Add `${{ github.ref }}` to the group (for example `group: <name>-${{ github.ref }}`) in the owning chat.

| # | Repo | File:line | Group line before | Owner chat to fix |
| --- | --- | --- | --- | --- |
| 1 | `KingVacua/VacuaInterval` | `.github/workflows/apollyon-observer.yml:14` | `group: apollyon-read-only-observer` | the `VacuaInterval` owner chat |
| 2 | `KingVacua/VacuaInterval` | `.github/workflows/apollyon-world-work.yml:11` | `group: apollyon-world-work-main` | the `VacuaInterval` owner chat |
| 3 | `KingVacua/VacuaInterval` | `.github/workflows/book-vacua-acceptance-evidence.yml:21` | `group: book-vacua-acceptance-evidence` | the `VacuaInterval` owner chat |
| 4 | `KingVacua/VacuaInterval` | `.github/workflows/book-vacua-adaptive.yml:15` | `group: book-vacua-adaptive-main` | the `VacuaInterval` owner chat |
| 5 | `KingVacua/VacuaInterval` | `.github/workflows/ci-response-events.yml:11` | `group: ci-incident-poll-main` | the `VacuaInterval` owner chat |
| 6 | `KingVacua/VacuaInterval` | `.github/workflows/database-hygiene-audit.yml:12` | `group: database-hygiene-audit` | the `VacuaInterval` owner chat |
| 7 | `KingVacua/VacuaInterval` | `.github/workflows/read-write-governance-observer.yml:13` | `group: governance-observer` | the `VacuaInterval` owner chat |
| 8 | `KingVacua/vacua-site` | `.github/workflows/audit-poll.yml:14` | `group: audit-poll` | the `vacua-site` owner chat |
| 9 | `KingVacua/vacua-site` | `.github/workflows/cutover.yml:15` | `group: cutover` | the `vacua-site` owner chat |
| 10 | `KingVacua/vacua-site` | `.github/workflows/launch-readiness.yml:14` | `group: launch-readiness` | the `vacua-site` owner chat |
| 11 | `KingVacua/vacua-site` | `.github/workflows/live-watch.yml:14` | `group: live-watch` | the `vacua-site` owner chat |
| 12 | `KingVacua/vacua-site` | `.github/workflows/retention.yml:14` | `group: retention` | the `vacua-site` owner chat |
| 13 | `KingVacua/vacua-site` | `.github/workflows/site-self-check.yml:14` | `group: site-self-check` | the `vacua-site` owner chat |
| 14 | `KingVacua/vacua-site` | `.github/workflows/store-backup.yml:14` | `group: store-backup` | the `vacua-site` owner chat |
| 15 | `KingVacua/VacuaInterval-GraphicNovel` | `.github/workflows/canon-drift.yml:14` | `group: canon-drift` | the `VacuaInterval-GraphicNovel` owner chat |
| 16 | `KingVacua/VacuaInterval-GraphicNovel` | `.github/workflows/ready-digest.yml:14` | `group: ready-digest` | the `VacuaInterval-GraphicNovel` owner chat |
| 17 | `KingVacua/automations` | `.github/workflows/complexity.yml:19` | `group: complexity` | the `automations` owner chat |
| 18 | `KingVacua/automations` | `.github/workflows/scheduled-job.yml:25` | `group: schedule` | the `automations` owner chat |

## Fixed in pre-push-audit (12)

| # | File:line | Group before | Group after |
| --- | --- | --- | --- |
| 1 | `.github/workflows/check-workflows.yml:47` | `group: workflow-checker` | `group: workflow-checker-${{ github.ref }}` |
| 2 | `.github/workflows/learn-causes.yml:19` | `group: learn-causes` | `group: learn-causes-${{ github.ref }}` |
| 3 | `.github/workflows/live-breaks.yml:29` | `group: live-breaks` | `group: live-breaks-${{ github.ref }}` |
| 4 | `.github/workflows/money-summary.yml:37` | `group: money-summary` | `group: money-summary-${{ github.ref }}` |
| 5 | `.github/workflows/money-watchdog.yml:36` | `group: money-watchdog` | `group: money-watchdog-${{ github.ref }}` |
| 6 | `.github/workflows/owner-dues.yml:23` | `group: owner-dues` | `group: owner-dues-${{ github.ref }}` |
| 7 | `.github/workflows/pr-preflight.yml:26` | `group: pr-preflight` | `group: pr-preflight-${{ github.ref }}` |
| 8 | `.github/workflows/red-runs.yml:32` | `group: red-runs-audit` | `group: red-runs-audit-${{ github.ref }}` |
| 9 | `.github/workflows/schedule-health.yml:29` | `group: schedule-health` | `group: schedule-health-${{ github.ref }}` |
| 10 | `.github/workflows/schedule-reliability.yml:21` | `group: schedule-reliability` | `group: schedule-reliability-${{ github.ref }}` |
| 11 | `.github/workflows/site-payload-drift.yml:31` | `group: site-payload-drift` | `group: site-payload-drift-${{ github.ref }}` |
| 12 | `.github/workflows/weekly-audit.yml:24` | `group: weekly-audit` | `group: weekly-audit-${{ github.ref }}` |

## Exempt under P29 or P64/P22 (20)

- `status-writers-main` (13 workflows): `Orca` `heal-schedules.yml`, `heartbeat.yml`; `Stocks-Financial` `heal-schedules.yml`; `VacuaInterval` `heal-schedules.yml`; `VacuaInterval-Canon` `heal-schedules.yml`; `automations` `heal-schedules.yml`; `pre-push-audit` `customer-trial.yml`, `customers-watch.yml`, `ecosystem-report.yml`, `flake-ledger.yml`, `heal-schedules.yml`, `heartbeat.yml`; `vacua-bridge` `heal-schedules.yml`.
- `.github/workflows/self-check.yml` (7 workflows): `Orca`, `Stocks-Financial`, `VacuaInterval`, `VacuaInterval-Canon`, `automations`, `pre-push-audit`, `vacua-bridge`.

## Verification

- `python3 scripts/check_scheduled_concurrency.py . --repo-name KingVacua/pre-push-audit` reports **0 findings** after the 12 fixes.
- The same checker on fresh clones reports **18 findings** in the 4 other repositories listed above.
- `tests/test_scheduled_concurrency.py` covers the break tests and the shipped-workflow pass, and `tests/test_guard_breaks.py` keeps the P78 row tied to tests that exist and pass.
