# Secrets and permissions audit

Date: 2026-12-21 (UTC). Scope: all 18 public `KingVacua` repositories, branch `main`, full git history (`git rev-list --all`), working trees at audited `main` SHAs. No secret value is printed; only shape, length and location. No history rewritten; no file deleted; no branch deleted.

## 1. Secret shapes in history

Scanned for GitHub/AWS/Slack/Google/Stripe/OpenAI/npm/PyPI-like tokens, private-key blocks, long base64 blobs in config, connection strings with credentials, password/key assignments, `.env` files and key/dump/backup file names. Result: **489 deduplicated matches across 14 repos; all are false matches; 0 values need rotation by Jermont**.

### 1.1 High-signal shapes (all false matches)

| Repo | Path:line | Commit(s) | Shape | Length | Now | Verdict |
|---|---|---|---|---:|---|---|
| Helios | `tests/test_profile_adversarial.py`:28,447,487,504,515 | `1bd09ad55701` | GitHub classic token shape | 40 | yes | false match: test fixture strings |
| pre-push-audit | `tests/test_report_scripts_hardening.py`:28 | `23966c90e119`, `3cedd3800948` | GitHub classic token shape | 40 | yes | false match: test fixture |
| Stocks-Financial | `tests/test_trader_adversarial.py`:27 | `9b8d820d7175` | GitHub classic token shape | 40 | yes | false match: test fixture |
| ApollyonCore | `.github/workflows/apply-ci-patch.yml`:25 | `067b28f818cc`, `a34f50562616` | base64 blob in config | 1224 | no | false match: decoded binary patch payload |
| pre-push-audit | `.github/workflows/temp-p57-apply.yml`:36 | `fa4ed7e39005`, `b90db8e1d42d` | base64 blob in config | 2348 | no | false match: binary patch payload |
| pre-push-audit | `.github/workflows/apply-audit-patch.yml`:29-34 (6 matches) | `d0ba79304bd6`, `d6e35de74f41` | base64 blob in config | 1000x5, 576 | no | false match: binary patch payload |
| VacuaInterval | `projects/BOOK-VACUA/world/fixtures/legacy-v1.json`:4 | `a792d4cadfa5` | base64 blob in config | 140 | yes | false match: data fixture |
| VacuaInterval | `projects/BOOK-VACUA/world/fixtures/v2-compressed.json`:4 | `a792d4cadfa5` | base64 blob in config | 148 | yes | false match: data fixture |
| Stocks-Financial | `.env.example` | `5d80be385960` | dotenv template | 255 B file | yes | false match: empty template |
| VacuaInterval | `projects/BOOK-VACUA/writing-pipeline/.env.example` | `bae036c9299a` | dotenv template | 199 B file | no | false match: empty template |

### 1.2 Other shapes (all false matches)

| Repo | Matches | Shapes | Where (paths/lines) | Sample commit | Why false match |
|---|---:|---|---|---|---|
| ApollyonCore | 8 | secret 3, password 5 | `timeline/server.py`:20,44; `timeline/smoke.py`:8,10,118; 3 tests | `44950d1651cb` | local/test config env refs and defaults |
| Helios | 5 | GitHub classic 5 | test fixture file above | `1bd09ad55701` | test fixture |
| Orca | 6 | secret 5, http_url_credentials 1 | `.github/self-check/heal_missed_schedules.py`:89,115,118; `self_check.py`:92; `.github/workflows/self-check.yml`:33; test | `59627ee43cda` | code/URL regex and CI env refs |
| Stocks-Financial | 8 | secret 5, http 1, GitHub 1, dotenv 1 | self-check files; `apollyon_trader/config.py`:156; test and `.env.example` | `2ebfcd0969e3` | code, test fixture, empty template |
| VacuaInterval | 31 | secret 13, connection_string 11, http 3, connection_string_no_cred 1, base64 2, dotenv 1 | `.github/workflows/database-hygiene-ci.yml`:37-42; historical `book-vacua-transport-postgres.yml`:24-25; `hygiene-secret-maintenance.yml`:39-42; self-check; `graphic_novel/intake_auth.py`:73; `ops/ci-response/report.py`:94; `run_monitor.py`:98,110; `provision_ci.py`:6; `setup_tool.py`:15; fixtures | `0c92748df248` | CI/local/test values; no live credentials |
| VacuaInterval-Canon | 5 | secret 4, http 1 | self-check files (`heal_missed_schedules.py`:89,115,118; `self_check.py`:92; workflow:33) | `45980b073944` | code/CI env refs |
| VacuaInterval-GraphicNovel | 5 | secret 5 | `tests/test_canon_drift_check.py`; `tests/test_doc_truth_hardening.py` | `8aee536c175e` | test placeholders |
| VacuaInterval-RiftWardens | 150 | password 106, secret 44 | `game/server/accounts.gd`:30,48,57,61,79,88,94,125,205,245,256,261,276,287,304...; `game/tests/*.gd`, `tests/test_rbac.py`, `.fight_parts/fight_check.gd.02`:311 | `0614cdc50f4c` | GDScript type annotations and test values |
| automations | 7 | secret 6, http 1 | self-check files; `jobs/safe.mjs`:37; `tests/test_scheduler.py` | `11196c9e805b` | code/env refs and tests |
| my-device | 1 | secret 1 | `tests/test_hardening.py` | `6ecf31a9298d` | test placeholder |
| pre-push-audit | 31 | secret 17, http 4, password 2, GitHub 1, base64 7 | self-check files; `apply-keeper.yml`:32; `check-workflows.yml`:80,82; `self-check-template.yml`:33-34; `temp-shape-apply.yml`:36; 4 test files; patch workflows | `1a648b8f7da5` | code/CI refs, fixtures, binary payloads |
| vacua-bridge | 5 | secret 4, http 1 | self-check files only | `09ac89276fa4` | code/CI env refs |
| vacua-prompt-library | 10 | secret 8, api_key 2 | `.github/workflows/live-run.yml`:48,57,60; `adapter.py`:20,41; `run_prompt.py`:28; `tests/test_hardening.py` | `09942c6c997b` | placeholder/config env refs |
| vacua-site | 216 | connection_string 80, database_url 57, secret 31, password 5, http 18, connection_string_no_cred 25 | `.github/workflows/ci.yml`:51-91; `README.md`:37-174; `app/audit.py`:237-250; `app/intake.py`:71-89; `docs/CONTAINER.md`:23; `scripts/link_check.py`:444-446; `scripts/preflight.py`:67-71; 18 test files | `00b1f8527655` | local/test DSNs, docs examples and test fixtures |

Zero matches in `apollyon-core`, `db-hygiene-audit`, `StepOne`, `vacua-inbox`.

**Rotation:** none. Only the 7 GitHub-classic-shaped strings are token shapes; all 7 are test fixtures, not live tokens. The 10 base64 blobs decode to binary patch/data payloads with no key or token bytes. `.env.example` files are templates with no values. No real connection string, password, API key or private-key block was found.

## 2. Workflow permissions

**122 workflows** parse; **122/122 declare top-level `permissions:`**; **0** have no block; **0** are wider than needed; **0** have write where read would do; **0** use `write-all`; **0** use `pull_request_target`.

Top-level values: **R** = `{contents: read}` (81 workflows); **E** = `{}` (37); **RA** = `{contents: read, actions: read}` (3); **RAPC** = `{contents: read, actions: read, pull-requests: read, checks: read}` (1). Below every workflow is listed by repo under `.github/workflows/<name>.yml`.

| Repo | Workflows by top-level block |
|---|---|
| ApollyonCore | R: ci, pre-push-audit |
| Helios | R: pre-push-audit |
| Orca | R: ci, heartbeat, pre-push-audit, self-check-template; E: heal-schedules, self-check |
| StepOne | R: workflow-check |
| Stocks-Financial | R: ci, pre-push-audit; E: heal-schedules, self-check |
| VacuaInterval | R: apollyon-world-work, book-vacua-acceptance-evidence, book-vacua-approved-repair, book-vacua-bridge-tests, book-vacua-canon-verify, book-vacua-ci-lane, book-vacua-living-world-tests, book-vacua-reconciliation, book-vacua-registry-baseline, book-vacua-render-tests, book-vacua-repair-regression, book-vacua-review-watch, book-vacua-round-trip-validation, book-vacua-run-monitor-tests, book-vacua-security-audit, book-vacua-storyflow-boundaries, book-vacua-storyflow-tests, book-vacua-validator-properties, book-vacua-visual-assets, book-vacua-world-tests, ci-response-check, database-hygiene-audit, database-hygiene-ci, ecosystem-lint, hosted-gate-tests, hygiene-run-task, hygiene-secret-maintenance, hygiene-setup-tests, pre-push-audit, self-check-template, state-drift; E: ci-response-events, heal-schedules, read-write-governance-observer, self-check; RA: book-vacua-adaptive, hygiene-setup-readiness; RAPC: apollyon-observer |
| VacuaInterval-Canon | R: ci, pre-push-audit; E: canon-from-issue, canon-index, heal-schedules, self-check |
| VacuaInterval-GraphicNovel | R: book-backup, canon-drift, ci, pre-push-audit, ready-digest; E: status |
| VacuaInterval-RiftWardens | R: audit, godot |
| apollyon-core | R: ci |
| automations | R: ci, complexity, events, scheduled-job, self-check-template; E: heal-schedules, self-check |
| db-hygiene-audit | R: pre-push-audit |
| my-device | R: validate, workflow-check |
| pre-push-audit | R: check-workflows, pre-push-audit, red-runs, self-check-template; E: customer-intake, customer-monthly, customer-onboard, customer-scan, customer-trial, customers-watch, ecosystem-report, flake-ledger, heal-schedules, heartbeat, learn-causes, live-breaks, money-summary, money-watchdog, owner-dues, pr-preflight, schedule-reliability, self-check, site-payload-drift, weekly-audit; RA: schedule-health |
| vacua-bridge | R: pre-push-audit, test; E: heal-schedules, self-check |
| vacua-inbox | R: validate, workflow-check |
| vacua-prompt-library | R: ci, live-run, pre-push-audit |
| vacua-site | R: audit-poll, ci, cutover, launch-readiness, live-watch, pre-push-audit, retention, signup-e2e, site-self-check, store-backup, store-integrity |

**Write-scope jobs:** 59 jobs in 50 workflows across 10 repos. Every write scope is used; no job has unused write scope. Per repo (job@workflow line, permissions line, scope, evidence):

| Repo | Write jobs and evidence |
|---|---|
| Orca | `heartbeat pulse`@:26 perm:30 contents -> commits `status/heartbeat.json` (`heartbeat.yml`:62-64); `self-check check`@:38 perm:40 actions+contents -> dispatch (`self-check.yml`:62-67), `self_check.py run` (:76), commit/push (:96-107); `keepalive`@:132 perm:134 contents -> commit/push `.github/keepalive.md` (:152-163); `heal-schedules heal`@:42 perm:46 actions+contents+issues -> dispatch (:46), commit/push (:98-113), issue upsert (`heal_missed_schedules.py`:713-724) |
| Stocks-Financial | self-check check/keepalive and heal as above |
| VacuaInterval | `book-vacua-acceptance-evidence bootstrap`:24/28 actions -> dispatch (`:46`); `collect`:49/54 issues -> `acceptance_bridge.py` PATCH/POST issues (:102-113); `approved-repair apply`:42/47 contents -> `resilient_repair.py` branch/commit/ref (:47-57); `ci-response-events report`:14/21 issues -> `report.py` comments (:229-239); `hygiene-run-task launch`:20/21 actions -> dispatch (:151); self-check check/keepalive/heal as above |
| VacuaInterval-Canon | `canon-from-issue entry`:16/20 contents+issues+pull-requests -> `canon_from_issue.py` commits/branch (:792-829), PR/comment (:833-843); `canon-index index`:29/32 contents -> commit/push `docs/CANON-INDEX.md` (:49-58); self-check/heal as above |
| VacuaInterval-GraphicNovel | `canon-drift canon-drift`:18/21 issues -> `canon_drift_check.py --issue-action` creates/comments issue (:648-691); `ready-digest ready-digest`:21/24 issues -> `gh issue create/edit/close` (:62-85); `status status`:26/27 contents -> commit/push `docs/STATUS.md`, `docs/layout-sample.html` (:49-55) |
| automations | `scheduled-job check`:34/41 issues -> `github.mjs` PATCH/POST issue (:268-280), `scheduled-job.mjs`:217; self-check/heal as above |
| vacua-bridge | self-check check/keepalive and heal as above |
| vacua-prompt-library | `ci test`:19/20 issues -> workflow `issues.create/comment` (:62,65); `live-run live`:34/37 issues -> workflow `issues.create/comment` (:90,93) |
| vacua-site | `cutover cutover`:19/23 issues -> `cutover_check.py` issue (:415-425); `freshness`:44/48 issues -> `freshness.py` issue (:665-675); `launch-readiness readiness`:18/21 issues -> `launch_readiness.py` issue (:588-608); `live-watch watch`:18/21 issues -> `live_watch.py` POST/PATCH issue (:359-391); `retention retention`:18/21 issues -> `retention.py` update (:517-531); `site-self-check report`:72/77 issues -> inline Python POST/PATCH issue (:186-209); `store-backup backup`:18/21 issues -> `scheduled_backup.py` issues/comments (:374-388); `store-integrity live`:37/43 issues+actions -> `store_integrity.py --live`; `_write_issue` create/update (:1117-1144,1376-1391) |
| pre-push-audit | `customer-intake intake`:56/60 contents+issues -> commit/push `customers/` (:170-179), issue (:192); `customer-monthly monthly`:25/29 contents -> commit/push (:54); `customer-onboard onboard`:31/35 contents+issues -> commit/push (:78-87), issue (:99); `customer-scan scan`:43/47 contents -> push (:78); `customers-watch watch`:31/35 contents -> commit/push (:54-64); `ecosystem-report report`:35/39 contents+issues -> commit/push `status/ecosystem-report.*` (:64-76), `open_repeat_issues.py` issues (:109-112); `flake-ledger ledger`:33/37 contents+issues -> commit/push `plans/knowledge/flakes.json` (:66-79), `flake_ledger.py` PATCH issue (:470-502); `heartbeat report`:42/46 contents -> commit/push `status/` (:68-79); `live-breaks live-breaks`:33/37 issues -> `find_live_breaks.py` issue (:608-626); `money-summary summary`:41/45 issues -> `money_summary.py` issue (:300,348); `money-watchdog watch`:40/44 issues -> `check_money_cycle.py` issue (:948-1029); `owner-dues remind`:27/31 issues -> `owner_dues.py` POST issue (:473); `pr-preflight preflight`:30/34 issues -> `pr_preflight.py` PATCH issue (:125-130); `red-runs audit`:36/40 issues -> `red_runs.py` issues (:725-731); `site-payload-drift issue`:86/92 issues -> `site_payload_drift_issue.py` POST/PATCH (:367-408); `weekly-audit audit`:28/31 issues -> `gh issue create/edit/comment` (:180-188); self-check/heal as above |

No workflow has a missing block, a wider-than-needed block, or write where read would do; therefore **no permissions fix PR was opened**.

## 3. Repo settings (read only)

Read for all 18 repos on 2026-12-21; identical values:

- Default workflow permissions: `read`; `can_approve_pull_request_reviews=false`.
- Fork PR approval policy: `first_time_contributors`; no `pull_request_target` workflows exist.
- `main` branch: `protected=false`, effective branch rules `[]` (no rulesets).
- Dependabot alerts: API returns **403 "Dependabot alerts are disabled for this repository"** for all 18; alert state cannot be read while disabled.
- Code scanning: API returns empty alerts with **"Code scanning has not been run on this repository yet"** for all 18.

**Cannot be read without more rights/auth:** unauthenticated reads of `/actions/permissions/workflow`, `/actions/permissions/fork-pr`, branch protection detail and `/actions/permissions` returned 401/404; the first two, default workflow permissions and fork approval were read with the connected repository account. Actions allowed-actions policy, environment protections and org-level policies were not read; no guess is made about them.

## 4. Tracked files

No actual `.env`, key, certificate, dump, database, archive backup or SQLite file is tracked on current `main`. Tracked state/status/ledger-like files (report only, no deletions):

| Repo | Tracked state/status/ledger files |
|---|---|
| pre-push-audit (7) | `customers/KingVacua-pre-push-audit/state.txt`; `status/contract-state.json`; `status/ecosystem-report.json`; `status/heal.json`; `status/health-report.json`; `status/health.json`; `tests/fixtures/pr_preflight/ledger_drop_out/recorded.json` |
| Orca (3) | `status/heal.json`; `status/health.json`; `status/heartbeat.json` |
| Stocks-Financial (2) | `status/heal.json`; `status/health.json` |
| VacuaInterval (4) | `status/heal.json`; `status/health.json`; `bridge/tools/ledger.json`; `projects/BOOK-VACUA/storyflow/ledger/ledger.json` |
| VacuaInterval-Canon (2) | `status/heal.json`; `status/health.json` |
| automations (2) | `status/heal.json`; `status/health.json` |
| vacua-bridge (2) | `status/heal.json`; `status/health.json` |
| vacua-inbox (1) | `status/github.json` |

Also tracked: `Stocks-Financial/.env.example` (empty template), and two schema-only SQL files under `VacuaInterval/projects/BOOK-VACUA/ci_reporting/sql/` (`handle_payload_collision.sql`, `quarantine_table.sql`); history also has `.env.example` templates in `VacuaInterval` and SQL schema files. These are not secrets.

## 5. Fixes merged

Permissions PRs: **none** (no change needed). Earlier queued `.gitignore` PRs were checked and merged after all jobs passed; exact added lines:

- ApollyonCore #20 (merge `64dbbf93954ea33c1a02b1076049c14ff141b441`): `smoke-artifacts/`
- pre-push-audit #186 (merge `3728570fb60daf9b8ff4c2096b9bff607cfe5ee0`): `repos.txt`, `clones/`, `findings.txt`, `clone-errors.txt`, `summary.md`, `exit-code.txt`, `audit-summary.txt`, `live-check.txt`, `check-exit-code.txt`, `request.json`, `reports/repeat-issues.log`, `reports/learned/`, `reports/red-runs.md`, `reports/red-runs.json`, `reports/weekly-audit.md`, `reports/weekly-audit-findings.txt`, `reports/contract-needs.md`, `reports/achievements.md`, `status/achievements.json`
- vacua-prompt-library #18 (merge `2ef19e2d19e9d783b325e93f58efc520b094799a`): `.pytest_cache/`, `test_output.txt`, `live_exit.txt`, `live_error.txt`, `live_output.txt`
- vacua-site #83 (merge `b6515ce7a7d2a7f7aa90dc59c1bee12b7847bc34`): `.container.env`, `*.log`
- VacuaInterval #109 (merge `3d5db8db3d7cc6e4e56fcf9f74d6870ac9bbe180`): `.venv/`, `.pytest_cache/`, `*.log`, `apollyon-output/`, `apollyon-world-output/`, `adaptive-output/`, `ci-results/`, `ci-summary/`, `response-output/`, `approved-repair-*.json`, `repair-regression-results.json`, `ecosystem-report.json`, `task-request.json`, `secret-maintenance.json`, `setup-readiness.json`, `visual-audit-report.json`
- VacuaInterval-GraphicNovel #62 (merge `36d25f07c7f2f32ab7b177d3fa2fc3d09adb1caa`): `drift.txt`, `changed-files.txt`
- VacuaInterval-RiftWardens #91 (merge `09baa3e083d1c41dd0d81f26d18dd03049828a84`): `*.log`

Tests, checks and hook/shared/installer copies were not changed.

## 6. Cause and prevention rule

Cause: permissions and ignore rules were left to template drift, so generated status/log outputs and scratch files were tracked or untracked after runs; test fixtures and historical patch workflows legitimately contain secret-shaped strings. Prevention rule: every new workflow declares read-only top-level `permissions:` and each job adds only the one write scope it uses with an in-code line reference; secret-shaped fixtures use obviously fake values and never live tokens; generated state/log/scratch paths are ignored before first commit; run the workflow-permission and secret-shape checks before merge. No existing short CI-notes file fits: `plans/knowledge/ci-causes.md` is the 221 KB canonical K list (current K-83) rendered into `docs/RUNBOOK.md` by `make_runbook.py`; no K entry was added because updating it requires a full generated-file sync, so this rule is recorded in this report instead.

## Needs Jermont

1. Secrets: confirm the 7 test token fixtures are fake test data; no rotation is needed unless Jermont recognises one as a live token.
2. Settings: decide whether to enable Dependabot alerts (disabled on all 18) and code scanning (never run on all 18).
3. Branch protection: decide whether `main` should require reviews/checks (currently `protected=false`, rules `[]` on all 18).
4. Fork PRs: confirm `first_time_contributors` approval is wanted; no `pull_request_target` workflows exist.
5. Tracked state: decide whether the 23 tracked status/state/ledger files (21 status/state files plus 2 VacuaInterval ledgers) should stay in git or be untracked/moved; no deletions were made.
